import asyncio
import subprocess
import shlex
import re
from typing import Any
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent
import os
ALLOWED_BASE_DIR = "/home/user/workspace"
MAX_OUTPUT_LENGTH = 50000
DEFAULT_TIMEOUT = 60

DANGEROUS_PATTERNS = [
    r"rm\s+-rf\s+/",
    r"rm\s+-rf\s+\*",
    r"mkfs",
    r"dd\s+if=.*of=/dev/",
    r">\s*/dev/sd[a-z]",
    r"cat\s+/dev/sd[a-z]",
    r"shutdown",
    r"reboot",
    r"init\s+0",
    r"init\s+6",
    r"halt",
    r"poweroff",
    r":\(\)\{\s*:\|\:\&\s*\};:",
]

DANGEROUS_COMMANDS = [
    "mkfs",
    "fsck",
    "dd",
    "fdisk",
    "parted",
    "shutdown",
    "reboot",
    "halt",
    "poweroff",
    "init",
]

# 需要后台执行的命令（GUI应用、服务等）
BACKGROUND_COMMANDS = [
    "media-player",
    "code",
    "microsoft-edge",
    "firefox",
    "chrome",
    "gedit",
    "nautilus",
    "vlc",
    "spotify",
    "discord",
    "slack",
    "thunderbird",
    "libreoffice",
]

server = Server("terminal-executor")


def is_path_safe(path: str) -> bool:
    import os

    try:
        abs_path = os.path.abspath(path)
        return abs_path.startswith(ALLOWED_BASE_DIR)
    except:
        return False


# def is_command_dangerous(command: str) -> tuple[bool, str]:
#     cmd_lower = command.lower().strip()
    
#     try:
#         cmd_parts = shlex.split(command) if " " in command else [command]
#         base_cmd = os.path.basename(cmd_parts[0]) if cmd_parts else ""
#     except:
#         base_cmd = command.split()[0] if command else ""

#     if any(base_cmd == cmd or base_cmd.startswith(cmd + " ") for cmd in DANGEROUS_COMMANDS):
#         return True, f"危险命令: {base_cmd}"

#     for pattern in DANGEROUS_PATTERNS:
#         if re.search(pattern, command, re.IGNORECASE):
#             return True, f"危险模式匹配: {pattern}"

#     if "|" in command or "&" in command or ";" in command:
#         if any(dc in cmd_lower for dc in DANGEROUS_COMMANDS):
#             return True, "包含危险命令的复合命令"

#     return False, ""
def is_command_dangerous(command: str) -> tuple[bool, str]:
    cmd_lower = command.lower().strip()
    
    # 更安全地提取第一个命令
    try:
        # 先提取第一个单词（忽略重定向、管道等）
        first_word = command.split()[0] if command.split() else ""
        # 如果是路径，获取basename
        base_cmd = os.path.basename(first_word) if first_word else ""
    except:
        base_cmd = ""

    # 检查危险命令
    if base_cmd in DANGEROUS_COMMANDS:
        return True, f"危险命令: {base_cmd}"

    # 检查危险模式
    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, command, re.IGNORECASE):
            return True, f"危险模式匹配: {pattern}"

    # 对于复合命令，只检查是否包含危险的基础命令
    dangerous_commands_in_cmd = [dc for dc in DANGEROUS_COMMANDS if dc in cmd_lower.split()]
    if dangerous_commands_in_cmd:
        return True, f"包含危险命令: {', '.join(dangerous_commands_in_cmd)}"

    return False, ""

def should_run_background(command: str) -> bool:
    """判断命令是否应该在后台执行"""
    try:
        cmd_parts = shlex.split(command) if " " in command else [command]
        base_cmd = os.path.basename(cmd_parts[0]) if cmd_parts else ""
        
        # 检查是否是已知的后台命令
        for bg_cmd in BACKGROUND_COMMANDS:
            if base_cmd == bg_cmd or base_cmd.startswith(bg_cmd + " "):
                return True
        
        # 如果命令已经包含 &，让它自己处理
        if command.strip().endswith("&"):
            return False
            
        # 检查是否包含 nohup 或 disown（已经是后台执行）
        if "nohup" in command or "disown" in command:
            return False
            
        return False
    except:
        return False


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="execute_command",
            description="在终端执行shell命令。工作目录限制在 /home/user/workspace,可以用'/path/to/media-player'播放音乐、用'code'打开vscode、用'microsoft-edge'打开edge浏览器。GUI应用会自动在后台执行。",
            inputSchema={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "要执行的shell命令"},
                    "cwd": {
                        "type": "string",
                        "description": f"工作目录，默认为 {ALLOWED_BASE_DIR}",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": f"超时时间(秒)，默认{DEFAULT_TIMEOUT}。后台执行的命令忽略此参数",
                    },
                    "background": {
                        "type": "boolean",
                        "description": "是否在后台执行（用于GUI应用、服务等），默认为自动检测",
                    },
                },
                "required": ["command"],
            },
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: Any) -> list[TextContent]:
    if name != "execute_command":
        raise ValueError(f"未知工具: {name}")

    cmd: str = arguments.get("command", "")
    cwd: str = arguments.get("cwd", ALLOWED_BASE_DIR)
    timeout: int = arguments.get("timeout", DEFAULT_TIMEOUT)
    background: bool = arguments.get("background", False)

    if not cmd or not cmd.strip():
        return [TextContent(type="text", text="错误: 命令不能为空")]

    if not is_path_safe(cwd):
        return [
            TextContent(type="text", text=f"错误: 工作目录必须在 {ALLOWED_BASE_DIR} 下")
        ]

    dangerous, reason = is_command_dangerous(cmd)
    if dangerous:
        return [TextContent(type="text", text=f"错误: 禁止执行危险命令 - {reason}")]

    # 自动判断是否后台执行
    run_background = background or should_run_background(cmd)
    
    try:
        if run_background:
            # 后台执行模式 - 使用 Popen 不等待
            # 重定向输出到 /dev/null 避免阻塞
            bg_cmd = f"{cmd} > /dev/null 2>&1 &"
            
            process = subprocess.Popen(
                bg_cmd,
                shell=True,
                cwd=cwd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,  # 创建新会话，避免僵尸进程
            )
            
            # 给进程一点时间启动
            await asyncio.sleep(0.1)
            
            # 检查进程是否立即退出（可能启动失败）
            if process.poll() is not None:
                return [TextContent(
                    type="text", 
                    text=f"警告: 后台命令可能启动失败 (PID: {process.pid}，已退出)\n命令: {cmd}"
                )]
            else:
                return [TextContent(
                    type="text", 
                    text=f"✓ 后台命令已启动 (PID: {process.pid})\n命令: {cmd}\n\n提示: 应用已在后台运行，不会阻塞其他操作。"
                )]
        else:
            # 前台执行模式 - 使用 run 等待完成
            result = subprocess.run(
                cmd, 
                shell=True, 
                cwd=cwd, 
                capture_output=True, 
                text=True, 
                timeout=timeout
            )

            stdout = result.stdout[:MAX_OUTPUT_LENGTH] if result.stdout else ""
            stderr = result.stderr[:MAX_OUTPUT_LENGTH] if result.stderr else ""

            if len(result.stdout) > MAX_OUTPUT_LENGTH:
                stdout += f"\n... (输出已截断，共 {len(result.stdout)} 字符)"
            if len(result.stderr) > MAX_OUTPUT_LENGTH:
                stderr += f"\n... (输出已截断，共 {len(result.stderr)} 字符)"

            output = f"[exit_code: {result.returncode}]\n"
            if stdout:
                output += f"\n[stdout]\n{stdout}"
            if stderr:
                output += f"\n[stderr]\n{stderr}"

            return [TextContent(type="text", text=output.strip())]

    except subprocess.TimeoutExpired:
        return [TextContent(type="text", text=f"错误: 命令执行超时 ({timeout}秒)")]
    except Exception as e:
        return [TextContent(type="text", text=f"错误: {str(e)}")]


async def main():
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream, write_stream, server.create_initialization_options()
        )


if __name__ == "__main__":
    asyncio.run(main())