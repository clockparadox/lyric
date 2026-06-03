import asyncio
import json
import logging
from global_var import global_var
import aiofiles
from searchmem import Searchmem
from mcp_client.client import MCPClientAPI, init_mcp_client
from sl import load_short_time_mem
from memorize import Memorize
from datetime import datetime, timedelta, timezone
import sys, os, re
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger("dec")

_persistence_task: asyncio.Task | None = None


def _get_tz():
    return timezone(timedelta(hours=3))


def _get_today_str() -> str:
    return str(datetime.now(_get_tz()).date())


def _get_lastupdate_path() -> Path:
    return Path("memory/" + sys.argv[1] + "/.lastupdate").resolve()


def _get_memory_plus_dir() -> Path:
    return Path("memory/" + sys.argv[1] + "/memory_plus").resolve()


async def _read_lastupdate() -> str:
    path = _get_lastupdate_path()
    if path.exists():
        async with aiofiles.open(path, 'r') as f:
            return (await f.read()).strip()
    return ""


async def _write_lastupdate() -> None:
    path = _get_lastupdate_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiofiles.open(path, 'w') as f:
        await f.write(_get_today_str())


async def try_persist_memory() -> bool:
    """Persist conversation memory into Neo4j if enough days have accumulated.

    Returns True if persistence ran, False otherwise.
    """
    retention = int(os.getenv("MEM_RETENTION_TIME", 3))
    today = _get_today_str()
    lastupdate = await _read_lastupdate()

    if len(global_var.recent_conver) < retention:
        return False

    if today in global_var.recent_conver[0]:
        return False

    if lastupdate:
        if lastupdate in global_var.recent_conver[:retention - 1]:
            return False
        if not (lastupdate < global_var.recent_conver[0]):
            return False

    USERNAME = os.getenv("USERNAME", "user")
    ASSISTANT_NAME = os.getenv("ASSISTANT_NAME", "lyric")

    data = ""
    if lastupdate:
        window_size = min(retention, len(global_var.recent_conver))
    else:
        window_size = len(global_var.recent_conver)

    for i in range(window_size):
        file_path = _get_memory_plus_dir() / (global_var.recent_conver[i] + ".json")
        if file_path.exists():
            async with aiofiles.open(file_path, 'r', encoding='utf-8') as f:
                raw = await f.read()
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                data += raw
                continue
            if isinstance(parsed, list):
                data += raw
            elif isinstance(parsed, dict):
                for chat_id, msgs in parsed.items():
                    if not isinstance(msgs, list):
                        data += raw
                        break
                    is_group = chat_id.startswith("onebot_group_")
                    for msg in msgs:
                        if not isinstance(msg, dict):
                            continue
                        role = msg.get("role", "")
                        if role == "user" and not is_group:
                            msg["role"] = USERNAME
                        elif role == "assistant":
                            msg["role"] = ASSISTANT_NAME
                    data += json.dumps({chat_id: msgs}, ensure_ascii=False) + "\n"

    if not data.strip():
        return False

    mem = Memorize()
    try:
        response = await mem.create_from_str(data)
        if response.get("status") == "success":
            await _write_lastupdate()
            logger.info(f"Memory persistence completed for {today} (processed {window_size} days)")
        else:
            logger.warning(f"Memory persistence returned non-success: {response}")
        return True
    except Exception as e:
        logger.exception(f"Memory persistence failed: {e}")
        return False


def _count_accumulated_days(lastupdate: str) -> int:
    """Count how many distinct conversation days have accumulated since lastupdate."""
    if not lastupdate:
        return len(global_var.recent_conver)
    return sum(1 for d in global_var.recent_conver if d >= lastupdate)


async def memory_persistence_loop():
    """Background loop for 24/7 server deployments.

    Checks every 30 minutes. At or after 5 AM, counts how many distinct
    conversation days have accumulated since the last persistence.
    Only calls try_persist_memory() when the count reaches MEM_RETENTION_TIME.
    """
    logger.info("Memory persistence background loop started")
    while True:
        try:
            await asyncio.sleep(1800)
            now = datetime.now(_get_tz())
            if now.hour < 5:
                continue

            retention = int(os.getenv("MEM_RETENTION_TIME", 3))
            lastupdate = await _read_lastupdate()
            accumulated = _count_accumulated_days(lastupdate)

            if accumulated >= retention:
                logger.info(f"Accumulated {accumulated} conversation days since {lastupdate}, triggering persistence check")
                await try_persist_memory()
        except asyncio.CancelledError:
            logger.info("Memory persistence loop cancelled")
            raise
        except Exception:
            logger.exception("Error in memory persistence loop")


def start_memory_persistence_loop() -> asyncio.Task:
    """Start the background memory persistence loop. Safe to call multiple times."""
    global _persistence_task
    if _persistence_task is not None and not _persistence_task.done():
        return _persistence_task
    _persistence_task = asyncio.create_task(memory_persistence_loop())
    return _persistence_task


async def stop_memory_persistence_loop():
    """Cancel the background memory persistence loop."""
    global _persistence_task
    if _persistence_task is not None and not _persistence_task.done():
        _persistence_task.cancel()
        try:
            await _persistence_task
        except asyncio.CancelledError:
            pass
        _persistence_task = None


async def init():
    global_var.searchmem = Searchmem()
    global_var.mcp_client = MCPClientAPI()
    await init_mcp_client()

    # Register Telegram status callback (no-op if Telegram not configured)
    from telebot import register_status_callback
    register_status_callback()

    # Start OneBot in-process if configured (enables status callbacks)
    from onebot import start_in_process
    await start_in_process()

    # Start proactive chat loop if enabled
    from proactive import start as start_proactive
    await start_proactive()

    global_var.conver_history_plus = await load_short_time_mem()

    asyncio.create_task(try_persist_memory())
    start_memory_persistence_loop()


async def close():
    from onebot import stop_in_process
    await stop_in_process()
    from proactive import stop as stop_proactive
    await stop_proactive()
    await stop_memory_persistence_loop()
    global_var.searchmem.close()
    if global_var.mcp_client:
        await global_var.mcp_client.cleanup()
