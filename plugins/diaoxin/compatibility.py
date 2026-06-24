"""项目级 NcatBot/NapCat 兼容处理。"""

from __future__ import annotations

from typing import Any, Callable


def ignore_unsupported_input_status_events(logger: Any) -> None:
    """忽略 NcatBot 5.5.6 尚未建模的 QQ 输入状态通知。

    NapCat 会发送 ``notice/notify/input_status``，但 NcatBot 5.5.6 的
    ``NoticeNotifySubType`` 只接受 poke、lucky_king 和 honor。该通知与本插件
    无关，提前丢弃可以避免 Pydantic 验证失败日志。
    """
    from ncatbot.adapter.napcat.parser import NapCatEventParser

    if getattr(NapCatEventParser.parse, "_diaoxin_ignores_input_status", False):
        return

    original_parse: Callable[..., Any] = NapCatEventParser.parse

    def parse_compatible(self: Any, raw_data: dict[str, Any]) -> Any:
        if (
            raw_data.get("post_type") == "notice"
            and raw_data.get("notice_type") == "notify"
            and raw_data.get("sub_type") == "input_status"
        ):
            return None
        return original_parse(self, raw_data)

    parse_compatible._diaoxin_ignores_input_status = True  # type: ignore[attr-defined]
    NapCatEventParser.parse = parse_compatible
    logger.info("已启用 NapCat input_status 兼容过滤")
