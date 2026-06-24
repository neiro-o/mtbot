from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
import re
from urllib.parse import parse_qs, urlparse


logger = logging.getLogger(__name__)
MAX_REPLY_LENGTH = 1800
XIAOMEI_URL_PATTERN = re.compile(r"https?://[^\s]+")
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


def extract_xiaomei_upload_params(content: str) -> tuple[str, str] | None | object:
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
            return user_id, task_id
        logger.error("小美分享链接参数不符合规则")
        return INVALID_XIAOMEI_UPLOAD_PARAMS
    return None


def handle_text_message(content: str, context: MessageContext) -> str:
    text = content.strip()
    if text == "/ping":
        return "pong"
    if text == "/help":
        return "可用命令：\n/search {keyword} - 搜索题目答案\n发送题目分享链接上传题目\n发送题目图片也可以搜索答案"
    if text == "/search" or text.startswith("/search "):
        keyword = text[len("/search") :].strip()
        if not keyword:
            return "搜题失败: 关键词不能为空"
        try:
            from .diaoxinxin import search_answers

            results = search_answers(keyword)
            return format_search_answer(results[0]) if results else "搜题失败: 未找到答案"
        except Exception:
            logger.exception("搜题未知错误：message_id=%s", context.message_id)
            return "搜题失败: 未知错误"

    upload_params = extract_xiaomei_upload_params(text)
    if upload_params is INVALID_XIAOMEI_UPLOAD_PARAMS:
        return ""
    if upload_params is not None:
        try:
            from .diaoxinxin import upload_problem

            result = upload_problem(*upload_params)
            if result.get("code") == 0:
                return "上传题目成功"
            return f"上传题目失败: {result.get('message')}"
        except Exception:
            logger.exception("上传题目未知错误：message_id=%s", context.message_id)
            return "上传题目失败: 未知错误"
    # 非命令、非小美分享链接的普通消息保持静默。
    return ""
