from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
import re
from collections.abc import Callable
from urllib.parse import parse_qs, urlparse


logger = logging.getLogger(__name__)
MAX_REPLY_LENGTH = 1800
FIRST_QUERY_TIP = (
    "【提示】请把题目的分享链接（做完后点击右下角的“分享”，点复制链接）"
    "发到群内上传题目，以获得更多查询次数。上传新题可得到更多查询次数~"
)
UPLOAD_REQUIRED_REPLY = "今日直接查询次数已用完，请先把题目的分享链接发到群内上传题目。"
XIAOMEI_URL_PATTERN = re.compile(r"https?://.*?(?=https?://|\s|$)")
XIAOMEI_UPLOAD_PATHS = {
    "/xiaomei/vote/jury/api/r/rediectByScene",
    "/xiaomei/static/fsb-share-h5",
}
INVALID_XIAOMEI_UPLOAD_PARAMS = object()


@dataclass(frozen=True)
class MessageContext:
    source: str
    message_id: str
    sender_id: str


def truncate_reply(content: str) -> str:
    return content if len(content) <= MAX_REPLY_LENGTH else content[: MAX_REPLY_LENGTH - 3] + "..."


def format_search_date(timestamp: object) -> str:
    if timestamp is None:
        return ""
    if isinstance(timestamp, str):
        value = timestamp.strip()
        if not value:
            return ""
        if value.isdigit():
            timestamp = int(value)
        else:
            try:
                return datetime.fromisoformat(value.replace("Z", "+00:00")).strftime("%Y-%m-%d")
            except ValueError:
                logger.error("时间戳格式无法解析：%s", value)
                return value
    if isinstance(timestamp, (int, float)):
        value = float(timestamp)
        if value > 10_000_000_000:
            value /= 1000
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d")
    return str(timestamp)


def format_search_answer(answer: dict) -> str:
    return "\n".join(
        [
            f"【题目】 {answer.get('user_review', '')}",
            f"【时间】 {format_search_date(answer.get('timestamp'))}",
            f"【答案】 {answer.get('answer', '')}  (比例  {answer.get('ratio_1', '')}:{answer.get('ratio_2', '')})",
        ]
    )


def extract_xiaomei_upload_params(content: str) -> list[tuple[str, str]] | None | object:
    upload_params: list[tuple[str, str]] = []
    has_invalid_params = False
    for match in XIAOMEI_URL_PATTERN.finditer(content):
        parsed = urlparse(match.group(0))
        if parsed.netloc != "zqt.meituan.com" or parsed.path not in XIAOMEI_UPLOAD_PATHS:
            continue
        params = parse_qs(parsed.query)
        user_id = params.get("userId", [""])[0]
        task_id = params.get("encryptMockTaskNo", [""])[0]
        padding_pos = task_id.find("==")
        if padding_pos != -1:
            task_id = task_id[: padding_pos + 2]
        if user_id and task_id.endswith("=="):
            upload_params.append((user_id, task_id))
        else:
            has_invalid_params = True
            logger.error("小美分享链接参数不符合规则")
    if upload_params:
        return upload_params
    return INVALID_XIAOMEI_UPLOAD_PARAMS if has_invalid_params else None


def handle_text_message(
    content: str,
    context: MessageContext,
    on_upload_success: Callable[[], None] | None = None,
) -> str:
    text = content.strip()
    if text == "/ping":
        return "pong"
    if text == "/help":
        return "可用命令：\n/search 题目 - 搜索题目答案\n/searchuser 关键词 - 搜索用户\n/user user_id - 查看用户基本信息和画像\n发送题目分享链接 - 上传题目\n发送题目图片 - 也可以搜索答案\n在别人的消息里@我，然后输入“锐评一下”，可以让我评价别人的消息。"
    if text == "/search" or text.startswith("/search "):
        keyword = text[len("/search") :].strip()
        if not keyword:
            return "搜题失败: 关键词不能为空"
        from .rate_limit import FIRST_QUERY, UPLOAD_REQUIRED, check_daily_query_limit

        limit_status = check_daily_query_limit(context.sender_id)
        if limit_status == UPLOAD_REQUIRED:
            return UPLOAD_REQUIRED_REPLY
        try:
            from .diaoxinxin import search_answers

            results = search_answers(keyword)
            reply = format_search_answer(results[0]) if results else "搜题失败: 未找到答案"
        except Exception:
            logger.exception("搜题未知错误：message_id=%s", context.message_id)
            reply = "搜题失败: 未知错误"
        return f"{reply}\n{FIRST_QUERY_TIP}" if limit_status == FIRST_QUERY else reply

    upload_params = extract_xiaomei_upload_params(text)
    if upload_params is INVALID_XIAOMEI_UPLOAD_PARAMS:
        return ""
    if upload_params is not None:
        from .diaoxinxin import upload_problem

        success_count = 0
        failure_count = 0
        failure_messages: list[str] = []
        for params in upload_params:
            try:
                result = upload_problem(*params)
            except Exception:
                logger.exception("上传题目未知错误：message_id=%s", context.message_id)
                failure_count += 1
                failure_messages.append("未知错误")
                continue
            if result.get("code") == 0:
                success_count += 1
            else:
                failure_count += 1
                failure_messages.append(str(result.get("message")))

        if success_count:
            from .rate_limit import record_daily_upload

            record_daily_upload(context.sender_id)
            if on_upload_success is not None:
                on_upload_success()
        if len(upload_params) == 1:
            if success_count:
                return "上传题目成功"
            return f"上传题目失败: {failure_messages[0]}"
        return f"批量上传完成：成功 {success_count} 个，失败 {failure_count} 个"
    # 非命令、非小美分享链接的普通消息保持静默。
    return ""
