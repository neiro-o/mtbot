from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from plugins.diaoxin import diaoxinxin
from plugins.diaoxin.plugin import SnowcandyPlugin
from plugins.diaoxin.user_profile import (
    format_ai_summary,
    format_user_basic,
    format_user_search,
    parse_user_command,
)


class UserProfileFormattingTests(unittest.TestCase):
    def test_parse_user_commands(self) -> None:
        self.assertEqual(parse_user_command("/searchuser 小明"), ("/searchuser", "小明"))
        self.assertEqual(parse_user_command(" /user 3566815 "), ("/user", "3566815"))
        self.assertIsNone(parse_user_command("/search 题目"))

    def test_format_user_search_includes_next_step(self) -> None:
        text = format_user_search(
            [{"userId": "123", "userName": "昵称A"}, {"userId": "456", "userName": "昵称B"}]
        )
        self.assertIn("123: 昵称A", text)
        self.assertIn("456: 昵称B", text)
        self.assertIn("/user {user_id}", text)

    def test_format_basic_info_and_malicious_marker(self) -> None:
        text = format_user_basic(
            "123",
            {"userName": "昵称", "likes": 9, "replies": 2, "malicious": True},
            generating=True,
        )
        self.assertIn("用户：昵称", text)
        self.assertIn("UID：123", text)
        self.assertIn("已被站内标记为恶意账号", text)
        self.assertIn("正在生成", text)

    def test_format_ai_summary_omits_sensitive_guesses(self) -> None:
        text = format_ai_summary(
            {
                "status": "ready",
                "generatedAt": 1752745200,
                "result": {
                    "roast": "点评",
                    "profile": {
                        "summary": "画像",
                        "expressionStyle": ["直接"],
                        "opinionTendency": [],
                        "interactionPattern": ["常回复"],
                        "genderGuess": {"value": "不应输出"},
                        "mbtiGuess": {"value": "不应输出"},
                    },
                    "evidence": [{"claim": "结论", "reason": "理由", "evidenceIds": ["c1"]}],
                    "limitations": ["样本有限"],
                },
            }
        )
        self.assertIn("画像", text)
        self.assertIn("表达风格：直接", text)
        self.assertIn("观点倾向：暂无足够证据", text)
        self.assertIn("- 结论：理由", text)
        self.assertNotIn("不应输出", text)
        self.assertNotIn("c1", text)


class UserProfileApiTests(unittest.TestCase):
    def setUp(self) -> None:
        diaoxinxin._token = "test-token"

    @patch("plugins.diaoxin.diaoxinxin.httpx.request")
    def test_search_users_uses_expected_endpoint_and_limit(self, request) -> None:
        response = request.return_value
        response.status_code = 200
        response.json.return_value = {
            "code": 0,
            "data": {"users": [{"userId": "123", "userName": "昵称"}]},
        }

        users = diaoxinxin.search_users("昵称")

        self.assertEqual(users[0]["userId"], "123")
        self.assertEqual(request.call_args.args[:2], ("GET", "https://diaoxinxin.com/api/user_detail/search_users"))
        self.assertEqual(request.call_args.kwargs["params"], {"keyword": "昵称", "limit": 10})

    @patch("plugins.diaoxin.diaoxinxin.httpx.request")
    def test_generate_summary_uses_long_timeout(self, request) -> None:
        response = request.return_value
        response.status_code = 200
        response.json.return_value = {"code": 0, "data": {"status": "ready"}}

        result = diaoxinxin.generate_ai_summary("123")

        self.assertEqual(result["status"], "ready")
        self.assertEqual(request.call_args.args[0], "POST")
        self.assertEqual(request.call_args.kwargs["params"], {"userId": "123"})
        self.assertEqual(request.call_args.kwargs["timeout"], 120)


class UserProfileCommandTests(unittest.IsolatedAsyncioTestCase):
    @patch("plugins.diaoxin.diaoxinxin.generate_ai_summary")
    @patch("plugins.diaoxin.diaoxinxin.get_ai_summary")
    @patch("plugins.diaoxin.diaoxinxin.get_user_info")
    async def test_missing_summary_replies_basic_then_generated_profile(
        self,
        get_user_info,
        get_ai_summary,
        generate_ai_summary,
    ) -> None:
        get_user_info.return_value = {
            "userName": "昵称",
            "likes": 9,
            "replies": 2,
            "malicious": False,
        }
        get_ai_summary.return_value = {"status": "none", "stale": False}
        generate_ai_summary.return_value = {
            "status": "ready",
            "generatedAt": 1752745200,
            "result": {
                "roast": "点评",
                "profile": {"summary": "画像"},
                "evidence": [],
                "limitations": [],
            },
        }
        plugin = SnowcandyPlugin.__new__(SnowcandyPlugin)
        plugin.name = "test-user-profile"
        plugin._user_profile_tasks = set()
        event = Mock()
        event.reply = AsyncMock()

        handled = await plugin._handle_user_profile_command(event, "/user 123")
        await asyncio.gather(*plugin._user_profile_tasks)

        self.assertTrue(handled)
        self.assertEqual(event.reply.await_count, 2)
        first_reply = event.reply.await_args_list[0].kwargs["text"]
        second_reply = event.reply.await_args_list[1].kwargs["text"]
        self.assertIn("用户：昵称", first_reply)
        self.assertIn("正在生成", first_reply)
        self.assertNotIn("画像", first_reply)
        self.assertIn("AI 评论行为总结", second_reply)
        self.assertIn("画像", second_reply)


if __name__ == "__main__":
    unittest.main()
