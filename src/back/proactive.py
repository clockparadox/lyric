"""
Proactive chat module — bot initiates conversation after idle periods.

Uses a special tagged user message to trigger the AI:
  [系统主动对话] 你注意到用户已经有一段时间没有说话了...

The system prompt tells the AI to treat this as a bot-initiated cue,
not a real user message.
"""

import os
import asyncio
import random
import logging
import time
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

TZ = timezone(timedelta(hours=float(os.getenv("PROACTIVE_TZ", "8"))))

PROACTIVE_ENABLE = os.getenv("PROACTIVE_ENABLE", "").lower() == "true"
PROACTIVE_START = int(os.getenv("PROACTIVE_START", "10"))
PROACTIVE_END = int(os.getenv("PROACTIVE_END", "22"))
PROACTIVE_MIN = int(os.getenv("PROACTIVE_MIN_INTERVAL", "3600"))   # seconds
PROACTIVE_MAX = int(os.getenv("PROACTIVE_MAX_INTERVAL", "14400"))  # seconds
CHAT_API_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")

PROACTIVE_TAG = "[系统主动对话]"
PROACTIVE_PROMPTS = [
    "你注意到用户已经有一段时间没有说话了。看看窗外、聊聊最近的事、或者分享一个有趣的想法，自然地开启对话。",
    "你感觉房间里有点安静。想一想刚才聊过的话题，或者问问用户最近心情怎么样，像朋友一样关切地发起对话。",
    "你突然想到一件有意思的事想和用户分享。可以是今天看到的有趣的内容，或者是最近发生的开心事，自然地发起对话。",
    "你有点想用户了。以轻松自然的方式打个招呼，可以问问今天过得怎么样，或者分享一点自己的小感想。",
]

_task: asyncio.Task | None = None
_last_active: float = 0.0


def touch():
    """Record user activity — resets the idle timer."""
    global _last_active
    _last_active = asyncio.get_event_loop().time()


def _in_active_hours() -> bool:
    """Check if current time is within the configured active window."""
    now = datetime.now(TZ)
    return PROACTIVE_START <= now.hour < PROACTIVE_END


def _random_interval() -> float:
    """Return a random interval between min and max in seconds."""
    return random.uniform(PROACTIVE_MIN, PROACTIVE_MAX)


async def _send_proactive():
    """Inject a proactive trigger message into the chat API."""
    if not _in_active_hours():
        return

    prompt = random.choice(PROACTIVE_PROMPTS)
    content = f"[{time.asctime()}] {PROACTIVE_TAG} {prompt}"

    # Pick the primary chat to send to
    from global_var import global_var
    import aiohttp

    # Find the most recent private chat or use a default
    chat_id = "default"
    if global_var.today_conver_history_plus:
        # Prefer private chats over group chats
        private_chats = [k for k in global_var.today_conver_history_plus if "private" in k]
        chats = private_chats or list(global_var.today_conver_history_plus.keys())
        chat_id = chats[0]

    payload = {
        "messages": [{"role": "user", "content": content}],
        "chat_id": chat_id,
        "is_admin": True,
        "user_id": "system",
    }

    try:
        timeout = aiohttp.ClientTimeout(total=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(CHAT_API_URL, json=payload) as resp:
                if resp.status == 200:
                    result = await resp.text()
                    logger.info(f"Proactive triggered → chat_id={chat_id}, response={result[:100]}")
                    # Send response back to user via OneBot callback
                    from global_var import global_var
                    if global_var.status_callback:
                        # Unwrap JSON quotes
                        if result and len(result) >= 2 and result[0] == '"' and result[-1] == '"':
                            result = result[1:-1]
                            result = result.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
                        # Parse chat_id to extract user_id
                        if chat_id.startswith("onebot_private_"):
                            # Clean XML tags and splits for display
                            import re as _re
                            cleaned = _re.sub(r'<emo>[\s\S]*?</emo>', '', result)
                            cleaned = _re.sub(r'<inf>[\s\S]*?</inf>', '', cleaned)
                            cleaned = _re.sub(r'<photo>', '', cleaned)
                            # Handle [split] by sending first part only
                            parts = cleaned.split('[split]')
                            for part in parts:
                                part = part.strip()
                                if part:
                                    await global_var.status_callback(chat_id, part)
                                    import asyncio as _asyncio
                                    await _asyncio.sleep(0.5)
                else:
                    logger.warning(f"Proactive API returned {resp.status}")
    except Exception as e:
        logger.warning(f"Proactive API call failed: {e}")


async def _loop():
    """Background loop: wait random interval, then trigger proactive chat."""
    logger.info(f"Proactive chat enabled ({PROACTIVE_START}:00-{PROACTIVE_END}:00, "
                f"interval {PROACTIVE_MIN//60}-{PROACTIVE_MAX//3600}h)")
    touch()  # Initialize last active time

    while True:
        try:
            wait = _random_interval()
            await asyncio.sleep(wait)

            if not _in_active_hours():
                continue

            idle = asyncio.get_event_loop().time() - _last_active
            if idle < wait * 0.5:  # User was active recently, skip
                continue

            await _send_proactive()
            touch()  # Reset after proactive message

        except asyncio.CancelledError:
            break
        except Exception:
            logger.exception("Proactive loop error")
            await asyncio.sleep(60)


async def start():
    """Start the proactive chat background loop."""
    global _task
    if not PROACTIVE_ENABLE:
        logger.info("Proactive chat disabled (PROACTIVE_ENABLE not set)")
        return
    if _task is not None:
        return
    _task = asyncio.create_task(_loop())


async def stop():
    """Stop the proactive chat background loop."""
    global _task
    if _task:
        _task.cancel()
        _task = None
