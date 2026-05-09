import os
import json
import logging
import time
from datetime import datetime
from typing import Optional, Tuple

import requests
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from markitdown import MarkItDown
from funasr import AutoModel
from tts import tts_and_convert_to_ogg
from flask import Flask, request, jsonify
import ssl
import re
import base64
import mistune
from html.parser import HTMLParser

load_dotenv()

# ================== 配置 ==================
VOICE = os.getenv("VOICE", "0")               # 0:仅文本, 1:文本+语音, 其他:仅语音
PROXY_URL = os.getenv("TELEGRAM_PROXY_URL", "http://127.0.0.1:8080")  # Nginx 代理地址
CHAT_API_URL = os.getenv("CHAT_API_URL", "http://127.0.0.1:8000/chat")
CHAT_API_TIMEOUT = int(os.getenv("CHAT_API_TIMEOUT", "180"))
TEMP_DIR = os.getenv("TEMP_DIR", "./temp_files")
SEND_DIR = os.getenv("SEND_DIR", "./send_files")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")        # 本服务的公网地址
SECRET_TOKEN = os.getenv("WEBHOOK_SECRET_TOKEN", None)

# 目录初始化
os.makedirs(TEMP_DIR, exist_ok=True)
os.makedirs(SEND_DIR, exist_ok=True)

# ================== 初始化组件 ==================
md = MarkItDown()
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# 创建会话（移除所有 verify=False，使用系统证书验证）
telegram_session = requests.Session()
chat_session = requests.Session()
chat_adapter = HTTPAdapter(pool_connections=1, pool_maxsize=1)
chat_session.mount('http://', chat_adapter)

app = Flask(__name__)

# FunASR 模型全局变量（延迟初始化）
model = None

# ================== 工具函数 ==================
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
        return ''.join(self.text)

def md_to_plain_via_html(md_text: str) -> str:
    """将 Markdown 转为纯文本"""
    html = mistune.html(md_text)
    stripper = MLStripper()
    stripper.feed(html)
    return stripper.get_data()

def encode_local_image(image_path: str) -> str:
    """将本地图片转为 Base64 Data URI"""
    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    ext = image_path.rsplit('.', 1)[-1].lower()
    mime = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
            'webp': 'image/webp'}.get(ext, 'image/jpeg')
    return f"data:{mime};base64,{b64}"

# ================== Telegram 通信函数（全部通过 Nginx 代理） ==================
def send_voice(chat_id: int, voice_file_path: str) -> bool:
    try:
        with open(voice_file_path, 'rb') as f:
            files = {'voice': f}
            data = {'chat_id': chat_id}
            resp = telegram_session.post(
                f"{PROXY_URL}/sendVoice",
                files=files,
                data=data,
                timeout=10
            )
        resp.raise_for_status()
        return True
    except Exception as e:
        logger.error(f"Failed to send voice: {e}")
        return False

def send_photo(chat_id: int, photo_file_path: str) -> bool:
    try:
        with open(photo_file_path, 'rb') as f:
            files = {'photo': f}
            data = {'chat_id': chat_id}
            resp = telegram_session.post(
                f"{PROXY_URL}/sendPhoto",
                files=files,
                data=data,
                timeout=10
            )
        resp.raise_for_status()
        return True
    except Exception as e:
        logger.error(f"Failed to send photo: {e}")
        return False

def send_message(chat_id: int, text: str) -> bool:
    try:
        resp = telegram_session.post(
            f"{PROXY_URL}/sendMessage",
            json={"chat_id": chat_id, "text": text},
            timeout=10
        )
        resp.raise_for_status()
        return True
    except Exception as e:
        logger.error(f"Failed to send message: {e}")
        return False

def download_file(file_id: str, file_name: str) -> Optional[str]:
    """通过代理下载 Telegram 文件，返回本地路径"""
    try:
        # 1. 获取文件信息（路径）
        resp = telegram_session.get(
            f"{PROXY_URL}/getFile",
            params={"file_id": file_id},
            timeout=10
        )
        resp.raise_for_status()
        file_data = resp.json()
        if not file_data.get("ok"):
            logger.error(f"getFile error: {file_data}")
            return None
        file_path = file_data["result"]["file_path"]   # 如 "voice/file_0.ogg"

        # 2. 通过代理下载文件实体
        download_resp = telegram_session.get(
            f"{PROXY_URL}/file/{file_path}",
            timeout=60
        )
        download_resp.raise_for_status()

        # 3. 保存本地
        timestamp = int(time.time())
        safe_name = f"{timestamp}_{file_name.replace('/', '_')}"
        local_path = os.path.join(TEMP_DIR, safe_name)
        with open(local_path, 'wb') as f:
            f.write(download_resp.content)

        logger.info(f"File downloaded: {local_path}")
        return local_path

    except Exception as e:
        logger.error(f"Download failed: {e}")
        return None

# ================== 消息处理 ==================
def execute(file_info: dict, chat_id: str) -> Optional[str]:
    """根据文件类型处理并返回文字结果"""
    local_path = file_info.get('local_path')
    file_type = file_info.get('file_type')
    reply = ""

    if file_type == 'document':
        name = file_info.get('file_name', '')
        if any(name.lower().endswith(ext) for ext in ('.pdf', '.docx', '.doc', '.xlsx', '.xls')):
            try:
                text = md.convert(local_path)
                reply = chat_with_api("文档解析结果：" + text, chat_id)
            except Exception as e:
                logger.error(f"Document conversion error: {e}")
                reply = "文档解析失败，请检查文件格式。"

    elif file_type == 'voice':
        # 注意变量名不要与导入的 tts 函数冲突
        result = model.generate(input=local_path, batch_size_s=300)
        transcript = result[0]["text"] if result else ""
        reply = chat_with_api(transcript, chat_id)

    elif file_type == 'photo':
        caption = file_info.get('caption', "")
        image_uri = encode_local_image(local_path)
        reply = vision_with_api([
            {"type": "image_url", "image_url": {"url": image_uri}},
            {"type": "text", "text": caption}
        ], chat_id)

    return reply if reply else None

def extract_file_info(message: dict) -> Optional[dict]:
    """从消息中提取文件元信息"""
    if "photo" in message:
        # 选择合适分辨率的图片
        photos = message["photo"]
        selected = next((p for p in reversed(photos) if p.get("width", 9999) <= 512 and p.get("height", 9999) <= 512), photos[-1])
        return {
            "file_type": "photo",
            "file_id": selected["file_id"],
            "file_name": f"photo_{selected.get('file_unique_id', selected['file_id'])}.jpg",
            "file_size": selected.get("file_size", 0),
            "caption": message.get("caption", "")
        }

    if "document" in message:
        doc = message["document"]
        return {
            "file_type": "document",
            "file_id": doc["file_id"],
            "file_name": doc.get("file_name", "unknown"),
            "file_size": doc.get("file_size", 0),
            "mime_type": doc.get("mime_type", ""),
            "caption": message.get("caption", "")
        }

    if "audio" in message:
        audio = message["audio"]
        name = audio.get("file_name", f"{audio.get('title', 'audio')}.mp3")
        return {
            "file_type": "audio",
            "file_id": audio["file_id"],
            "file_name": name,
            "file_size": audio.get("file_size", 0),
            "duration": audio.get("duration", 0),
            "caption": message.get("caption", "")
        }

    if "voice" in message:
        voice = message["voice"]
        return {
            "file_type": "voice",
            "file_id": voice["file_id"],
            "file_name": f"voice_{int(time.time())}.ogg",
            "file_size": voice.get("file_size", 0),
            "duration": voice.get("duration", 0),
            "caption": message.get("caption", "")
        }

    return None

def process_update(update: dict) -> None:
    """处理 webhook 推送的单条消息"""
    if "message" not in update:
        return
    message = update["message"]
    if message.get("chat", {}).get("type") != "private":
        return

    chat_id = message["chat"]["id"]
    text = message.get("text", "")

    # 文件处理分支
    file_info = extract_file_info(message)
    if file_info:
        logger.info(f"Got file from {chat_id}: {file_info['file_type']} - {file_info['file_name']}")
        local_path = download_file(file_info["file_id"], file_info["file_name"])
        if not local_path:
            send_message(chat_id, "文件下载失败，请稍后重试。")
            return

        file_info["local_path"] = local_path
        try:
            reply = execute(file_info, chat_id)
            if reply:
                send_message(chat_id, reply)
            else:
                send_message(chat_id, "文件已处理，但未生成有效回复。")
        except Exception as e:
            logger.exception("File processing error")
            send_message(chat_id, f"处理文件时出错：{e}")
        finally:
            # 清理临时文件
            if os.path.exists(local_path):
                os.remove(local_path)
        return

    # 纯文本处理分支
    if text:
        if text == "/start":
            send_message(chat_id, "您好！我是语音助手，可以发送文字、图片、文档或语音。")
            return

        logger.info(f"Text from {chat_id}: {text}")
        reply = chat_with_api(text, chat_id)
        if reply is None:
            send_message(chat_id, "请求超时，请稍后重试。")
            return

        # 根据 VOICE 环境变量决定回复形式
        if VOICE in ("0", "1"):         # 发送文本
            send_message(chat_id, reply)
        else:                           # 尝试发送语音
            ogg_path = tts_and_convert_to_ogg(reply, os.path.join(SEND_DIR, f"{chat_id}.ogg"))
            if ogg_path:
                if not send_voice(chat_id, ogg_path):
                    send_message(chat_id, reply)   # 语音失败则回退到文字
            else:
                send_message(chat_id, reply)

# ================== API 调用 ==================
def chat_with_api(user_message: str, chat_id: str) -> Optional[str]:
    """调用文本对话 API，并清洗响应"""
    payload = {
        "messages": [{"role": "user", "content": f"[{time.asctime()}] {user_message}"}],
        "chat_id": chat_id
    }
    try:
        resp = chat_session.post(CHAT_API_URL, json=payload, timeout=CHAT_API_TIMEOUT)
        resp.raise_for_status()
        raw = resp.text
        # 尝试解析为 JSON，若为字符串则去引号
        try:
            data = json.loads(raw)
            if isinstance(data, str):
                result = data
            elif isinstance(data, dict) and "content" in data:
                result = data["content"]
            else:
                result = raw
        except json.JSONDecodeError:
            # 手动清除可能的外层引号并转换转义符
            result = raw
            if len(result) >= 2 and result[0] == result[-1] and result[0] in ('"', "'"):
                result = result[1:-1]
            result = result.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n")
        # 如果返回的是 Markdown 格式，转为纯文本（可根据需要调整）
        return md_to_plain_via_html(result)  # 假设对话返回 Markdown
    except requests.Timeout:
        logger.error("Chat API timeout")
        return None
    except Exception as e:
        logger.error(f"Chat API error: {e}")
        return None

def vision_with_api(user_message: list, chat_id: str) -> Optional[str]:
    """调用多模态 API"""
    payload = {
        "messages": [{"role": "user", "content": user_message}],
        "chat_id": chat_id
    }
    try:
        resp = chat_session.post(CHAT_API_URL, json=payload, timeout=CHAT_API_TIMEOUT)
        resp.raise_for_status()
        raw = resp.text
        # 与 chat_with_api 相同的清洗逻辑
        return raw.strip('"').strip("'").replace('\\n', '\n')
    except requests.Timeout:
        logger.error("Chat API timeout")
        return None
    except Exception as e:
        logger.error(f"Chat API error: {e}")
        return None

# ================== Webhook 管理 ==================
def set_webhook() -> bool:
    if not WEBHOOK_URL:
        logger.error("WEBHOOK_URL is not set")
        return False
    url = WEBHOOK_URL.rstrip('/') + '/webhook'
    payload = {"url": url, "allowed_updates": ["message"]}
    if SECRET_TOKEN:
        payload["secret_token"] = SECRET_TOKEN
    try:
        resp = telegram_session.post(f"{PROXY_URL}/setWebhook", json=payload, timeout=10)
        resp.raise_for_status()
        if resp.json().get("ok"):
            logger.info(f"Webhook set to {url}")
            return True
        else:
            logger.error(f"setWebhook failed: {resp.json()}")
            return False
    except Exception as e:
        logger.error(f"Error setting webhook: {e}")
        return False

def delete_webhook() -> bool:
    try:
        resp = telegram_session.post(f"{PROXY_URL}/deleteWebhook", timeout=10)
        resp.raise_for_status()
        logger.info("Webhook deleted")
        return True
    except Exception as e:
        logger.error(f"Error deleting webhook: {e}")
        return False

# ================== Flask 路由 ==================
@app.route('/webhook', methods=['POST'])
def webhook():
    try:
        update = request.get_json()
        if update:
            process_update(update)
        return jsonify({"status": "ok"}), 200
    except Exception as e:
        logger.exception("Webhook processing error")
        return jsonify({"status": "error"}), 500

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "healthy", "model_loaded": model is not None}), 200

# ================== 启动 ==================
def main():
    global model
    logger.info("Starting Bot in Webhook Mode")
    logger.info(f"Proxy URL: {PROXY_URL}")
    logger.info(f"Chat API: {CHAT_API_URL}")

    # 初始化 ASR 模型
    model = AutoModel(
        model="paraformer-zh",
        vad_model="fsmn-vad",
        punc_model="ct-punc",
        device="cuda" if os.getenv("CUDA_VISIBLE_DEVICES") else "cpu",
        disable_update=True
    )
    logger.info("ASR model loaded")

    # 先删除旧 webhook，再设置新的
    delete_webhook()
    if not set_webhook():
        logger.error("Webhook setup failed, exiting.")
        return

    # SSL 证书配置
    ssl_cert = os.getenv("SSL_CERT_PATH", "./cert.pem")
    ssl_key = os.getenv("SSL_KEY_PATH", "./key.pem")
    use_ssl = os.path.exists(ssl_cert) and os.path.exists(ssl_key)
    if use_ssl:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(ssl_cert, ssl_key)
        app.run(host="0.0.0.0", port=8443, ssl_context=context, debug=False)
    else:
        logger.warning("SSL certificates not found, starting without HTTPS (not recommended)")
        app.run(host="0.0.0.0", port=8443, debug=False)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        logger.info("Bot stopped by user")
        delete_webhook()
    finally:
        telegram_session.close()
        chat_session.close()