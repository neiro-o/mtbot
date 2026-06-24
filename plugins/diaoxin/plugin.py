"""叼心题库 QQ 机器人插件。"""

from __future__ import annotations

import asyncio
from pathlib import Path
import re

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
