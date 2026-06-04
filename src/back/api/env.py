import os
import logging
from pathlib import Path
from pydantic import BaseModel
from typing import Dict

logger = logging.getLogger("dec")

_ENV_PATH = Path(".env").resolve()
_SECRET_SUFFIXES = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD", "_API_KEY", "_APP_SECRET", "_HOOK", "URI")

class EnvUpdateRequest(BaseModel):
    updates: Dict[str, str]

async def get_env():
    if not _ENV_PATH.exists():
        return {"vars": []}
    content = _ENV_PATH.read_text(encoding="utf-8")
    lines = content.splitlines()
    parsed = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            parsed.append({"key": "", "value": "", "raw": line, "secret": False, "line": i})
            continue
        if "=" not in stripped:
            parsed.append({"key": "", "value": "", "raw": line, "secret": False, "line": i})
            continue
        key, _, val = stripped.partition("=")
        key = key.strip()
        val = val.strip().strip("\"'")
        is_secret = any(key.upper().endswith(s) for s in _SECRET_SUFFIXES)
        display = val
        if is_secret and len(val) > 8:
            display = val[:4] + "*" * (len(val) - 8) + val[-4:]
        elif is_secret and len(val) > 0:
            display = "*" * len(val)
        parsed.append({"key": key, "value": val, "display": display, "raw": line, "secret": is_secret, "line": i})
    return {"vars": parsed}


async def update_env(request: EnvUpdateRequest):
    if not _ENV_PATH.exists():
        return {"error": ".env not found"}
    content = _ENV_PATH.read_text(encoding="utf-8")
    lines = content.splitlines()
    updated_keys = set(request.updates.keys())

    new_lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            new_lines.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in request.updates:
            new_lines.append(f"{key}={request.updates[key]}")
            updated_keys.discard(key)
        else:
            new_lines.append(line)

    for key in updated_keys:
        new_lines.append(f"{key}={request.updates[key]}")

    _ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    # Reload .env for the running process
    from dotenv import load_dotenv
    load_dotenv(_ENV_PATH, override=True)

    logger.info(f".env updated: {list(request.updates.keys())}")
    return {"status": "ok", "updated": list(request.updates.keys())}


async def get_neo4j_url():
    uri = os.getenv("NEO4J_URI", "neo4j://localhost:7687")
    browser_url = uri.replace("neo4j://", "http://").replace("neo4j+s://", "https://")
    if ":7687" in browser_url:
        browser_url = browser_url.replace(":7687", ":7474")
    elif ":7688" in browser_url:
        browser_url = browser_url.replace(":7688", ":7474")
    return {"url": browser_url, "raw_uri": uri}


async def get_memory_files():
    import sys
    base = Path("memory") / sys.argv[1] / "memory_plus"
    if not base.exists():
        return {"files": []}
    files = sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    result = []
    for f in files:
        if f.suffix in (".txt", ".json"):
            result.append(str(f.resolve()))
    return {"files": result[:20]}
