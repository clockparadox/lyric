import os
import requests
import json
import time
from pathlib import Path
import subprocess
import os
from dotenv import load_dotenv
load_dotenv()
def tts_and_convert_to_ogg(text, output_ogg_path, quality=6, **tts_kwargs):
    """
    调用 GPT-SoVITS 生成 WAV 音频数据，并通过管道直接转换为 OGG 文件。
    
    参数:
        text (str): 要合成的文本。
        output_ogg_path (str): 最终的 .ogg 文件保存路径。
        quality (int): OGG 质量 (0-10)。
        **tts_kwargs: 传递给 gpt_sovits_tts 函数的其他参数。
    """
    audio_bytes = gpt_sovits_tts(text, return_bytes=True, **tts_kwargs)
    
    if not audio_bytes:
        print("TTS 生成失败")
        return None
    
    cmd = [
        'ffmpeg',
        '-f', 'wav',      # 输入格式
        '-i', 'pipe:0',   # 从标准输入读取
        '-c:a', 'libvorbis',
        '-q:a', str(quality),
        '-y',
        output_ogg_path
    ]
    
    try:
        process = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        stdout, stderr = process.communicate(input=audio_bytes)
        
        if process.returncode != 0:
            print(f"FFmpeg: {stderr.decode()}")
            return None
        
        return output_ogg_path
    except FileNotFoundError:
        print("ffmpeg is not installed")
        return None
def gpt_sovits_tts(
    text,
    server_url=os.getenv("TTS_SERVER_URL"),
    refer_wav_path=None,
    prompt_text=None,
    prompt_language="zh",
    text_language="zh",
    **kwargs
):
    

    api_url = f"{server_url.rstrip('/')}/"
    headers = {"Content-Type": "application/json"}
    payload = {
        "text": text,
        "text_language": text_language,
    }
    if refer_wav_path:
        payload["refer_wav_path"] = refer_wav_path
    if prompt_text:
        payload["prompt_text"] = prompt_text
    if prompt_language:
        payload["prompt_language"] = prompt_language

    optional_params = ["speed", "top_k", "top_p", "temperature", "cut_punc"]
    for param in optional_params:
        if param in kwargs:
            payload[param] = kwargs[param]

    try:
        response = requests.post(api_url, json=payload, headers=headers, timeout=60)
        response.raise_for_status()
        return response.content


    except requests.exceptions.RequestException as e:
        print(f"API 请求失败: {e}")
        if hasattr(e, 'response') and e.response is not None:
            print(f"{e.response.text}")
        return None
