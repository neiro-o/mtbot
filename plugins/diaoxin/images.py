from __future__ import annotations

from datetime import datetime
import logging
import re

from ncatbot.types import ImageAttachment

from .handlers import MessageContext, format_search_date


logger = logging.getLogger(__name__)


def log_image_attachments(context: MessageContext, images: list[ImageAttachment]) -> None:
    for index, image in enumerate(images, 1):
        logger.info(
            "收到图片：message_id=%s sender_id=%s index=%d name=%s size=%s url=%s",
            context.message_id, context.sender_id, index, image.name, image.size, image.url,
        )


def _format_date(value: object) -> str | None:
    text = str(value or "").strip()
    normalized = re.sub(r"[./]", "-", text)
    normalized = re.sub(r"年|月", "-", normalized).replace("日", "").strip()
    match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", normalized)
    if match:
        try:
            return datetime(*(int(part) for part in match.groups())).strftime("%Y-%m-%d")
        except ValueError:
            return None
    return None


def search_answer_from_image(image: ImageAttachment) -> str | None:
    try:
        from .ai import extract_img
        from .diaoxinxin import search_answers_from_image
        from .ocr import XIAOMEI_TRIGGER_SCORE, count_xiaomei_keywords

        if count_xiaomei_keywords(image.url) < XIAOMEI_TRIGGER_SCORE:
            return None
        extracted = extract_img(image.url)
        if not extracted:
            return "图片解析失败: 未提取到评价内容"
        content = (extracted.get("content") or "").strip()
        date = _format_date(extracted.get("date"))
        if not content:
            return "图片解析失败: 评价内容为空"
        if not date:
            return "图片解析失败: 评价日期为空或格式错误"
        results = search_answers_from_image(content, date)
        if not results:
            return f"原始评价: {content}\n搜题失败: 未找到答案"
        answer = results[0]
        review = answer.get("user_review", "").replace("\n", " ").strip()
        summary = content[:20] + ("..." if len(content) > 20 else "")
        return "\n".join([
            f"【原始评价】 {summary}", "", f"【题目】 {review}",
            f"【时间】 {format_search_date(answer.get('timestamp'))}",
            f"【答案】 {answer.get('answer', '')}  (比例 {answer.get('ratio_1', '')}:{answer.get('ratio_2', '')})",
        ])
    except Exception:
        logger.exception("图片解析搜题失败：name=%s", image.name)
        return "图片解析失败: 未知错误"

