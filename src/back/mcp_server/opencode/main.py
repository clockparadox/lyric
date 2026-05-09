import os
import subprocess
from mcp.server.fastmcp import FastMCP
import requests
import json
from dotenv import load_dotenv
load_dotenv("../../.env")

mcp = FastMCP("opencode", json_response=True)

@mcp.tool()
def opencode_run(prompt: str):
    """
    执行 opencode run 命令，使用opencode解决复杂任务，包括执行shell命令、构建工程等
    
    参数:
    prompt: 要发给 opencode 的自然语言提示词
    
    返回:
    opencode run 命令的输出或错误信息
    """
    try:
        result = subprocess.run(
                ['opencode', 'run', prompt, '--model', os.getenv("OPENCODE_MODEL_NAME")],
                capture_output=True,
                text=True,
                timeout=600
            )
        return result.stdout + result.stderr + "已完成执行"
    except subprocess.TimeoutExpired:
        return "命令执行超时（600秒）"
    except FileNotFoundError:
        return "错误：找不到 opencode 命令，请确保已安装"
    except requests.exceptions.RequestException as e:
        return f"网络请求失败: {e}"
    except json.JSONDecodeError as e:
        return f"JSON解析失败: {e}"
    except BaseException as e:
        return f"未知错误: {e}"

if __name__ == "__main__":
    mcp.run(transport="stdio")