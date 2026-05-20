#!/usr/bin/env python3
"""
QQ Official Bot - Alternative frontend for Lyric (mainland China users).

Uses QQ Bot Platform WebSocket API via botpy SDK (tencent-connect/botpy).
This is the OFFICIAL QQ Bot API — no ban risk, no account hijacking.
The bot runs in sandbox mode by default; only the owner and designated
testers can interact with it.

Setup:
  1. Create a bot at https://q.qq.com (QQ开放平台)
  2. Get AppID and AppSecret from developer settings
  3. Add yourself as a tester for sandbox mode
  4. Set QQ_BOT_APP_ID and QQ_BOT_SECRET in .env

For private chat: users send messages directly to the bot.
For group chat: add the bot to a group, users @mention it.
"""

import os
import asyncio
import logging
import time
import re
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("qqbot")
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# --- Configuration (from .env) ---
QQ_BOT_APP_ID = os.getenv("QQ_BOT_APP_ID")
QQ_BOT_SECRET = os.getenv("QQ_BOT_SECRET")
CHAT_API_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")
CHAT_API_TIMEOUT = int(os.getenv("CHAT_API_TIMEOUT", "180"))
ASSISTANT_NAME = os.getenv("ASSISTANT_NAME", "lyric")
QQ_SANDBOX = os.getenv("QQ_SANDBOX", "true").lower() != "false"

# === Chat API Client ===

chat_session = requests.Session()
chat_session.headers.update({"Connection": "keep-alive"})


def chat_with_api(user_message: str, chat_id: str) -> Optional[str]:
    """Forward user message to the Lyric chat API and return the response."""
    payload = {
        "messages": [{"role": "user", "content": f"[{time.asctime()}] {user_message}"}],
        "chat_id": chat_id,
    }
    try:
        response = chat_session.post(
            CHAT_API_URL, json=payload, timeout=CHAT_API_TIMEOUT
        )
        response.raise_for_status()
        result = response.text
        if result and len(result) >= 2:
            if (result[0] == '"' and result[-1] == '"') or (
                result[0] == "'" and result[-1] == "'"
            ):
                result = result[1:-1]
                result = (
                    result.replace('\\"', '"')
                    .replace("\\'", "'")
                    .replace("\\n", "\n")
                )
        return result
    except requests.Timeout:
        logger.error("Chat API timeout")
        return None
    except requests.RequestException as e:
        logger.error(f"Chat API error: {e}")
        return None


# === Utility Functions ===

def _clean_display_content(text: str) -> str:
    """Remove internal XML tags from response for clean QQ display."""
    text = re.sub(r"<emo>[\s\S]*?</emo>", "", text)
    text = re.sub(r"<inf>[\s\S]*?</inf>", "", text)
    text = re.sub(r"<mem>[\s\S]*?</mem>", "", text)
    text = re.sub(r"<photo>", "", text)
    return text.strip()


def _split_long_message(text: str, max_len: int = 1800) -> list:
    """Split long text into chunks that fit QQ's message length limit."""
    if len(text) <= max_len:
        return [text]
    parts = []
    remaining = text
    while len(remaining) > max_len:
        split_idx = remaining.rfind("\n", 0, max_len)
        if split_idx == -1 or split_idx < max_len // 2:
            split_idx = max_len
        parts.append(remaining[:split_idx])
        remaining = remaining[split_idx:].lstrip()
    if remaining:
        parts.append(remaining)
    return parts


def _extract_user_id(message) -> str:
    """Extract a stable user identifier from various message types."""
    author = getattr(message, "author", None)
    if author is None:
        return "unknown"
    for attr in ("user_openid", "member_openid", "id"):
        val = getattr(author, attr, None)
        if val:
            return val
    return str(author)


def _extract_content(message) -> str:
    """Extract and clean message content, stripping @mention prefix for groups."""
    content = getattr(message, "content", "") or ""
    content = content.strip()
    # QQ group @mentions arrive as <@!botid> text
    if content.startswith("<@!"):
        end = content.find(">")
        if end != -1:
            content = content[end + 1 :].strip()
    return content


# === QQ Bot Client ===

try:
    import botpy
    from botpy import Client, Intents
    from botpy.message import Message as GuildMessage

    HAS_BOTPY = True
except ImportError:
    HAS_BOTPY = False
    logger.warning(
        "botpy not installed. Install with: pip install qq-botpy"
    )


if HAS_BOTPY:

    class LyricQQBot(Client):
        """QQ Bot that bridges messages to Lyric's chat API."""

        async def on_ready(self):
            logger.info(f"QQ Bot [{self.robot.name}] connected and ready")

        # ---- C2C Private Chat ----

        async def on_c2c_message_create(self, message):
            """Handle private chat (C2C) messages."""
            try:
                user_id = _extract_user_id(message)
                content = _extract_content(message)

                logger.info(f"C2C [{user_id}]: {content[:120]}")

                if not content:
                    return

                if content in ("/start", "开始", "/help"):
                    await self._reply_c2c(
                        message, user_id, f"嗨～我是{ASSISTANT_NAME}！有什么可以帮你的吗？(๑•̀ㅂ•́)و✧"
                    )
                    return

                reply = chat_with_api(content, f"qq_c2c_{user_id}")

                if reply is None:
                    await self._reply_c2c(message, user_id, "请求超时，请稍后重试～")
                    return

                await self._send_c2c_reply(message, user_id, reply)

            except Exception:
                logger.exception("Error handling C2C message")

        async def _reply_c2c(self, message, user_id: str, text: str):
            """Send a single reply in C2C context."""
            try:
                await self.api.post_c2c_message(
                    openid=user_id, content=text, msg_id=getattr(message, "id", "")
                )
            except Exception:
                # Fallback: try without msg_id
                await self.api.post_c2c_message(openid=user_id, content=text)

        async def _send_c2c_reply(self, message, user_id: str, text: str):
            """Send reply to C2C, splitting if needed."""
            text = _clean_display_content(text)
            parts = _split_long_message(text)
            for i, part in enumerate(parts):
                if i == 0:
                    try:
                        await self.api.post_c2c_message(
                            openid=user_id,
                            content=part,
                            msg_id=getattr(message, "id", ""),
                        )
                    except Exception:
                        await self.api.post_c2c_message(openid=user_id, content=part)
                else:
                    await self.api.post_c2c_message(openid=user_id, content=part)
                    await asyncio.sleep(0.6)

        # ---- Group @Mention ----

        async def on_group_at_message_create(self, message):
            """Handle group @mention messages."""
            try:
                group_id = getattr(message, "group_openid", "unknown")
                user_id = _extract_user_id(message)
                content = _extract_content(message)

                logger.info(f"Group [{group_id}] @{user_id}: {content[:120]}")

                if not content:
                    return

                reply = chat_with_api(content, f"qq_group_{group_id}")

                if reply is None:
                    await self._reply_group(message, group_id, "请求超时，请稍后重试～")
                    return

                await self._send_group_reply(message, group_id, reply)

            except Exception:
                logger.exception("Error handling group message")

        async def _reply_group(self, message, group_id: str, text: str):
            """Send a single reply in group context."""
            try:
                await self.api.post_group_message(
                    group_openid=group_id,
                    content=text,
                    msg_id=getattr(message, "id", ""),
                )
            except Exception:
                await self.api.post_group_message(group_openid=group_id, content=text)

        async def _send_group_reply(self, message, group_id: str, text: str):
            """Send reply to group, splitting if needed."""
            text = _clean_display_content(text)
            parts = _split_long_message(text)
            for i, part in enumerate(parts):
                if i == 0:
                    try:
                        await self.api.post_group_message(
                            group_openid=group_id,
                            content=part,
                            msg_id=getattr(message, "id", ""),
                        )
                    except Exception:
                        await self.api.post_group_message(
                            group_openid=group_id, content=part
                        )
                else:
                    await self.api.post_group_message(
                        group_openid=group_id, content=part
                    )
                    await asyncio.sleep(0.6)

        # ---- Guild Channel @Mention ----

        async def on_at_message_create(self, message: GuildMessage):
            """Handle guild channel @mention messages (legacy guild support)."""
            try:
                content = _extract_content(message)
                channel_id = getattr(message, "channel_id", "unknown")

                logger.info(f"Guild [{channel_id}]: {content[:120]}")

                if not content:
                    return

                reply = chat_with_api(content, f"qq_guild_{channel_id}")

                if reply is None:
                    await message.reply(content="请求超时，请稍后重试～")
                    return

                reply = _clean_display_content(reply)
                await message.reply(content=reply)

            except Exception:
                logger.exception("Error handling guild message")

        # ---- Guild Direct Message ----

        async def on_direct_message_create(self, message):
            """Handle guild direct messages."""
            try:
                user_id = _extract_user_id(message)
                content = _extract_content(message)
                guild_id = getattr(message, "guild_id", "unknown")

                logger.info(f"Guild DM [{guild_id}/{user_id}]: {content[:120]}")

                if not content:
                    return

                reply = chat_with_api(content, f"qq_dm_{guild_id}_{user_id}")

                if reply is None:
                    await message.reply(content="请求超时，请稍后重试～")
                    return

                reply = _clean_display_content(reply)
                await message.reply(content=reply)

            except Exception:
                logger.exception("Error handling guild DM")


def main():
    """Entry point for the QQ bot."""
    if not HAS_BOTPY:
        logger.error(
            "qq-botpy is required. Install with: pip install qq-botpy"
        )
        return 1

    if not QQ_BOT_APP_ID or not QQ_BOT_SECRET:
        logger.error("QQ_BOT_APP_ID and QQ_BOT_SECRET must be set in .env")
        logger.error("Get them from https://q.qq.com → Developer Settings")
        return 1

    logger.info(f"Starting QQ Bot (sandbox={QQ_SANDBOX})")
    logger.info(f"Chat API: {CHAT_API_URL}")

    # Enable all public intents: guild channels, C2C, group @mentions
    intents = Intents.default()

    client = LyricQQBot(intents=intents, is_sandbox=QQ_SANDBOX)
    client.run(appid=QQ_BOT_APP_ID, secret=QQ_BOT_SECRET)


if __name__ == "__main__":
    main()
