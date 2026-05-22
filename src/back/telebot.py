import os
import json
import logging
import time
import ssl
import random
import re
import base64
from datetime import datetime
from typing import Optional

import requests
import mistune
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from markitdown import MarkItDown

load_dotenv()

logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_BASE_URL = os.getenv("TELEGRAM_BASE_URL", "https://api.telegram.org")
TELEGRAM_SSL_VERIFY = os.getenv("TELEGRAM_SSL_VERIFY", "true").lower() != "false"
VOICE = os.getenv("VOICE", "0")
# Long-polling timeout in seconds; shorter values reduce GFW detection window
POLLING_TIMEOUT = int(os.getenv("POLLING_TIMEOUT", "30"))

TELEGRAM_API_URL = f"{TELEGRAM_BASE_URL}/bot{TELEGRAM_TOKEN}"
TELEGRAM_FILE_URL = f"{TELEGRAM_BASE_URL}/file/bot{TELEGRAM_TOKEN}"

CHAT_API_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")
CHAT_API_TIMEOUT = int(os.getenv("CHAT_API_TIMEOUT", "180"))

TEMP_DIR = os.getenv("TEMP_DIR", "./temp_files")
os.makedirs(TEMP_DIR, exist_ok=True)

md = MarkItDown()
model = None
offset: Optional[int] = None


def _create_telegram_session() -> requests.Session:
    session = requests.Session()
    retry_strategy = Retry(
        total=3,
        backoff_factor=0.5,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
    )
    adapter = HTTPAdapter(
        max_retries=retry_strategy,
        pool_connections=2,
        pool_maxsize=2,
        pool_block=True,
    )
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


telegram_session: requests.Session = _create_telegram_session()
chat_session = requests.Session()

chat_adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1)
chat_session.mount("http://", chat_adapter)


def md_to_plain_via_html(md_text: str) -> str:
    html = mistune.html(md_text)
    from html.parser import HTMLParser

    class MLStripper(HTMLParser):
        def __init__(self):
            super().__init__()
            self.reset()
            self.strict = False
            self.convert_charrefs = True
            self.text = []

        def handle_data(self, d):
            self.text.append(d)

        def get_data(self):
            return "".join(self.text)

    stripper = MLStripper()
    stripper.feed(html)
    return stripper.get_data()


def encode_local_image(image_path):
    with open(image_path, "rb") as img_file:
        base64_string = base64.b64encode(img_file.read()).decode("utf-8")
    ext = image_path.split(".")[-1].lower()
    mime_type = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
    }.get(ext, "image/jpeg")
    return f"data:{mime_type};base64,{base64_string}"


def get_updates() -> dict:
    global offset, telegram_session
    params = {"timeout": POLLING_TIMEOUT}
    if offset is not None:
        params["offset"] = offset

    max_retries = 3
    for attempt in range(max_retries):
        try:
            response = telegram_session.get(
                f"{TELEGRAM_API_URL}/getUpdates",
                params=params,
                timeout=(10, POLLING_TIMEOUT + 30),
                verify=TELEGRAM_SSL_VERIFY,
            )
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.SSLError, ssl.SSLError) as e:
            logger.warning(
                f"SSL error on attempt {attempt + 1}/{max_retries}: {e}"
            )
            telegram_session.close()
            telegram_session = _create_telegram_session()
            if attempt < max_retries - 1:
                delay = random.uniform(2, 5) * (attempt + 1)
                logger.info(f"Reconnecting in {delay:.1f}s...")
                time.sleep(delay)
        except requests.exceptions.ConnectionError as e:
            logger.warning(
                f"Connection error on attempt {attempt + 1}/{max_retries}: {e}"
            )
            if attempt < max_retries - 1:
                delay = random.uniform(1, 3) * (attempt + 1)
                time.sleep(delay)
        except requests.RequestException as e:
            logger.error(f"Failed to get updates: {e}")
            return {"ok": False, "result": []}

    logger.error(f"get_updates failed after {max_retries} attempts")
    return {"ok": False, "result": []}


def send_message(chat_id: int, text: str) -> bool:
    if not TELEGRAM_TOKEN:
        return False
    try:
        response = telegram_session.post(
            f"{TELEGRAM_API_URL}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10,
            verify=TELEGRAM_SSL_VERIFY,
        )
        response.raise_for_status()
        return True
    except requests.RequestException as e:
        logger.error(f"Failed to send message: {e}")
        return False


async def _telegram_status_callback(chat_id: str, text: str):
    """Bridge status messages to Telegram. Called by MCP client during tool execution."""
    try:
        send_message(int(chat_id), text)
    except (ValueError, TypeError):
        pass  # chat_id not a Telegram integer, skip


def register_status_callback():
    """Register Telegram's send_message as the global status callback."""
    from global_var import global_var
    global_var.status_callback = _telegram_status_callback


def download_file(file_id: str, file_name: str) -> Optional[str]:
    try:
        response = telegram_session.get(
            f"{TELEGRAM_API_URL}/getFile",
            params={"file_id": file_id},
            timeout=10,
            verify=TELEGRAM_SSL_VERIFY,
        )
        response.raise_for_status()
        file_data = response.json()

        if not file_data.get("ok"):
            logger.error(f"Failed to get file info: {file_data}")
            return None

        file_path = file_data["result"]["file_path"]
        download_url = f"{TELEGRAM_FILE_URL}/{file_path}"

        timestamp = int(time.time())
        safe_name = f"{timestamp}_{file_name.replace('/', '_')}"
        local_path = os.path.join(TEMP_DIR, safe_name)

        response = telegram_session.get(
            download_url, timeout=60, verify=TELEGRAM_SSL_VERIFY
        )
        response.raise_for_status()

        with open(local_path, "wb") as f:
            f.write(response.content)

        logger.info(f"File downloaded: {local_path}")
        return local_path

    except requests.RequestException as e:
        logger.error(f"Failed to download file: {e}")
        return None


def execute(file_info: dict, chat_id: str) -> str:
    if file_info.get("file_type") == "document":
        file_name = file_info.get("file_name", "")
        if file_name.endswith((".pdf", ".docx", ".doc", ".xlsx", ".xls")):
            execute_result = md.convert(file_info.get("local_path"))
            reply = chat_with_api("文档解析结果：" + execute_result, chat_id)

    elif file_info.get("file_type") == "voice":
        if model is None:
            reply = "[语音识别未启用]"
        else:
            tts_result = model.generate(
                input=file_info.get("local_path"),
                batch_size_s=300,
            )
            reply = chat_with_api(tts_result[0]["text"], chat_id)

    elif file_info.get("file_type") == "photo":
        image_uri = encode_local_image(file_info.get("local_path"))
        reply = vision_with_api(
            [
                {"type": "image_url", "image_url": {"url": image_uri}},
                {"type": "text", "text": file_info.get("caption", "")},
            ],
            chat_id,
        )

    return reply


def extract_file_info(message: dict) -> Optional[dict]:
    if "photo" in message:
        photo = None
        for i in range(len(message["photo"]) - 1, -1, -1):
            photo = message["photo"][i]
            if photo.get("width") <= 512 and photo.get("height") <= 512:
                break
        file_id = photo["file_id"]
        file_unique_id = photo.get("file_unique_id", "")
        file_size = photo.get("file_size", 0)

        try:
            response = telegram_session.get(
                f"{TELEGRAM_API_URL}/getFile",
                params={"file_id": file_id},
                timeout=10,
                verify=TELEGRAM_SSL_VERIFY,
            )
            response.raise_for_status()
            file_data = response.json()
            file_path = (
                file_data["result"]["file_path"] if file_data.get("ok") else None
            )
            file_name = (
                os.path.basename(file_path)
                if file_path
                else f"photo_{file_unique_id}.jpg"
            )
        except Exception:
            file_name = f"photo_{file_unique_id}.jpg"

        return {
            "file_type": "photo",
            "file_id": file_id,
            "file_name": file_name,
            "file_size": file_size,
            "caption": message.get("caption", ""),
        }

    elif "document" in message:
        doc = message["document"]
        return {
            "file_type": "document",
            "file_id": doc["file_id"],
            "file_name": doc.get("file_name", "unknown"),
            "file_size": doc.get("file_size", 0),
            "mime_type": doc.get("mime_type", ""),
            "caption": message.get("caption", ""),
        }

    elif "audio" in message:
        audio = message["audio"]
        file_name = audio.get(
            "file_name",
            f"{audio.get('title', 'audio')}.{audio.get('performer', 'mp3')}",
        )
        return {
            "file_type": "audio",
            "file_id": audio["file_id"],
            "file_name": file_name,
            "file_size": audio.get("file_size", 0),
            "duration": audio.get("duration", 0),
            "performer": audio.get("performer", ""),
            "title": audio.get("title", ""),
            "caption": message.get("caption", ""),
        }

    elif "voice" in message:
        voice = message["voice"]
        return {
            "file_type": "voice",
            "file_id": voice["file_id"],
            "file_name": f"voice_{int(time.time())}.ogg",
            "file_size": voice.get("file_size", 0),
            "duration": voice.get("duration", 0),
            "caption": message.get("caption", ""),
        }

    return None


def process_updates(updates: list) -> Optional[int]:
    global offset
    max_update_id = None

    for update in updates:
        offset = update["update_id"] + 1
        max_update_id = update["update_id"]

        if "message" not in update:
            continue

        message = update["message"]
        if message.get("chat", {}).get("type") != "private":
            continue

        chat_id = message["chat"]["id"]
        text = message.get("text", "")

        file_info = extract_file_info(message)

        if file_info:
            logger.info(
                f"Received file from {chat_id}: {file_info['file_type']} - {file_info['file_name']}"
            )

            local_path = download_file(file_info["file_id"], file_info["file_name"])

            if local_path:
                file_info["local_path"] = local_path
                file_info["chat_id"] = chat_id
                file_info["user_id"] = message.get("from", {}).get("id")

                try:
                    result_message = execute(file_info, chat_id)
                    send_message(chat_id, result_message)
                except Exception as e:
                    logger.error(f"Error in execute function: {e}")
                    send_message(chat_id, f"处理文件时出错: {str(e)}")
            else:
                send_message(chat_id, "下载文件失败，请稍后重试")

        elif text:
            if text == "/start":
                continue

            logger.info(f"Received from {chat_id}: {text}")

            reply = chat_with_api(text, chat_id)

            if reply is None:
                send_message(chat_id, "请求超时，请稍后重试")
            else:
                send_message(chat_id, reply)

    return max_update_id


def chat_with_api(user_message: str, chat_id: str) -> Optional[str]:
    # Security: sanitize prompt injection before forwarding
    from security import sanitize_message
    user_message, threats = sanitize_message(user_message)

    payload = {
        "messages": [{"role": "user", "content": f"[{time.asctime()}] {user_message}"}],
        "chat_id": chat_id,
        "is_admin": True,  # Telegram bot owner is always admin
        "user_id": str(chat_id),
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
                    result.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
                )
                result = md_to_plain_via_html(result)
        return result
    except requests.Timeout:
        logger.error("Chat API timeout")
        return None
    except requests.RequestException as e:
        logger.error(f"Chat API error: {e}")
        return None


def vision_with_api(user_message: list, chat_id: str) -> Optional[str]:
    payload = {
        "messages": [{"role": "user", "content": user_message}],
        "chat_id": chat_id,
        "is_admin": True,
        "user_id": str(chat_id),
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
                    result.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
                )
        return result
    except requests.Timeout:
        logger.error("Chat API timeout")
        return None
    except requests.RequestException as e:
        logger.error(f"Chat API error: {e}")
        return None


def main():
    global model
    logger.info("Telegram bot started")
    logger.info(f"Chat API: {CHAT_API_URL}")
    logger.info(f"Temp directory: {TEMP_DIR}")
    logger.info(
        f"Telegram API: {TELEGRAM_BASE_URL} (SSL verify: {TELEGRAM_SSL_VERIFY})"
    )

    try:
        from funasr import AutoModel
        model = AutoModel(
            model="paraformer-zh",
            vad_model="fsmn-vad",
            punc_model="ct-punc",
            device="cuda",
            disable_update=True,
        )
    except Exception as e:
        logger.warning(f"FunASR not available (voice disabled): {e}")
        model = None

    consecutive_failures = 0
    while True:
        try:
            updates_data = get_updates()

            if updates_data.get("ok"):
                consecutive_failures = 0
                updates = updates_data.get("result", [])
                if updates:
                    process_updates(updates)
                time.sleep(0.1)
            else:
                consecutive_failures += 1
                backoff = min(2 ** consecutive_failures, 60)
                logger.warning(
                    f"Polling failed, backing off {backoff}s "
                    f"(failure #{consecutive_failures})"
                )
                time.sleep(backoff)

        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            time.sleep(5)


if __name__ == "__main__":
    try:
        main()
    finally:
        telegram_session.close()
        chat_session.close()
