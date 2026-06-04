import logging
from pathlib import Path
from classes import MemRequest, ChatCompletionRequest
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
import os
from global_var import global_var
from api.root import root_imp
from api.get_servers import get_servers_imp
from api.createmem import mem_imp
from api.tool import get_tools_imp
from api.chat import chat_completions_imp
from api.env import get_env, update_env, get_neo4j_url, get_memory_files, EnvUpdateRequest
from dotenv import load_dotenv
from init import init, close

# ---------- 新增：配置日志 ----------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("dec")
# ------------------------------------

load_dotenv(".env")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 新增：记录启动初始化
    logger.info("App starting, calling init()...")
    try:
        await init()
        logger.info("init() completed successfully")
    except Exception as e:
        logger.exception("Error during init(): %s", e)
        raise
    yield
    # 新增：记录关闭清理
    logger.info("App shutting down, calling close()...")
    try:
        await close()
        logger.info("close() completed successfully")
    except Exception as e:
        logger.exception("Error during close(): %s", e)
        raise


app = FastAPI(title="dec", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    # 新增：日志 + 异常处理
    logger.info("GET / requested")
    try:
        result = await root_imp()
        return result
    except Exception as e:
        logger.exception("Error in root endpoint: %s", e)
        return JSONResponse(status_code=500, content={"error": "internal server error"})


@app.get("/v1/servers")
async def get_servers():
    logger.info("GET /v1/servers requested")
    try:
        result = await get_servers_imp(global_var.mcp_client)
        return result
    except Exception as e:
        logger.exception("Error in get_servers endpoint: %s", e)
        return JSONResponse(status_code=500, content={"error": "internal server error"})


@app.post("/createmem")
async def mem(request: MemRequest):
    logger.info("POST /createmem requested with data: %s", request.dict() if hasattr(request, "dict") else request)
    try:
        result = await mem_imp(request)
        return result
    except Exception as e:
        logger.exception("Error in mem endpoint: %s", e)
        return JSONResponse(status_code=500, content={"error": "internal server error"})


@app.get("/v1/tools")
async def get_tools():
    logger.info("GET /v1/tools requested")
    try:
        result = await get_tools_imp()
        return result
    except Exception as e:
        logger.exception("Error in get_tools endpoint: %s", e)
        return JSONResponse(status_code=500, content={"error": "internal server error"})


@app.post("/chat")
async def chat_completions(request: ChatCompletionRequest):
    logger.info("POST /chat requested with data: %s", request.dict() if hasattr(request, "dict") else request)
    try:
        result = await chat_completions_imp(request)
        return result
    except Exception as e:
        logger.exception("Error in chat_completions endpoint: %s", e)
        return JSONResponse(status_code=500, content={"error": "internal server error"})


@app.get("/doc")
async def help():
    logger.info("GET /doc requested")
    return {"help": "lyric"}


# === Dashboard API ===
@app.get("/api/env")
async def api_get_env():
    logger.info("GET /api/env")
    try:
        return await get_env()
    except Exception as e:
        logger.exception("Error in /api/env: %s", e)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.put("/api/env")
async def api_update_env(request: EnvUpdateRequest):
    logger.info("PUT /api/env with %d updates", len(request.updates))
    try:
        return await update_env(request)
    except Exception as e:
        logger.exception("Error updating .env: %s", e)
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/neo4j-url")
async def api_neo4j_url():
    try:
        return await get_neo4j_url()
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/env/memory-files")
async def api_memory_files():
    try:
        return await get_memory_files()
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/username")
async def api_username():
    return {"username": os.getenv("USERNAME", "user")}


_STATIC_DIR = str(Path(__file__).parent / "static")
app.mount("/dashboard", StaticFiles(directory=_STATIC_DIR, html=True), name="dashboard")


if __name__ == "__main__":
    logger.info("Starting uvicorn server on 0.0.0.0:%s", os.getenv("MAIN_PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("MAIN_PORT", "8000")))