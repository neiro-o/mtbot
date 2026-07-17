"""用户搜索和评论行为画像的命令解析与文本渲染。"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo


DISPLAY_TIMEZONE = ZoneInfo("Australia/Perth")


def parse_user_command(content: str) -> tuple[str, str] | None:
    text = content.strip()
    for command in ("/searchuser", "/user"):
        if text == command or text.startswith(f"{command} "):
            return command, text[len(command) :].strip()
    return None


def format_user_search(users: list[dict]) -> str:
    if not users:
        return "未找到匹配的用户，请更换关键词后重试。"
    lines = [
        f"{user.get('userId', '')}: {user.get('userName', '')}"
        for user in users
    ]
    lines.extend(["", "下一步请输入 /user {user_id} 查看用户基本信息和画像。"])
    return "\n".join(lines)


def format_user_basic(user_id: str, info: dict, *, generating: bool = False) -> str:
    malicious = "已被站内标记为恶意账号" if info.get("malicious") is True else "无"
    lines = [
        f"用户：{info.get('userName', '')}",
        f"UID：{user_id}",
        f"累计获赞：{info.get('likes', 0)}；评论回复：{info.get('replies', 0)}",
        f"账号标记：{malicious}",
    ]
    if generating:
        lines.extend(["", "AI 评论行为总结正在生成，完成后会自动发送。"])
    return "\n".join(lines)


def _join_labels(value: object) -> str:
    if not isinstance(value, list):
        return "暂无足够证据"
    labels = [str(item).strip() for item in value if str(item).strip()]
    return "、".join(labels) if labels else "暂无足够证据"


def _format_generated_at(value: object) -> str:
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return "未知时间"
    if timestamp > 10_000_000_000:
        timestamp /= 1000
    return datetime.fromtimestamp(timestamp, DISPLAY_TIMEZONE).strftime("%Y-%m-%d %H:%M")


def format_ai_summary(summary: dict) -> str:
    result = summary.get("result") if isinstance(summary.get("result"), dict) else {}
    profile = result.get("profile") if isinstance(result.get("profile"), dict) else {}
    evidence = result.get("evidence") if isinstance(result.get("evidence"), list) else []
    limitations = result.get("limitations") if isinstance(result.get("limitations"), list) else []

    lines = [
        f"AI 评论行为总结（生成于 {_format_generated_at(summary.get('generatedAt'))}）：",
        str(profile.get("summary") or "暂无足够证据"),
        "",
        "犀利点评：",
        str(result.get("roast") or "暂无足够证据"),
        "",
        f"表达风格：{_join_labels(profile.get('expressionStyle'))}",
        f"观点倾向：{_join_labels(profile.get('opinionTendency'))}",
        f"互动模式：{_join_labels(profile.get('interactionPattern'))}",
        "",
        "依据与限制：",
    ]
    for item in evidence:
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim") or "").strip()
        reason = str(item.get("reason") or "").strip()
        if claim or reason:
            lines.append(f"- {claim}：{reason}" if claim else f"- {reason}")
    clean_limitations = [str(item).strip() for item in limitations if str(item).strip()]
    lines.append(f"- 局限：{'；'.join(clean_limitations) if clean_limitations else '暂无补充说明'}")
    return "\n".join(lines)
