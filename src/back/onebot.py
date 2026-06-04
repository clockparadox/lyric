#!/usr/bin/env python3
"""
OneBot v11 Bot — Run Lyric on a personal QQ account.

Uses the OneBot v11 reverse WebSocket protocol to connect to a QQ client
plugin (NapCatQQ, LLOneBot, etc.) running on the same machine. All messages
are processed locally — no data goes through QQ's official bot servers.

⚠️ IMPORTANT: Using a personal QQ account for automation violates QQ's ToS.
There is a risk of account restriction/ban, especially with high message
volume or group-wide broadcasting. Mitigations:
  - Do NOT send unsolicited messages to users or groups
  - Only reply to messages that @mention the bot (for groups)
  - Keep reply rate reasonable (built-in rate limiting)
  - Do not use the account for spam or advertising

Setup:
  1. Install a OneBot-compatible QQ client plugin:
     - NapCatQQ: https://github.com/NapNeko/NapCatQQ
     - LLOneBot: https://github.com/LLOneBot/LLOneBot
  2. Configure the plugin with reverse WebSocket:
     - WS server host: 127.0.0.1
     - WS server port: 3001 (or as configured)
     - Access token: set in both plugin and ONEBOT_ACCESS_TOKEN
  3. Set ONEBOT_WS_URL and ONEBOT_ACCESS_TOKEN in .env
  4. Run: python src/back/onebot.py

Privacy guarantees (vs official QQ Bot API):
  - Messages are encrypted by QQ's own protocol between client and server
  - Message content is only decrypted locally by the QQ client plugin
  - Our bot receives decrypted content over localhost WebSocket
  - No third party (including Tencent's bot servers) can read the messages
"""

import os
import asyncio
import json
import logging
import time
import re
from typing import Optional

import aiohttp
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("onebot")
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# --- Configuration ---
ONEBOT_WS_URL = os.getenv("ONEBOT_WS_URL", "ws://127.0.0.1:3001")
ONEBOT_ACCESS_TOKEN = os.getenv("ONEBOT_ACCESS_TOKEN", "")
CHAT_API_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")
CHAT_API_TIMEOUT = int(os.getenv("CHAT_API_TIMEOUT", "180"))
ASSISTANT_NAME = os.getenv("ASSISTANT_NAME", "lyric")
ONEBOT_BOT_QQ = os.getenv("ONEBOT_BOT_QQ", "")  # Bot's own QQ number
ONEBOT_GROUP_ONLY_AT = os.getenv("ONEBOT_GROUP_ONLY_AT", "true").lower() != "false"

# Rate limiting: max replies per second per chat
RATE_LIMIT_INTERVAL = float(os.getenv("ONEBOT_RATE_LIMIT", "0.5"))
STATUS_NOTIFY = os.getenv("STATUS_NOTIFY", "").lower() == "true"
_last_reply_time: dict[str, float] = {}

# === QQ Sticker Mapping ===
# Place sticker images in src/back/stickers/<emotion>/
# Enable with STICKER_ENABLE=true in .env
STICKER_ENABLE = os.getenv("STICKER_ENABLE", "").lower() == "true"
STICKER_DIR = os.path.join(os.path.dirname(__file__), "stickers") if STICKER_ENABLE else ""
_EMOJI_MAP = {
    "愉悦": [14, 27, 85, 101, 144, 176],
    "悲伤": [5, 9, 36, 37, 106],
    "担忧": [53, 54, 107, 109],
    "愤怒": [4, 12, 267, 268],
    "惊讶": [0, 96, 123, 175],
    "恐惧": [110, 111, 178],
    "平静": [23, 74, 75, 78],
    "思考": [18, 19, 20, 21, 22],
    "得意": [13, 77, 82, 105],
    "好奇": [1, 2, 74, 266],
}

_last_sticker: dict[str, str] = {}


def _pick_sticker(emotions: list[str]) -> Optional[str]:
    """Pick a sticker image, avoiding repeats per emotion."""
    if STICKER_DIR and os.path.isdir(STICKER_DIR):
        import random as _random
        for emo in emotions:
            emo_stripped = emo.strip()
            emo_dir = os.path.join(STICKER_DIR, emo_stripped)
            if os.path.isdir(emo_dir):
                files = [f for f in os.listdir(emo_dir)
                         if f.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'))]
                if not files:
                    logger.debug(f"Sticker: no image files in {emo_stripped}")
                    continue
                if len(files) == 1:
                    chosen = files[0]
                else:
                    last = _last_sticker.get(emo_stripped)
                    candidates = [f for f in files if f != last] or files
                    chosen = _random.choice(candidates)
                _last_sticker[emo_stripped] = chosen
                logger.info(f"Sticker: emo={emo_stripped}, picked={chosen}, files={len(files)}")
                return os.path.join(emo_dir, chosen)
            logger.debug(f"Sticker: no dir for {emo_stripped}")
    logger.debug(f"Sticker: STICKER_DIR empty or disabled")
    return None

# === Chat API Client ===

chat_session: Optional[aiohttp.ClientSession] = None


def _get_session() -> aiohttp.ClientSession:
    global chat_session
    if chat_session is None or chat_session.closed:
        timeout = aiohttp.ClientTimeout(total=CHAT_API_TIMEOUT)
        chat_session = aiohttp.ClientSession(timeout=timeout)
    return chat_session


async def chat_with_api(user_message: str, chat_id: str, is_admin: bool = False, user_id: str = "") -> Optional[str]:
    """Forward message to the Lyric chat API and return the response."""
    payload = {
        "messages": [
            {"role": "user", "content": f"[{time.asctime()}] {user_message}"}
        ],
        "chat_id": chat_id,
        "is_admin": is_admin,
        "user_id": user_id,
    }
    return await _post_chat(payload)


async def chat_with_api_vision(text: str, image_data_urls: list, chat_id: str, is_admin: bool = False, user_id: str = "") -> Optional[str]:
    """Forward message with images (as image_url) to the Lyric chat API."""
    content = [{"type": "text", "text": f"[{time.asctime()}] {text}"}]
    for url in image_data_urls:
        content.append({"type": "image_url", "image_url": {"url": url}})
    payload = {
        "messages": [{"role": "user", "content": content}],
        "chat_id": chat_id,
        "is_admin": is_admin,
        "user_id": user_id,
    }
    return await _post_chat(payload)


async def _post_chat(payload: dict) -> Optional[str]:
    """Send a payload to the Lyric chat API and return the text result."""
    session = _get_session()
    try:
        async with session.post(CHAT_API_URL, json=payload) as resp:
            await resp.read()
            if resp.status != 200:
                body = await resp.text()
                logger.error(f"Chat API HTTP {resp.status}: {body[:500]}")
                return f"[API错误 {resp.status}] {body[:100]}"
            result = await resp.text()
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
    except asyncio.TimeoutError:
        logger.error(f"Chat API timeout after {CHAT_API_TIMEOUT}s")
        return "[请求超时]"
    except aiohttp.ClientError as e:
        logger.error(f"Chat API error: {e}")
        return f"[API错误] {e}"


# === Utility ===

async def _download_and_describe_image(url: str) -> Optional[str]:
    """Download an image from QQ URL and run vision model on it."""
    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()

        from vision import describe_image
        return describe_image(data)
    except Exception as e:
        logger.warning(f"Image download/vision failed: {e}")
        return None


async def _download_and_extract_file(url: str, filename: str) -> Optional[str]:
    """Download a file from QQ and extract text content using markitdown."""
    import aiohttp as _aiohttp
    import tempfile, os as _os

    try:
        async with _aiohttp.ClientSession() as session:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()

        suffix = _os.path.splitext(filename)[1] or ".tmp"
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            f.write(data)
            tmp_path = f.name

        try:
            from markitdown import MarkItDown
            md = MarkItDown()
            result = md.convert(tmp_path)
            text = result.text_content.strip()
            logger.info(f"Extracted {len(text)} chars from {filename}")
            return text
        finally:
            _os.unlink(tmp_path)
    except Exception as e:
        logger.warning(f"Failed to extract file {filename}: {e}")
        return None

def _clean_display_content(text: str) -> str:
    """Remove internal XML tags from response for clean display."""
    text = re.sub(r"<emo>[\s\S]*?</emo>", "", text)
    text = re.sub(r"<inf>[\s\S]*?</inf>", "", text)
    text = re.sub(r"<mem>[\s\S]*?</mem>", "", text)
    text = re.sub(r"<photo>", "", text)
    return text.strip()


def _split_long_message(text: str, max_len: int = 2000) -> list:
    """Split long text into chunks, first by \\r\\n then by length."""
    # Split by [split] marker for multi-message simulation
    if "[split]" in text:
        parts = [p.strip() for p in text.split("[split]") if p.strip()]
        if len(parts) > 1:
            return parts
        # Filter empty parts and strip whitespace
        return [p.strip() for p in parts if p.strip()]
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


def _extract_plain_text(raw_message) -> tuple[str, list[dict] | None]:
    """
    Extract plain text from message, handling both CQ string and array formats.
    Returns (text, files_list) where files_list contains {url, name, size} dicts.
    """
    files = []
    text_parts = []
    quote_text = ""

    if isinstance(raw_message, list):
        for seg in raw_message:
            if not isinstance(seg, dict):
                continue
            seg_type = seg.get("type", "")
            if seg_type == "text":
                text_parts.append(seg.get("data", {}).get("text", ""))
            elif seg_type == "image":
                text_parts.append("[图片]")
            elif seg_type == "at":
                qq = seg.get("data", {}).get("qq", "")
                text_parts.append(f"@{qq}")
            elif seg_type == "file":
                files.append(seg.get("data", {}))
                text_parts.append("[文件]")
            elif seg_type == "reply":
                qid = seg.get("data", {}).get("id", "")
                qtext = seg.get("data", {}).get("text", "")
                if qtext:
                    quote_text = qtext
                elif qid:
                    quote_text = f"[msg_id={qid}]"
        if quote_text:
            text_parts.insert(0, f"[引用: {quote_text}]\n")
        return "".join(text_parts).strip(), (files if files else None)

    # CQ string format
    text = raw_message
    file_matches = re.findall(r"\[CQ:file,([^\]]*)\]", text)
    if file_matches:
        for m in file_matches:
            data = {}
            for kv in m.split(","):
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    data[k.strip()] = v.strip()
            files.append(data)
        text_parts.append("[文件]")
    text = re.sub(r"\[CQ:file,[^\]]*\]", "[文件]", text)
    # Handle CQ reply
    reply_match = re.search(r"\[CQ:reply,id=(\d+)[^\]]*\]", text)
    if reply_match:
        qid = reply_match.group(1)
        quote_text = f"[msg_id={qid}]"
        text_parts.insert(0, f"[引用: {quote_text}]\n")
    text = re.sub(r"\[CQ:reply,[^\]]*\]", "", text)
    text = re.sub(r"\[CQ:image,[^\]]*\]", "[图片]", text)
    text = re.sub(r"\[CQ:at,qq=(\d+)[^\]]*\]", r"@\1", text)
    text = re.sub(r"\[CQ:[^\]]+\]", "", text)
    text_parts.append(text)
    return "".join(text_parts).strip(), (files if files else None)


async def _check_rate_limit(chat_key: str) -> bool:
    """Enforce per-chat rate limiting. Returns True if OK to send."""
    now = time.monotonic()
    last = _last_reply_time.get(chat_key, 0)
    if now - last < RATE_LIMIT_INTERVAL:
        return False
    _last_reply_time[chat_key] = now
    return True


# === OneBot v11 WebSocket Client ===

try:
    import websockets
    from websockets.exceptions import ConnectionClosedOK, ConnectionClosedError

    ConnectionClosed = (ConnectionClosedOK, ConnectionClosedError)

    HAS_WEBSOCKETS = True
except ImportError:
    HAS_WEBSOCKETS = False
    logger.error("websockets library required. Install: pip install websockets")


# === Message Batching ===
# Combines rapid-fire messages within BATCH_TIMEOUT seconds into one

BATCH_TIMEOUT = float(os.getenv("BATCH_TIMEOUT", "30"))
_batch_buffers: dict[str, list[str]] = {}
_batch_timers: dict[str, asyncio.Task] = {}
_batch_callbacks: dict[str, object] = {}
_instant_mode: set[str] = set()  # users who have temporarily disabled batching
_pending_reply: set[str] = set()  # chat keys with an API request in flight


async def _flush_batch(user_key: str):
    messages = _batch_buffers.pop(user_key, [])
    _batch_timers.pop(user_key, None)
    callback = _batch_callbacks.pop(user_key, None)
    if not messages or not callback:
        return
    combined = "\n".join(messages)
    await callback(combined)


def _enqueue_batch(user_key: str, text: str, callback):
    if user_key not in _batch_buffers:
        _batch_buffers[user_key] = []
    _batch_buffers[user_key].append(text)
    _batch_callbacks[user_key] = callback
    old_timer = _batch_timers.pop(user_key, None)
    if old_timer:
        old_timer.cancel()

    async def delayed_flush():
        await asyncio.sleep(BATCH_TIMEOUT)
        await _flush_batch(user_key)

    _batch_timers[user_key] = asyncio.create_task(delayed_flush())


class OneBotClient:
    """OneBot v11 reverse WebSocket client for personal QQ account bot."""

    def __init__(self):
        self.ws_url = ONEBOT_WS_URL
        self.access_token = ONEBOT_ACCESS_TOKEN
        self.bot_qq = ONEBOT_BOT_QQ
        self._conn: Optional["websockets.WebSocketClientProtocol"] = None
        self._running = False
        self._echo_counter = 0
        self._reconnect_delay = 1
        self._reconnect_count = 0

    async def _connect(self) -> bool:
        """Connect to the OneBot WebSocket server."""
        try:
            kwargs = {
                "ping_interval": 20,
                "ping_timeout": 10,
                "close_timeout": 5,
                "max_size": 2**20,
            }
            if self.access_token:
                kwargs["additional_headers"] = {
                    "Authorization": f"Bearer {self.access_token}"
                }
            self._conn = await websockets.connect(self.ws_url, **kwargs)
            logger.info(f"Connected to OneBot @ {self.ws_url}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to OneBot: {e}")
            return False

    async def _reconnect_loop(self):
        """Reconnect with exponential backoff."""
        max_delay = 60
        attempt = 0

        while self._running and attempt < 10:
            if attempt > 0:
                wait = min(1 * (2 ** (attempt - 1)), max_delay)
                logger.info(f"Reconnecting in {wait}s (attempt {attempt})...")
                await asyncio.sleep(wait)

            if await self._connect():
                self._reconnect_count = 0
                return
            attempt += 1

        logger.error("Max reconnect attempts reached. Stopping.")
        self._running = False

    async def _send_api(self, action: str, params: dict) -> Optional[dict]:
        """Send an API call to the OneBot server and wait for response."""
        if not self._conn:
            return None

        self._echo_counter += 1
        echo = str(self._echo_counter)
        payload = {"action": action, "params": params, "echo": echo}

        try:
            await self._conn.send(json.dumps(payload))
            # Wait for the response with matching echo
            timeout = 10
            start = time.monotonic()
            while time.monotonic() - start < timeout:
                try:
                    raw = await asyncio.wait_for(self._conn.recv(), timeout=2)
                    resp = json.loads(raw)
                    if resp.get("echo") == echo:
                        return resp.get("data")
                except asyncio.TimeoutError:
                    continue
            return None
        except Exception as e:
            logger.error(f"API call '{action}' failed: {e}")
            return None

    async def send_private_msg(self, user_id: int, text: str):
        """Send a private message."""
        await self._send_api("send_private_msg", {
            "user_id": user_id,
            "message": text,
            "auto_escape": False,
        })

    async def send_group_msg(self, group_id: int, text: str):
        """Send a group message."""
        await self._send_api("send_group_msg", {
            "group_id": group_id,
            "message": text,
            "auto_escape": False,
        })

    # ---- Message handlers ----

    async def _handle_private_message(self, event: dict):
        """Handle a private (C2C) message event."""
        try:
            user_id = event.get("user_id")
            raw_message = event.get("raw_message", "")
            message_id = event.get("message_id")

            if not user_id or not raw_message:
                return

            text, files = _extract_plain_text(raw_message)
            img_msg = event.get("message", raw_message)
            image_urls = []
            if isinstance(img_msg, list):
                for seg in img_msg:
                    if isinstance(seg, dict) and seg.get("type") == "image":
                        url = seg.get("data", {}).get("url", "")
                        if url:
                            image_urls.append(url)
            vision_data_urls = []
            if image_urls:
                logger.info(f"Found {len(image_urls)} image(s), running vision...")
                for url in image_urls[:3]:
                    if STATUS_NOTIFY:
                        await self.send_private_msg(user_id, "[正在看图...]")
                    desc = await _download_and_describe_image(url)
                    if desc:
                        if desc.startswith("data:"):
                            vision_data_urls.append(desc)
                        else:
                            text = f"{desc}\n{text}" if text else desc
                            logger.info(f"Vision result: {desc[:200]}")
                    else:
                        logger.warning("Vision returned no description — model not loaded?")
            # Process file attachments
            if files:
                for f in files:
                    url = f.get("url", "")
                    name = f.get("name", f.get("file_name", "file"))
                    if url:
                        logger.info(f"Private [{user_id}]: file {name}")
                        if STATUS_NOTIFY:
                            await self.send_private_msg(user_id, f"[正在阅读 {name}...]")
                        extracted = await _download_and_extract_file(url, name)
                        if extracted:
                            text = f"[文件名: {name}]\n{extracted}\n\n{text}" if text else f"[文件名: {name}]\n{extracted}"
                        else:
                            text = f"[无法读取文件: {name}] {text}" if text else f"[无法读取文件: {name}]"
            logger.info(f"Private [{user_id}]: {text[:120]}")

            if not text:
                return

            # Greeting triggers — ignore, same as Telegram /start
            if text in ("/start", "开始", "/help", "/menu", "/status"):
                await self.send_private_msg(
                    user_id,
                    f"嗨～我是{ASSISTANT_NAME}！有什么可以帮你的吗？(๑•̀ㅂ•́)و✧",
                )
                return

            # Security: block dangerous messages
            from security import block_message, sanitize_message, is_admin as check_admin
            blocked, reason = block_message(text)
            if blocked:
                logger.warning(f"BLOCKED private message from {user_id}: {reason}")
                await self.send_private_msg(user_id, "[该消息因安全原因被拦截]")
                return

            # /instant — temporarily disable batching for this user
            if text == "/instant":
                _instant_mode.add(f"batch_private_{user_id}")
                await self.send_private_msg(user_id, "[即时模式开启，消息不再合并]")
                return
            if text == "/uninstant":
                _instant_mode.discard(f"batch_private_{user_id}")
                await self.send_private_msg(user_id, "[即时模式关闭，消息恢复合并]")
                return

            # Sanitize prompt injection
            text, threats = sanitize_message(text)

            chat_key = f"private_{user_id}"
            if not await _check_rate_limit(chat_key):
                return

            admin = check_admin(str(user_id))
            user_key = f"batch_private_{user_id}"

            if chat_key in _pending_reply:
                async def _send_private_queued(msg_text: str):
                    reply = await chat_with_api(msg_text, f"onebot_private_{user_id}", is_admin=admin, user_id=str(user_id))
                    await self._send_reply(reply, user_id=user_id)
                _enqueue_batch(user_key, text, _send_private_queued)
            elif vision_data_urls:
                _pending_reply.add(chat_key)
                try:
                    reply = await chat_with_api_vision(text, vision_data_urls, f"onebot_private_{user_id}", is_admin=admin, user_id=str(user_id))
                    await self._send_reply(reply, user_id=user_id)
                finally:
                    _pending_reply.discard(chat_key)
            elif user_key in _instant_mode:
                _pending_reply.add(chat_key)
                try:
                    reply = await chat_with_api(text, f"onebot_private_{user_id}", is_admin=admin, user_id=str(user_id))
                    await self._send_reply(reply, user_id=user_id)
                finally:
                    _pending_reply.discard(chat_key)
            else:
                async def _send_private(msg_text: str):
                    _pending_reply.add(chat_key)
                    try:
                        reply = await chat_with_api(msg_text, f"onebot_private_{user_id}", is_admin=admin, user_id=str(user_id))
                        await self._send_reply(reply, user_id=user_id)
                    finally:
                        _pending_reply.discard(chat_key)
                _enqueue_batch(user_key, text, _send_private)

        except Exception:
            logger.exception("Error handling private message")

    async def _handle_group_message(self, event: dict):
        """Handle a group message event."""
        try:
            group_id = event.get("group_id")
            user_id = event.get("user_id")
            raw_message = event.get("raw_message", "")
            message_id = event.get("message_id")
            sender = event.get("sender", {})
            sender_card = sender.get("card", "") or sender.get("nickname", "")

            if not group_id or not raw_message:
                return

            text, img_msg, files = _extract_plain_text(raw_message)
            # Process images: download and run vision model
            img_msg = event.get("message", raw_message)
            image_urls = []
            if isinstance(img_msg, list):
                for seg in img_msg:
                    if isinstance(seg, dict) and seg.get("type") == "image":
                        url = seg.get("data", {}).get("url", "")
                        if url:
                            image_urls.append(url)
            vision_data_urls = []
            if image_urls:
                logger.info(f"Found {len(image_urls)} image(s), running vision...")
                for url in image_urls[:3]:
                    if STATUS_NOTIFY:
                        await self.send_private_msg(user_id, "[正在看图...]")
                    desc = await _download_and_describe_image(url)
                    if desc:
                        if desc.startswith("data:"):
                            vision_data_urls.append(desc)
                        else:
                            text = f"{desc}\n{text}" if text else desc
                            logger.info(f"Vision result: {desc[:200]}")
                    else:
                        logger.warning("Vision returned no description — model not loaded?")
            # Process file attachments
            if files:
                for f in files:
                    url = f.get("url", "")
                    name = f.get("name", f.get("file_name", "file"))
                    if url:
                        if STATUS_NOTIFY:
                            await self.send_group_msg(group_id, f"[正在阅读 {name}...]")
                        extracted = await _download_and_extract_file(url, name)
                        if extracted:
                            text = f"[文件名: {name}]\n{extracted}\n\n{text}" if text else f"[文件名: {name}]\n{extracted}"
                        else:
                            text = f"[无法读取文件: {name}] {text}" if text else f"[无法读取文件: {name}]"

            # Check if bot is @mentioned — NapCat sends array format, not CQ string
            is_at_bot = False
            message_raw = event.get("message", "")
            if isinstance(message_raw, list):
                for seg in message_raw:
                    if isinstance(seg, dict) and seg.get("type") == "at":
                        if str(seg.get("data", {}).get("qq", "")) == self.bot_qq:
                            is_at_bot = True
                            break
            elif self.bot_qq and f"qq={self.bot_qq}" in str(message_raw):
                is_at_bot = True
            logger.info(f"Group [{group_id}] msg: bot_qq={self.bot_qq}, raw_msg={message_raw[:150]}, is_at={is_at_bot}, group_only={ONEBOT_GROUP_ONLY_AT}")

            # If group_only_at mode and bot is not explicitly @mentioned, skip
            if ONEBOT_GROUP_ONLY_AT and not is_at_bot:
                logger.debug(f"Group [{group_id}] message skipped: not @ bot (bot_qq={self.bot_qq})")
                return

            # Skip if it's the bot's own message
            if str(user_id) == self.bot_qq:
                return

            logger.info(f"Group [{group_id}] {sender_card}({user_id}): {text[:120]}")

            if not text:
                return

            # === Security: Block dangerous messages at the gate ===
            from security import block_message, sanitize_message, is_admin as check_admin
            blocked, reason = block_message(text)
            if blocked:
                logger.warning(f"BLOCKED group message from {user_id}: {reason}")
                await self.send_group_msg(group_id, "[该消息因安全原因被拦截]")
                return

            # Sanitize prompt injection
            text, threats = sanitize_message(text)

            # Group uses shared conversation history, users distinguished by 【name】 prefix
            chat_id = f"onebot_group_{group_id}"

            chat_key = f"group_{group_id}"
            if not await _check_rate_limit(chat_key):
                return

            # Prefix with sender name for group context via 【】 markers
            if sender_card:
                full_text = f"【{sender_card}】{text}"
            else:
                full_text = f"【用户{user_id}】{text}"

            # Pass is_admin flag to the API
            admin = check_admin(str(user_id))
            group_key = f"batch_group_{group_id}"

            if chat_key in _pending_reply:
                async def _send_group_queued(msg_text: str):
                    reply = await chat_with_api(msg_text, chat_id, is_admin=admin)
                    await self._send_reply(reply, group_id=group_id)
                _enqueue_batch(group_key, full_text, _send_group_queued)
            elif vision_data_urls:
                _pending_reply.add(chat_key)
                try:
                    reply = await chat_with_api_vision(full_text, vision_data_urls, chat_id, is_admin=admin)
                    await self._send_reply(reply, group_id=group_id)
                finally:
                    _pending_reply.discard(chat_key)
            else:
                async def _send_group(msg_text: str):
                    _pending_reply.add(chat_key)
                    try:
                        reply = await chat_with_api(msg_text, chat_id, is_admin=admin)
                        await self._send_reply(reply, group_id=group_id)
                    finally:
                        _pending_reply.discard(chat_key)
                _enqueue_batch(group_key, full_text, _send_group)

        except Exception:
            logger.exception("Error handling group message")

    async def _handle_poke(self, user_id: int):
        """Handle a poke/nudge — inject proactive trigger, bypassing time restrictions."""
        import random as _random
        PROACTIVE_PROMPTS = [
            "有人戳了戳你。看看对方是不是想和你聊点什么，自然地回应吧。",
            "被戳了一下！对方可能在等你说话，主动起一个新话题吧。",
            "哎呀被戳了～对方应该是有话想说又不好意思开口，主动打个招呼吧。",
        ]
        prompt = _random.choice(PROACTIVE_PROMPTS)
        chat_id = f"onebot_private_{user_id}"
        reply = await chat_with_api(f"[系统主动对话] {prompt}", chat_id, is_admin=True, user_id="system")
        if reply:
            await self._send_reply(reply, user_id=user_id)
        elif STATUS_NOTIFY:
            await self.send_private_msg(user_id, "[戳...]")

    async def _fetch_quote(self, raw_message) -> str:
        """Extract quoted text from a reply message. Returns empty string if none."""
        quote_text = ""
        if not isinstance(raw_message, list):
            return ""
        for seg in raw_message:
            if isinstance(seg, dict) and seg.get("type") == "reply":
                qid = seg.get("data", {}).get("id", "")
                qtext = seg.get("data", {}).get("text", "")
                if qtext:
                    return qtext
                if qid:
                    # Try to fetch original message via API
                    try:
                        result = await self._send_api("get_msg", {"message_id": int(qid)})
                        if result:
                            raw = result.get("raw_message", "") or result.get("message", "")
                            if isinstance(raw, list):
                                raw = "".join(
                                    s.get("data", {}).get("text", "")
                                    for s in raw if s.get("type") == "text"
                                )
                            if raw:
                                return str(raw)[:200]
                    except Exception:
                        pass
                    return f"[msg_id={qid}]"
        return quote_text

    async def _send_reply(
        self, text: str, user_id: int = None, group_id: int = None
    ):
        """Send reply, splitting long messages and enforcing rate limits."""
        # Check for <photo> tag before cleaning — if present, send a sticker
        has_photo = "<photo>" in text
        sticker = ""
        if has_photo:
            emo_match = re.search(r"<emo>(.*?)</emo>", text)
            emotions = emo_match.group(1).split(",") if emo_match else ["愉悦"]
            logger.info(f"Sticker pick: has_photo={has_photo}, text[:100]={text[:100]}, emo_tag={emo_match.group(1) if emo_match else 'none'}, emotions={emotions}")
            img_path = _pick_sticker(emotions)
            if img_path:
                sticker = f"[CQ:image,file=file://{img_path}] "
            else:
                import random as _random
                faces = _EMOJI_MAP.get(emotions[0].strip(), _EMOJI_MAP["愉悦"])
                sticker = f"[CQ:face,id={_random.choice(faces)}] "

        text = _clean_display_content(text)
        text = re.sub(r'^response[\s:：]*', '', text, flags=re.IGNORECASE)
        parts = _split_long_message(text)

        for i, part in enumerate(parts):
            msg = sticker + part if i == 0 and sticker else part
            if group_id:
                await self.send_group_msg(group_id, msg)
            elif user_id:
                await self.send_private_msg(user_id, msg)
            if len(parts) > 1:
                await asyncio.sleep(0.8)  # small gap between multi-message chunks

    # ---- Event loop ----

    async def _process_event(self, event: dict):
        """Route event to the appropriate handler."""
        post_type = event.get("post_type")
        if post_type != "meta_event":
            logger.info(f"Event: post_type={post_type}, message_type={event.get('message_type')}, "
                        f"notice_type={event.get('notice_type')}, sub_type={event.get('sub_type')}")

        if post_type == "message":
            msg_type = event.get("message_type")
            if msg_type == "private":
                await self._handle_private_message(event)
            elif msg_type == "group":
                await self._handle_group_message(event)

        elif post_type == "meta_event":
            meta_type = event.get("meta_event_type")
            if meta_type == "heartbeat":
                # NapCat sends heartbeats but doesn't expect a response.
                # OneBot v11 spec .handle_heartbeat was removed in later versions.
                pass
            elif meta_type == "lifecycle":
                sub = event.get("sub_type")
                logger.info(f"OneBot lifecycle: {sub}")
                # Update bot_qq if we learn it
                if sub == "connect" and not self.bot_qq:
                    self.bot_qq = str(event.get("self_id", ""))
                    logger.info(f"OneBot: bot_qq auto-detected as {self.bot_qq}")

        elif post_type == "notice":
            notice_type = event.get("notice_type", "")
            if notice_type == "notify" and event.get("sub_type") == "poke":
                user_id = event.get("user_id") or event.get("operator_id")
                target_id = event.get("target_id")
                if user_id and str(target_id) == self.bot_qq:
                    logger.info(f"Poked by {user_id} — triggering proactive chat")
                    await self._handle_poke(user_id)
            else:
                logger.info(f"Notice: {notice_type}")

    async def run(self):
        """Main event loop with reconnection."""
        self._running = True

        while self._running:
            await self._reconnect_loop()
            if not self._conn or not self._running:
                continue

            try:
                async for raw in self._conn:
                    try:
                        event = json.loads(raw)
                        await self._process_event(event)
                    except json.JSONDecodeError:
                        logger.warning(f"Invalid JSON: {raw[:200]}")
                    except Exception:
                        logger.exception("Error processing event")
                # If we get here, connection closed cleanly with no explicit close frame
                logger.info("Connection closed by server (clean). Did NapCat reject the auth?")
            except ConnectionClosed as e:
                logger.warning(f"WebSocket closed: code={getattr(e, 'code', '?')}, {e}")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"WebSocket error: {e}")
            finally:
                if self._conn:
                    try:
                        await self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                # Always wait before reconnecting to prevent tight loops
                await asyncio.sleep(1)

        logger.info("OneBot client stopped")

    async def stop(self):
        """Gracefully stop the client."""
        self._running = False
        if self._conn:
            await self._conn.close()


async def main():
    """Entry point for OneBot bot."""
    if not HAS_WEBSOCKETS:
        logger.error("websockets required. Run: pip install websockets")
        return 1

    logger.info(f"OneBot connecting to {ONEBOT_WS_URL}")
    logger.info(f"Chat API: {CHAT_API_URL}")
    logger.info(f"Group mode: {'@mention only' if ONEBOT_GROUP_ONLY_AT else 'all messages'}")
    logger.info(f"Rate limit: {RATE_LIMIT_INTERVAL}s between replies")

    client = OneBotClient()

    try:
        await client.run()
    except KeyboardInterrupt:
        logger.info("Shutting down...")
    finally:
        await client.stop()


# === In-process mode: run OneBot inside the API server ===

_onebot_client: Optional["OneBotClient"] = None


async def _onebot_status_callback(chat_id: str, text: str):
    """Send status to QQ via OneBot. Registered in global_var."""
    client = _onebot_client
    if not client:
        return
    try:
        if chat_id.startswith("onebot_group_"):
            group_id = int(chat_id.replace("onebot_group_", ""))
            await client.send_group_msg(group_id, text)
        elif chat_id.startswith("onebot_private_"):
            user_id = int(chat_id.replace("onebot_private_", ""))
            await client.send_private_msg(user_id, text)
    except (ValueError, Exception):
        pass


async def start_in_process():
    """Start OneBot client inside the API process event loop."""
    global _onebot_client
    if _onebot_client is not None:
        return
    if not ONEBOT_WS_URL:
        logger.info("OneBot: ONEBOT_WS_URL not set, skipping in-process start")
        return

    if not HAS_WEBSOCKETS:
        logger.warning("OneBot: websockets not installed, skipping")
        return

    _onebot_client = OneBotClient()
    import asyncio as _asyncio
    _asyncio.create_task(_onebot_client.run())

    from global_var import global_var
    global_var.status_callback = _onebot_status_callback

    logger.info("OneBot started in-process (status callback registered)")


async def stop_in_process():
    """Stop the in-process OneBot client."""
    global _onebot_client, chat_session
    if _onebot_client:
        await _onebot_client.stop()
        _onebot_client = None
    if chat_session and not chat_session.closed:
        await chat_session.close()
        chat_session = None


if __name__ == "__main__":
    asyncio.run(main())
