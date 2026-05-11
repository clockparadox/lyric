import asyncio
import logging
from global_var import global_var
import aiofiles
from searchmem import Searchmem
from mcp_client.client import MCPClientAPI, init_mcp_client
from sl import load_short_time_mem
from memorize import Memorize
from datetime import datetime, timedelta, timezone
import sys, os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger("dec")

_persistence_task: asyncio.Task | None = None
_last_persist_date: str = ""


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
    """Try to persist (vectorize) recent conversation memory into Neo4j.

    Returns True if persistence ran, False otherwise.
    """
    global _last_persist_date

    retention = int(os.getenv("MEM_RETENTION_TIME", 3))
    today = _get_today_str()
    lastupdate = await _read_lastupdate()

    if len(global_var.recent_conver) < retention:
        return False

    if today in global_var.recent_conver[0]:
        return False

    if lastupdate:
        if lastupdate == today:
            return False
        if lastupdate in global_var.recent_conver[:retention - 1]:
            return False
        if not (lastupdate < global_var.recent_conver[0]):
            return False

    data = ""
    if lastupdate:
        window_size = min(retention, len(global_var.recent_conver))
    else:
        window_size = len(global_var.recent_conver)

    for i in range(window_size):
        file_path = _get_memory_plus_dir() / (global_var.recent_conver[i] + ".json")
        if file_path.exists():
            with open(file_path, 'r', encoding='utf-8') as f:
                data += f.read()

    if not data.strip():
        return False

    data = data.replace("user", os.getenv("USERNAME", "user"))
    data = data.replace("assistant", os.getenv("ASSISTANT_NAME", "lyric"))

    mem = Memorize()
    try:
        response = await mem.create_from_str(data)
        if response.get("status") == "success":
            await _write_lastupdate()
            _last_persist_date = today
            logger.info(f"Memory persistence completed for {today} (processed {window_size} days)")
        else:
            logger.warning(f"Memory persistence returned non-success: {response}")
        return True
    except Exception as e:
        logger.exception(f"Memory persistence failed: {e}")
        return False


async def memory_persistence_loop():
    """Background loop that periodically checks whether memory persistence is needed.

    Checks every 30 minutes. When current hour is >= 5 (in the configured timezone),
    attempts to persist. Uses _last_persist_date to avoid running multiple times per day.

    This ensures 24/7 server deployments don't need restarts to trigger memory persistence.
    """
    global _last_persist_date

    logger.info("Memory persistence background loop started")
    while True:
        try:
            await asyncio.sleep(1800)  # Check every 30 minutes
            now = datetime.now(_get_tz())
            today = str(now.date())

            # Only attempt at/after 5 AM, and only once per day
            if now.hour >= 5 and _last_persist_date != today:
                logger.info("Scheduled memory persistence check triggered")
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

    global_var.conver_history_plus = await load_short_time_mem()

    # Run persistence check at startup (handles daily-restart users)
    await try_persist_memory()

    # Start background loop (handles 24/7 server users)
    start_memory_persistence_loop()


async def close():
    await stop_memory_persistence_loop()
    global_var.searchmem.close()
    if global_var.mcp_client:
        await global_var.mcp_client.cleanup()
