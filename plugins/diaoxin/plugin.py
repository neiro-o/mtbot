"""叼心题库 QQ 机器人插件。"""

from __future__ import annotations

import asyncio
from pathlib import Path
import re

import httpx

from ncatbot.core import registrar
from ncatbot.event.qq import GroupMessageEvent, PrivateMessageEvent
from ncatbot.plugin import NcatBotPlugin
from ncatbot.types import ImageAttachment, MessageArray, Reply
from ncatbot.types.qq import Face
from dotenv import load_dotenv

from .compatibility import ignore_unsupported_input_status_events
from .handlers import (
    FIRST_QUERY_TIP,
    UPLOAD_REQUIRED_REPLY,
    MessageContext,
    handle_text_message,
    truncate_reply,
)
from .images import fetch_image_bytes, is_xiaomei_image, log_image_attachments, search_answer_from_image
from .rate_limit import (
    FIRST_QUERY,
    UPLOAD_REQUIRED,
    check_daily_query_limit,
    check_image_parse_rate_limit,
    has_daily_upload,
)
from .user_profile import (
    format_ai_summary,
    format_user_basic,
    format_user_search,
    parse_user_command,
)


EASTER_EGG_USER_ID = "279671170"
DOGE_FACE_ID = "277"
EVALUATION_REQUIRED_REPLY = "必须上传小美评审团分享链接后才可以使用"
EVALUATION_KEYWORDS = re.compile(r"评价|点评|评评|锐评|怎么看|如何看|说说|分析")


class SnowcandyPlugin(NcatBotPlugin):
    async def on_load(self) -> None:
        env_path = Path(__file__).resolve().parents[2] / ".env"
        loaded = load_dotenv(env_path, override=False)
        if loaded:
            self.logger.info("已加载环境变量文件：%s", env_path)
        else:
            self.logger.warning("未找到或未加载环境变量文件：%s", env_path)

        ignore_unsupported_input_status_events(self.logger)
        configured = self.config.get("group_whitelist", [])
        self.group_whitelist = {str(group_id).strip() for group_id in configured if str(group_id).strip()}
        if self.group_whitelist:
            self.logger.info("题库机器人已加载，允许群数：%d", len(self.group_whitelist))
        else:
            self.logger.warning("题库机器人群白名单为空，不会回复任何群消息")
        self._user_profile_tasks: set[asyncio.Task[None]] = set()

    @registrar.qq.on_group_message()
    async def on_group_message(self, event: GroupMessageEvent) -> None:
        group_id = str(event.group_id)
        if group_id not in self.group_whitelist:
            return

        if str(event.user_id) == EASTER_EGG_USER_ID and event.message.is_at("all"):
            message = MessageArray().add_at(EASTER_EGG_USER_ID).add_text(" 哦哟，掉小心心了")
            message.add_segment(Face(id=DOGE_FACE_ID))
            await self.api.qq.post_group_array_msg(group_id, message)
            return

        try:
            if await self._handle_evaluation_easter_egg(event):
                return
        except Exception:
            self.logger.exception(
                "评价彩蛋处理失败：group_id=%s message_id=%s",
                group_id,
                event.message_id,
            )
            await event.reply(text="评价失败: 未知错误", at_sender=False)
            return

        await self._handle_message(event, source="group", scope_id=group_id)

    async def _handle_evaluation_easter_egg(self, event: GroupMessageEvent) -> bool:
        content = event.message.text.strip()
        replies = event.message.filter(Reply)
        if not replies or not EVALUATION_KEYWORDS.search(content):
            return False

        login = await self.api.qq.query.get_login_info()
        if not event.message.is_at(login.user_id, all_except=True):
            return False

        quoted = await self.api.qq.query.get_msg(replies[0].id)
        quoted_sender_id = str(quoted.sender.user_id) if quoted.sender else ""
        if not quoted_sender_id or quoted_sender_id == str(event.user_id):
            return False

        if not has_daily_upload(str(event.user_id)):
            await event.reply(text=EVALUATION_REQUIRED_REPLY, at_sender=False)
            return True

        remaining = check_image_parse_rate_limit(str(event.user_id))
        if remaining:
            await event.reply(
                text=f"你发送的太快了，请等待{remaining}秒后再发送。",
                at_sender=False,
            )
            return True

        quoted_message = MessageArray.from_list(quoted.message or [])
        quoted_text = quoted_message.text.strip()
        image_attachments = [
            attachment
            for attachment in quoted_message.get_attachments()
            if isinstance(attachment, ImageAttachment)
        ]
        if not quoted_text and not image_attachments:
            await event.reply(text="引用的消息里没有可评价的文字或图片", at_sender=False)
            return True

        image_bytes = await asyncio.gather(
            *(asyncio.to_thread(fetch_image_bytes, image) for image in image_attachments)
        )
        from .ai import evaluate_quoted_message

        answer = await asyncio.to_thread(
            evaluate_quoted_message,
            quoted_text,
            list(image_bytes),
            content,
        )
        await event.reply(text=truncate_reply(answer), at_sender=False)
        return True

    @registrar.qq.on_private_message()
    async def on_private_message(self, event: PrivateMessageEvent) -> None:
        # 只允许 QQ 好友私聊；群临时会话等其他私聊类型一律忽略。
        if event.sub_type != "friend":
            return

        await self._handle_message(event, source="private", scope_id=str(event.user_id))

    async def _handle_message(
        self,
        event: GroupMessageEvent | PrivateMessageEvent,
        *,
        source: str,
        scope_id: str,
    ) -> None:

        context = MessageContext(
            source=source,
            message_id=str(event.message_id),
            sender_id=str(event.user_id),
        )
        content = event.message.text.strip()
        upload_succeeded = False

        if await self._handle_user_profile_command(event, content):
            return

        def mark_upload_succeeded() -> None:
            nonlocal upload_succeeded
            upload_succeeded = True

        try:
            attachments = await event.get_attachments()
            images = [item for item in attachments if isinstance(item, ImageAttachment)]
            if images:
                log_image_attachments(context, images)

            image_reply = None
            if images:
                raw = await asyncio.to_thread(fetch_image_bytes, images[0])
                if await asyncio.to_thread(is_xiaomei_image, raw):
                    daily_status = check_daily_query_limit(context.sender_id)
                    if daily_status == UPLOAD_REQUIRED:
                        image_reply = UPLOAD_REQUIRED_REPLY
                    else:
                        remaining = check_image_parse_rate_limit(context.sender_id)
                        if remaining:
                            image_reply = f"你发送的太快了，请等待{remaining}秒后再发送。"
                        else:
                            image_reply = await asyncio.to_thread(
                                search_answer_from_image, raw, images[0].name
                            )
                        if image_reply and daily_status == FIRST_QUERY:
                            image_reply = f"{image_reply}\n{FIRST_QUERY_TIP}"

            if image_reply:
                reply = truncate_reply(image_reply)
            elif content:
                reply = truncate_reply(
                    await asyncio.to_thread(
                        handle_text_message,
                        content,
                        context,
                        mark_upload_succeeded,
                    )
                )
            else:
                return

            if reply:
                # NcatBot 的 event.reply 会自动引用 event.message_id。
                await event.reply(text=reply, at_sender=False)
                if upload_succeeded and isinstance(event, GroupMessageEvent):
                    await self._delete_upload_message_if_bot_admin(event)
        except Exception:
            self.logger.exception(
                "处理消息失败：source=%s scope_id=%s message_id=%s",
                source,
                scope_id,
                event.message_id,
            )

    async def _handle_user_profile_command(
        self,
        event: GroupMessageEvent | PrivateMessageEvent,
        content: str,
    ) -> bool:
        parsed = parse_user_command(content)
        if parsed is None:
            return False

        command, argument = parsed
        if not argument:
            usage = (
                "用户搜索失败: 关键词不能为空，用法：/searchuser 关键词"
                if command == "/searchuser"
                else "用户查询失败: user_id 不能为空，用法：/user user_id"
            )
            await event.reply(text=usage, at_sender=False)
            return True

        try:
            if command == "/searchuser":
                from .diaoxinxin import search_users

                users = await asyncio.to_thread(search_users, argument)
                await event.reply(text=truncate_reply(format_user_search(users)), at_sender=False)
                return True

            from .diaoxinxin import get_ai_summary, get_user_info

            info_result, summary_result = await asyncio.gather(
                asyncio.to_thread(get_user_info, argument),
                asyncio.to_thread(get_ai_summary, argument),
                return_exceptions=True,
            )
            if isinstance(info_result, BaseException):
                raise info_result
            info = info_result
            if isinstance(summary_result, BaseException):
                reply = (
                    f"{format_user_basic(argument, info)}\n\n"
                    "AI 评论行为总结暂不可用：读取总结状态失败。"
                )
                await event.reply(text=truncate_reply(reply), at_sender=False)
                self.logger.error(
                    "读取 AI 用户总结状态失败：user_id=%s error=%s",
                    argument,
                    summary_result,
                )
                return True
            summary = summary_result
            needs_generation = (
                summary.get("status") in {"none", "failed"}
                or summary.get("stale") is True
            )
            if not needs_generation and summary.get("status") == "ready":
                reply = f"{format_user_basic(argument, info)}\n\n{format_ai_summary(summary)}"
                await event.reply(text=truncate_reply(reply), at_sender=False)
                return True

            if not needs_generation:
                reply = (
                    f"{format_user_basic(argument, info)}\n\n"
                    f"AI 评论行为总结暂不可用：{summary.get('status') or '未知状态'}。"
                )
                await event.reply(text=truncate_reply(reply), at_sender=False)
                return True

            await event.reply(
                text=format_user_basic(argument, info, generating=True),
                at_sender=False,
            )
            task = asyncio.create_task(
                self._generate_and_reply_user_summary(event, argument),
                name=f"user-profile-{argument}",
            )
            self._user_profile_tasks.add(task)
            task.add_done_callback(self._user_profile_tasks.discard)
        except Exception as exc:
            self.logger.exception("用户命令处理失败：command=%s argument=%s", command, argument)
            await event.reply(text=f"用户查询失败: {self._api_error_message(exc)}", at_sender=False)
        return True

    async def _generate_and_reply_user_summary(
        self,
        event: GroupMessageEvent | PrivateMessageEvent,
        user_id: str,
    ) -> None:
        try:
            from .diaoxinxin import generate_ai_summary, wait_for_ai_summary

            try:
                summary = await asyncio.to_thread(generate_ai_summary, user_id)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 409:
                    raise
                summary = await asyncio.to_thread(wait_for_ai_summary, user_id)
            except httpx.TimeoutException:
                # 同步生成请求超时后，后端仍可能继续生成；改查缓存直到结果完成。
                summary = await asyncio.to_thread(wait_for_ai_summary, user_id)
            if summary.get("status") != "ready":
                reason = summary.get("lastError") or summary.get("status") or "未知错误"
                raise RuntimeError(str(reason))
            await event.reply(text=truncate_reply(format_ai_summary(summary)), at_sender=False)
        except Exception as exc:
            self.logger.exception("AI 用户总结生成失败：user_id=%s", user_id)
            await event.reply(
                text=f"AI 评论行为总结生成失败：{self._api_error_message(exc)}",
                at_sender=False,
            )

    @staticmethod
    def _api_error_message(exc: Exception) -> str:
        if isinstance(exc, httpx.HTTPStatusError):
            try:
                body = exc.response.json()
            except ValueError:
                body = {}
            return str(body.get("message") or f"接口返回 HTTP {exc.response.status_code}")
        return str(exc) or "未知错误"

    async def _delete_upload_message_if_bot_admin(self, event: GroupMessageEvent) -> None:
        try:
            login = await self.api.qq.query.get_login_info()
            bot_member = await self.api.qq.query.get_group_member_info(
                event.group_id,
                login.user_id,
            )
            if bot_member.role in {"admin", "owner"}:
                await self.api.qq.messaging.delete_msg(event.message_id)
        except Exception:
            self.logger.exception(
                "上传成功后撤回原消息失败：group_id=%s message_id=%s",
                event.group_id,
                event.message_id,
            )
