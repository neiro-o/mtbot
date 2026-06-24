"""叼心题库 QQ 机器人插件。"""

from __future__ import annotations

import asyncio
from pathlib import Path

from ncatbot.core import registrar
from ncatbot.event.qq import GroupMessageEvent, PrivateMessageEvent
from ncatbot.plugin import NcatBotPlugin
from ncatbot.types import ImageAttachment
from dotenv import load_dotenv

from .compatibility import ignore_unsupported_input_status_events
from .handlers import MessageContext, handle_text_message, truncate_reply
from .images import log_image_attachments, search_answer_from_image
from .rate_limit import check_image_parse_rate_limit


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

    @registrar.qq.on_group_message()
    async def on_group_message(self, event: GroupMessageEvent) -> None:
        group_id = str(event.group_id)
        if group_id not in self.group_whitelist:
            return

        await self._handle_message(event, source="group", scope_id=group_id)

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

        try:
            attachments = await event.get_attachments()
            images = [item for item in attachments if isinstance(item, ImageAttachment)]
            if images:
                log_image_attachments(context, images)

            image_reply = None
            if images:
                remaining = check_image_parse_rate_limit(context.sender_id)
                if remaining:
                    image_reply = f"你发送的太快了，请等待{remaining}秒后再发送。"
                else:
                    image_reply = await asyncio.to_thread(search_answer_from_image, images[0])

            if image_reply:
                reply = truncate_reply(image_reply)
            elif content:
                reply = truncate_reply(await asyncio.to_thread(handle_text_message, content, context))
            else:
                return

            if reply:
                # NcatBot 的 event.reply 会自动引用 event.message_id。
                await event.reply(text=reply, at_sender=False)
        except Exception:
            self.logger.exception(
                "处理消息失败：source=%s scope_id=%s message_id=%s",
                source,
                scope_id,
                event.message_id,
            )
