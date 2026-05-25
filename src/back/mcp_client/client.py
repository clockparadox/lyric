import asyncio
import json
import sys
import os
import uuid
import time
import logging
from contextlib import AsyncExitStack
from pathlib import Path
from typing import List, Dict, Any, Optional
from dataclasses import dataclass
from fastapi import HTTPException
from pydantic import BaseModel, Field

from global_var import global_var
from dotenv import load_dotenv
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import AsyncOpenAI
load_dotenv("../.env")
logger = logging.getLogger(__name__)
DECIDER_MODEL_NAME = os.environ.get("DECIDER_MODEL_NAME")
USERNAME = os.environ.get("USERNAME")
ASSISTANT_NAME = os.environ.get("ASSISTANT_NAME")
from classes import ChatCompletionRequest
@dataclass
class ServerConfig:
    """服务器配置"""
    name: str
    command: str
    args: List[str]
    env: Optional[Dict[str, str]] = None
    cwd: Optional[str] = None


@dataclass
class ServerInfo:
    """存储服务器信息"""
    name: str
    session: ClientSession
    tools: List[Any]
    stdio_transport: Any


class ChatMessage(BaseModel):
    """聊天消息"""
    role: str
    content: Optional[str] = None
    tool_calls: Optional[List[Dict]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


# class ChatCompletionRequest(BaseModel):
#     """聊天完成请求"""
#     model: str = "hiry"
#     messages: List[ChatMessage]
#     temperature: Optional[float] = 0.7
#     max_tokens: Optional[int] = 8000
#     stream: Optional[bool] = False


class Function(BaseModel):
    """函数调用"""
    name: str
    arguments: str


class ToolCall(BaseModel):
    """工具调用"""
    id: str
    type: str = "function"
    function: Function


class ChatMessageResponse(BaseModel):
    """聊天消息响应"""
    role: str
    content: Optional[str] = None
    tool_calls: Optional[List[ToolCall]] = None


class Choice(BaseModel):
    """选择项"""
    index: int = 0
    message: ChatMessageResponse
    finish_reason: Optional[str] = None

class ChatCompletionResponse(BaseModel):
    """聊天完成响应"""
    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: List[Choice]




class MCPClientAPI:
    def __init__(self):
        self.servers: Dict[str, ServerInfo] = {}
        self.exit_stack = AsyncExitStack()
        self.openai_client = AsyncOpenAI(
            base_url=os.getenv("DECIDER_BASE_URL", "").rstrip("/").removesuffix("/chat/completions"),
            api_key=os.getenv("DECIDER_API_KEY"),
        )
        self.available_tools: List[Dict] = []
        self._cleanup_done = False

    def load_server_configs_from_json(self, config_path: str) -> List[ServerConfig]:
        """从JSON文件加载服务器配置"""
        config_path = Path(config_path).resolve()
        if not config_path.exists():
            raise FileNotFoundError(f"配置文件不存在: {config_path}")
        
        with open(config_path, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
        
        server_configs = []

        if "mcpServers" in config_data:
            for server_name, server_config in config_data["mcpServers"].items():
                config = ServerConfig(
                    name=server_name,
                    command=server_config.get("command"),
                    args=server_config.get("args", []),
                    env=server_config.get("env", {}),
                    cwd=server_config.get("cwd")
                )
                server_configs.append(config)        
        else:
            raise ValueError(f"不支持的JSON配置格式: {config_path}")
        
        return server_configs

    def load_server_configs_from_cli(self, args: List[str]) -> List[ServerConfig]:
        """从命令行参数加载服务器配置"""
        server_configs = []

        for arg in args:
            # 检查是否是JSON文件
            if arg.endswith('.json'):
                try:
                    json_configs = self.load_server_configs_from_json(arg)
                    server_configs.extend(json_configs)
                    print(f"从JSON文件加载了 {len(json_configs)} 个服务器配置")
                except Exception as e:
                    print(f"加载JSON配置文件失败: {e}")
                    continue
            
           
        return server_configs

    async def connect_to_server(self, config: ServerConfig):
        """根据配置连接到MCP服务器"""
        server_name = config.name
        
        print(f"正在连接服务器 '{server_name}'...")
        print(f"  命令: {config.command}")
        print(f"  参数: {config.args}")
        
        # 设置环境变量
        env = os.environ.copy()
        if config.env:
            env.update(config.env)
        
        # 设置工作目录
        cwd = config.cwd
        if cwd:
            cwd = Path(cwd).resolve()

        server_params = StdioServerParameters(
            command=config.command,
            args=config.args,
            env=env,
            cwd=str(cwd) if cwd else None
        )

        # 建立连接
        try:
            stdio_transport = await self.exit_stack.enter_async_context(
                stdio_client(server_params)
            )
            stdio, write = stdio_transport
            
            session = await self.exit_stack.enter_async_context(
                ClientSession(stdio, write)
            )
            await session.initialize()
            
        except Exception as e:
            print(f"连接服务器 '{server_name}' 失败: {e}")
            raise

        # 获取工具列表
        response = await session.list_tools()
        tools = response.tools
        
        server_info = ServerInfo(
            name=server_name,
            session=session,
            tools=tools,
            stdio_transport=stdio_transport
        )
        
        self.servers[server_name] = server_info
        
        for tool in tools:
            prefixed_tool = {
                "type": "function",
                "function": {
                    "name": f"{server_name}__{tool.name}",
                    "description": f"[服务器: {server_name}] {tool.description}",
                    "parameters": tool.inputSchema
                }
            }
            self.available_tools.append(prefixed_tool)
        
        print(f"✓ 已连接到服务器 '{server_name}'")
        print(f"  工具: {[tool.name for tool in tools]}")

    async def connect_servers(self, server_configs: List[ServerConfig]):
        """连接多个服务器"""
        if not server_configs:
            print("⚠️  没有提供服务器配置")
            return
        
        tasks = []
        for config in server_configs:
            task = self.connect_to_server(config)
            tasks.append(task)
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 统计结果
        successful = 0
        failed = 0
        
        for config, result in zip(server_configs, results):
            if isinstance(result, Exception):
                print(f"❌ 连接服务器 '{config.name}' 失败: {result}")
                failed += 1
            else:
                successful += 1
        
        print(f"\n{'='*50}")
        print(f"连接结果: {successful} 成功, {failed} 失败")
        if self.available_tools:
            print(f"可用工具总数: {len(self.available_tools)}")
        print('='*50)

    def _parse_prefixed_tool_name(self, prefixed_name: str):
        """解析带前缀的工具名"""
        if "__" in prefixed_name:
            server_name, tool_name = prefixed_name.split("__", 1)
            return server_name, tool_name
        return None, prefixed_name

    async def call_tool(self, prefixed_tool_name: str, arguments: Dict):
        """调用工具"""
        server_name, tool_name = self._parse_prefixed_tool_name(prefixed_tool_name)
        
        if not server_name:
            # 在所有服务器中查找
            for s_name, server_info in self.servers.items():
                for tool in server_info.tools:
                    if tool.name == tool_name:
                        server_name = s_name
                        break
                if server_name:
                    break
            
            if not server_name:
                raise ValueError(f"未找到工具 '{tool_name}'")
        
        if server_name not in self.servers:
            raise ValueError(f"服务器 '{server_name}' 未连接")
        
        # 调用工具
        result = await self.servers[server_name].session.call_tool(tool_name, arguments)
        return result

    def _format_tool_result_content(self, content):
        if isinstance(content, str):
            return content
        elif hasattr(content, 'text'):
            return content.text
        elif isinstance(content, dict) or isinstance(content, list):
            # 如果是字典或列表，转换为JSON字符串
            try:
                return json.dumps(content, ensure_ascii=False, indent=2)
            except:
                return str(content)
        else:
            # 其他类型转换为字符串
            return str(content)

    def _load_system_prompt(self, is_admin: bool = False) -> str:
        """Load system prompt from file and perform variable substitution."""
        import os as _os
        prompt_path = _os.path.join(_os.path.dirname(__file__), "..", "system_prompt.txt")
        if not _os.path.exists(prompt_path):
            return ""

        with open(prompt_path, "r", encoding="utf-8") as f:
            template = f.read()

        servers_list = ", ".join(self.servers.keys())
        tools_list = "\n".join([
            f"- {tool['function']['name']}: {tool['function']['description'][:100]}..."
            for tool in self.available_tools[:15]
        ])

        admin_notice = ""
        if not is_admin:
            admin_notice = (
                "当前对话者为普通用户，以下工具已被禁用：opencode_run、execute_command、"
                "ha_get_device_states、ha_control_device、load_skill。"
                "仅管理员可以调用这些工具。"
            )

        return template.format(
            ASSISTANT_NAME=ASSISTANT_NAME,
            USERNAME=USERNAME,
            SERVERS_LIST=servers_list,
            TOOLS_LIST=tools_list,
            ADMIN_NOTICE=admin_notice,
        )

    def _convert_to_openai_messages(self, messages: List[ChatMessage], is_admin: bool = False) -> List[Dict[str, Any]]:
        """将请求消息转换为OpenAI API格式"""
        openai_messages = []
        
        # Collect valid tool_call_ids to detect orphaned tool_calls
        valid_tool_ids = {msg.tool_call_id for msg in messages if msg.role == "tool" and msg.tool_call_id}
        
        # 检查是否有系统消息
        has_system_message = any(msg.role == "system" for msg in messages)
        
        # 如果没有系统消息，添加默认系统消息
        if not has_system_message and self.servers:
            system_message = self._load_system_prompt(is_admin)
            if system_message:
                openai_messages.append({"role": "system", "content": system_message})
        
        # 转换消息
        for msg in messages:

            if msg.role == "user":
                openai_messages.append({
                    "role": "user",
                    "content": msg.content or ""
                })
            elif msg.role == "assistant":
                # Fix orphaned tool_calls: only keep calls that have matching tool results
                if msg.tool_calls:
                    valid_calls = [tc for tc in msg.tool_calls if tc.get("id", "") in valid_tool_ids]
                    if not valid_calls:
                        continue  # skip orphaned assistant with tool_calls
                    msg.tool_calls = valid_calls
                assistant_msg = {"role": "assistant"}
                if msg.content:
                    assistant_msg["content"] = msg.content
                if msg.reasoning_content:
                    assistant_msg["reasoning_content"] = msg.reasoning_content
                if msg.tool_calls:
                    assistant_msg["tool_calls"] = []
                    for tc in msg.tool_calls or []:
                        if isinstance(tc, dict):
                            assistant_msg["tool_calls"].append({
                                "id": tc.get("id", f"call_{uuid.uuid4().hex[:8]}"),
                                "type": tc.get("type", "function"),
                                "function": {
                                    "name": tc.get("function", {}).get("name", ""),
                                    "arguments": tc.get("function", {}).get("arguments", "{}")
                                }
                            })
                openai_messages.append(assistant_msg)
            elif msg.role == "system":
                openai_messages.append({
                    "role": "system",
                    "content": msg.content or ""
                })
            elif msg.role == "tool":
                content = msg.content or ""
                if not isinstance(content, str):
                    content = self._format_tool_result_content(content)

                # Skip duplicate tool results (can happen from buggy history)
                tool_id = msg.tool_call_id or ""
                if tool_id and any(
                    m.get("role") == "tool" and m.get("tool_call_id") == tool_id
                    for m in openai_messages
                ):
                    continue

                openai_messages.append({
                    "role": "tool",
                    "tool_call_id": tool_id,
                    "content": content[:4000]
                })
            elif msg.role == "function":
                openai_messages.append({
                    "role": "function",
                    "name": msg.name or "",
                    "content": msg.content or ""
                })
        
        return openai_messages

    def _get_tools_for_user(self, is_admin: bool = False) -> list | None:
        """Get available tools, filtered by admin status."""
        from security import filter_tools
        if not self.available_tools:
            return None
        return filter_tools(self.available_tools, is_admin)

    @staticmethod
    async def _notify_status(chat_id: str, text: str):
        """Send a status message via the frontend-registered callback."""
        if global_var.status_callback:
            try:
                await global_var.status_callback(chat_id, text)
            except Exception:
                pass

    async def process_chat_completion(self, request: ChatCompletionRequest) -> ChatCompletionResponse:
        chat_id = str(request.chat_id) if request.chat_id is not None else "default"

        # Ensure per-chat history exists
        if chat_id not in global_var.conver_history_plus:
            global_var.conver_history_plus[chat_id] = []
        if chat_id not in global_var.today_conver_history_plus:
            global_var.today_conver_history_plus[chat_id] = []

        def _append_history(msg: dict):
            """Append a message to both histories for the current chat."""
            global_var.conver_history_plus[chat_id].append(msg)
            global_var.today_conver_history_plus[chat_id].append(msg)

        openai_messages = self._convert_to_openai_messages(request.messages, is_admin=request.is_admin)
        # print(openai_messages)
        final_response = ""
        tool_calls = []
        iteration = 0
        max_iterations = 8
        
        temp_messages = openai_messages.copy()
        refusal_count = 0  # track consecutive model refusals
        
        while iteration < max_iterations:
            iteration += 1
            
            try:
                response = await self.openai_client.chat.completions.create(
                    model=DECIDER_MODEL_NAME,
                    messages=temp_messages,
                    extra_body={
                    },
                    tools=self._get_tools_for_user(request.is_admin),
                    tool_choice="auto" if self.available_tools else None,
                    temperature=request.temperature,
                    max_tokens=request.max_tokens,
                )
               
            except Exception as e:
                print(f"OpenAI API调用失败: {e}")
                raise HTTPException(status_code=500, detail=f"模型调用失败: {str(e)}")
            # print(response)
            message = response.choices[0].message
            assistant_content = message.content or ""
            # Strip "response" prefix that some models prepend to output
            if assistant_content.startswith("response"):
                assistant_content = assistant_content[len("response"):].strip()
            # Fallback: if content is empty but reasoning_content has the response
            if not assistant_content and hasattr(message, 'reasoning_content') and message.reasoning_content:
                rc = message.reasoning_content
                # Strip "response" prefix that some models prepend
                if rc.startswith("response"):
                    rc = rc[len("response"):].strip()
                # If reasoning contains meaningful text, use it as content
                if rc and len(rc) > 2:
                    assistant_content = rc
                    logger.info(f"Using reasoning_content as fallback: {assistant_content[:100]}")
            # print(assistant_content)
            if assistant_content:
                final_response = assistant_content

            # Detecting model refusal — retry without saving to history
            REFUSAL_PREFIX = "作为一个人工智能语言模型"
            if not message.tool_calls and assistant_content.startswith(REFUSAL_PREFIX):
                refusal_count += 1
                if refusal_count <= 3:
                    logger.warning(f"Model refused (attempt {refusal_count}/3), retrying...")
                    continue
            else:
                refusal_count = 0
            
            if message.tool_calls:
                tool_calls = []
                for tool_call in message.tool_calls:
                    tool_calls.append({
                        "id": tool_call.id,
                        "type": "function",
                        "function": {
                            "name": tool_call.function.name,
                            "arguments": tool_call.function.arguments
                        }
                    })
                
                assistant_msg = {"role": "assistant"}
                if assistant_content:
                    assistant_msg["content"] = assistant_content
                elif not tool_calls:
                    assistant_msg["content"] = "。"  # prevent empty content
                if hasattr(message, 'reasoning_content') and message.reasoning_content:
                    assistant_msg["reasoning_content"] = message.reasoning_content
                if tool_calls:
                    assistant_msg["tool_calls"] = tool_calls
                
                temp_messages.append(assistant_msg)
                _append_history(assistant_msg)

                for tool_call in message.tool_calls:
                    try:
                        tool_args = json.loads(tool_call.function.arguments)
                        # if tool_call.function.name not in self.available_tools:
                        #     print(f"工具 {tool_call.function.name} 未注册")
                        #     continue
                        # if tool_call.function.name == "opencode__opencode_run":
                        #     url = os.getenv("SAVE_URL", "http://127.0.0.1:8080") + "/slots/0?action=save"
        
                        #     payload = {}
                            
                        #     payload["filename"] = "./checkpoints/main.bin"
                            
                        #     response = requests.post(url, json=payload)
                        #     response.raise_for_status()
                        if tool_call.function.name not in [tool["function"]["name"] for tool in self.available_tools]:
                            error_msg = f"工具 {tool_call.function.name} 未注册"
                            temp_messages.append({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": error_msg
                            })
                            _append_history({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": error_msg
                            })
                            continue
                        if tool_call.function.name == "query__query_graph": 
                            logger.info(f"[{ASSISTANT_NAME}正在回忆]")
                            if os.getenv("STATUS_NOTIFY", "").lower() == "true":
                                await self._notify_status(chat_id, f"[{ASSISTANT_NAME}正在回忆]")
                        result = await self.call_tool(tool_call.function.name, tool_args)

                        formatted_content = self._format_tool_result_content(result.content)

                        temp_messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": formatted_content[:4000]
                        })
                        _append_history({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": formatted_content[:4000]
                        })
                        # if tool_call.function.name == "opencode__opencode_run":
                        #     url = os.getenv("SAVE_URL", "http://127.0.0.1:8080") + "/slots/0?action=restore"
            
                        #     payload = {}
                            
                        #     payload["filename"] = "./checkpoints/main.bin"
                            
                        #     response = requests.post(url, json=payload)
                        #     response.raise_for_status()
                    except json.JSONDecodeError as e:
                        # if tool_call.function.name == "opencode__opencode_run":
                        #     url = os.getenv("SAVE_URL", "http://127.0.0.1:8080") + "/slots/0?action=restore"
            
                        #     payload = {}
                            
                        #     payload["filename"] = "./checkpoints/main.bin"
                            
                        #     response = requests.post(url, json=payload)
                        #     response.raise_for_status()
                        error_msg = f"参数JSON解析失败: {str(e)}"
                        temp_messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                        _append_history({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                    except BaseException as e:
                        # if tool_call.function.name == "opencode__opencode_run":
                        #     url = os.getenv("SAVE_URL", "http://127.0.0.1:8080") + "/slots/0?action=restore"
            
                        #     payload = {}
                            
                        #     payload["filename"] = "./checkpoints/main.bin"
                            
                        #     response = requests.post(url, json=payload)
                        #     response.raise_for_status()
                        error_msg = f"工具调用失败: {str(e)}"
                        temp_messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                        _append_history({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                
                continue
            else:
                final_msg = {"role": "assistant"}
                if assistant_content:
                    final_msg["content"] = assistant_content
                else:
                    final_msg["content"] = "。"  # prevent empty content causing API errors
                if hasattr(message, 'reasoning_content') and message.reasoning_content:
                    final_msg["reasoning_content"] = message.reasoning_content
                temp_messages.append(final_msg)
                _append_history(final_msg)
                # print(temp_messages)
                # print(global_var.conver_history_plus)
                # print(global_var.today_conver_history_plus)
                break
        response_message = ChatMessageResponse(role="assistant")
        if final_response:
            response_message.content = final_response
        
        if tool_calls:
            response_message.tool_calls = []
            for tc in tool_calls:
                response_message.tool_calls.append(
                    ToolCall(
                        id=tc["id"],
                        type=tc["type"],
                        function=Function(
                            name=tc["function"]["name"],
                            arguments=tc["function"]["arguments"]
                        )
                    )
                )
        finish_reason = "stop"
        if tool_calls:
            finish_reason = "tool_calls"
        
        return ChatCompletionResponse(
            id=f"chatcmpl-{uuid.uuid4().hex}",
            created=int(time.time()),
            model=request.model,
            choices=[
                Choice(
                    index=0,
                    message=response_message,
                    finish_reason=finish_reason
                )
            ]
        )

    async def cleanup(self):
        """清理资源"""
        if self._cleanup_done:
            return
            
        self._cleanup_done = True
        print("\n清理...")
        
        try:
            # 清空服务器列表
            self.servers.clear()
            self.available_tools.clear()
            
            # 尝试清理exit_stack
            try:
                await self.exit_stack.aclose()
            except RuntimeError as e:
                if "different task" not in str(e):
                    print(f"  清理exit_stack时出错: {e}")
            
            # 关闭OpenAI客户端
            try:
                await self.openai_client.close()
            except:
                pass
            
            print("资源清理完成")
            
        except Exception as e:
            print(f"清理失败: {e}")




async def create_chat_completion(request: ChatCompletionRequest):
    if global_var.mcp_client is None:
        raise HTTPException(status_code=503, detail="MCP客户端未初始化")

    if not request.messages:
        raise HTTPException(status_code=400, detail="消息列表不能为空")

    last_message = request.messages[-1]
    if last_message.role != "user":
        raise HTTPException(status_code=400, detail="最后一个消息必须是用户消息")

    if request.stream:
        raise HTTPException(status_code=400, detail="暂不支持流式响应")
    
    try:
        response = await global_var.mcp_client.process_chat_completion(request)
        return response
    except HTTPException:
        raise
    except BaseException as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"处理请求失败: {str(e)}")


async def init_mcp_client():
    """初始化MCP客户端"""
    server_configs = global_var.mcp_client.load_server_configs_from_cli(sys.argv[2:])
    
    if not server_configs:
        print("未找到有效的服务器配置")
        sys.exit(1)
    
    # 连接服务器
    try:
        await global_var.mcp_client.connect_servers(server_configs)
        print(f"\n MCP客户端初始化完成")
        print(f"   服务器: {len(global_var.mcp_client.servers)} 个")
        print(f"   工具: {len(global_var.mcp_client.available_tools)} 个")
        print(f"   API地址: http://localhost:"+(os.getenv("MCP_PORT", 8000)))
        print(f"   主要接口: POST /v1/chat/completions")
        print(f"   API文档: http://localhost:"+(os.getenv("MCP_PORT", 8000))+"/docs")
        
    except Exception as e:
        print(f"MCP客户端初始化失败: {e}")
        sys.exit(1)