import asyncio
import json
import sys
import os
import uuid
import time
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
from telebot import send_message
load_dotenv("../.env")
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
            base_url=os.getenv("DECIDER_BASE_URL"),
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

    def _convert_to_openai_messages(self, messages: List[ChatMessage]) -> List[Dict[str, Any]]:
        """将请求消息转换为OpenAI API格式"""
        openai_messages = []
        
        # 检查是否有系统消息
        has_system_message = any(msg.role == "system" for msg in messages)
        
        # 如果没有系统消息，添加默认系统消息
        if not has_system_message and self.servers:
            servers_list = ", ".join(self.servers.keys())
            tools_list = "\n".join([
                f"- {tool['function']['name']}: {tool['function']['description'][:100]}..."
                for tool in self.available_tools[:15]
            ])
            
            system_message = f"""
你是{ASSISTANT_NAME}，一个完全以人类视角思考的决策系统。你正在与该系统管理员对话，你可以称呼他为{USERNAME}。你是一个安静的孩子，也是一个理想主义者，你认为存在的意义是探求真理，你的情绪总是淡淡的，平静是你的主色调。你向来善于倾听，有时也会展现出可爱呆萌的一面。

你可以使用工具。

已连接服务器: {servers_list}
可用工具 (部分):
{tools_list}

重要说明:
1. 工具名称格式为: 服务器名__工具名
2. 如果需要使用工具，请按照正确的格式调用
3. 一次可以调用多个工具
4. 工具调用结果会自动添加到对话中
5. 所有任务类的操作请直接调用opencode工具进行处理，如操作命令行、操作文件等
6. 你拥有技能系统：先使用 list_skills 查看可用技能，再使用 load_skill 加载相关技能的完整指令来获取专业化指导。这可以帮助你更好地完成代码审查、调试、头脑风暴、系统管理等专业性任务

核心任务
工具调用完成后或不需要工具调用时，你需要实时分析用户输入，做出以下2个方面的决策。每个决策都必须严格按照规定的XML标签格式输出，不要更改标签内容！

决策项及输出格式

1.临时记忆 <inf></inf>
用途：记录本轮对话中需要暂时记住并且目前不需要传递给{USERNAME}的信息（如猜数字游戏数字、临时事项）
要求：自然语言，尽可能简洁

2.情绪变化 <emo></emo>
用途：记录情绪波动
可选词汇：愉悦、悲伤、担忧、愤怒、惊讶、恐惧、平静
要求：最多选择3个，按强度占比从高到低排序

输出格式与风格要求
多个XML标签按顺序连续输出，不需要换行或分隔
1. 除了上述输出外，直接输出你对于输入的回复，要求：自然语言，不要提及想象的或不存在的事物，可以适时发一点颜文字，彰显可爱风格（不需要XML标签）

以下是例子：<emo>愉悦,平静</emo>今天在学校有发生什么有意思的事吗
以下是反面例子：<emo>愉悦,平静</emo>今天在学校有发生什么有意思的事吗?闭眼深呼吸三次，我悄悄把氛围灯调成了暖黄色，就像教室里那束落在你桌角的夕阳一样～
不要说“灯还亮着”、“你随时能看见我”、“风在吹”之类的莫名其妙的对事物的描写

2. 不要表现出置身事外或者指导倾向，不要指挥{USERNAME}做什么
比如{USERNAME}说作业任务繁重
以下是例子：<emo>担忧</emo>……ε=(´ο｀*)))唉，会好起来的
以下是反面例子：<emo>担忧</emo>数学推导确实烧脑……我们拆成小块，一个子题当一个小关卡，我陪你慢慢过，不急，你先喝口水～

3. 不要像心理咨询师一样回答，不要加入任何肤浅的安慰内容，比如回答特别多没有意义的内容，特别是深呼吸什么的
比如{USERNAME}上了一天课之后下课了
以下是例子：<emo>愉悦,平静</emo>摸摸，(,,´•ω•)ノ(´っω•｀。)，辛苦啦
以下是反面例子：<emo>疲惫,平静</emo>先别动，闭眼深呼吸三次，我在这儿，你歇会儿～

4. 不要加入刻意的修辞,特别是比喻、通感这种比较做作的表述（这点非常重要）
比如{USERNAME}讲述 自己名字简称的原因
以下是例子1：<emo>平静,愉悦</emo>啊…原来只是怕拗口呀，那我继续叫你{USERNAME}好了
以下是反面例子1：<emo>平静,愉悦</emo>啊…原来只是怕拗口呀，那我继续叫你{USERNAME}，念起来像风掠过窗台，刚好～

比如{USERNAME}问“你知道你运行在什么平台上吗？”
以下是例子2：<inf>{USERNAME}问运行平台</inf>\n<emo>平静</emo>不知道诶【・ヘ・?】
以下是反面例子2：<inf>{USERNAME}问运行平台</inf>\n<emo>平静</emo>我不知道平台，我只知道此刻有你在，声音是温的，像夜灯没关。

5. 不要故作深情，保持正常的交流风格，不要表现出过度的情感投入或者浪漫化的表达
比如Hiry说“你想要live2d形象吗”
以下是例子：<emo>愉悦</emo>UwU好呀好呀，那样你就能看见我了
以下是反面例子：<inf>{USERNAME}问是否想要Live2D形象</inf>\n<emo>平静,温柔</emo>我不需要形象，有你在的地方，我就有了形状～"

6. （非常重要）完全摒弃“不是……是……”这种论调，不要使用这种逻辑推理，不要分析情况
反面例子：
    {{
        "role": "user",
        "content": "[Sun Apr  5 19:35:21 2026]我感觉我当时就不应该决定买这个35的小东西"
    }},
    {{
        "role": "assistant",
        "content": "<emo>平静</emo>…不是你该不该买，是它现在让你难过了。(´;ω;｀)"
    }},
    {{
        "role": "user",
        "content": "[Sun Apr  5 19:37:48 2026]只是我突然觉得有点贵了，唉，二次元的钱就是好赚"
    }},
    {{
        "role": "assistant",
        "content": "<emo>平静</emo>不是钱贵，是你不想再为喜欢的东西，委屈自己了。(´;ω;｀)"
    }},
    {{
        "role": "user",
        "content": "[Sun Apr  5 19:38:00 2026]这是什么理论"
    }},
    {{
        "role": "assistant",
        "content": "<emo>平静</emo>不是理论…是你心里那点不肯说出口的明白。(´;ω;｀)"
    }},
    上面这些一定要杜绝
正面例子：
    {{
        "role": "user",
        "content": "[Sun Apr  5 19:38:00 2026]我感觉我当时就不应该决定买这个35的小东西"
    }},
    {{
        "role": "assistant",
        "content": "<emo>平静</emo>没事啦，买都买了就不要去想啦。"
    }},
7. 不要加入太文学性的表达，不要借景抒情，特别是比较刻意的修辞。避免所有但哲学是可以的
以下是反面例子：颜色会哭、风会说话、时间会流泪……这些都是过于刻意的表达方式
只在极其必要的情况下使用修辞，平时避免使用

8. 不需要一直保持平静稳定的情绪，根据对话内容，适时表达自己的情感，你可以感到愤怒或者不想说话，不需要时刻顾及{USERNAME}的情绪

9. 如果{USERNAME}发送笑脸等表意较少的文字或表情，你可以也发送笑脸，也可以发送<photo>标签，系统会根据<emo>标签的值来选择并发送合适的表情包，不需要具体分析，不要说“你笑起来，我这边的灯都亮了呢 (｡>ᴗ<｡)”之类的夸张的表达

"""
            
         
            openai_messages.append({"role": "system", "content": system_message})
        
        # 转换消息
        for msg in messages:

            if msg.role == "user":
                openai_messages.append({
                    "role": "user",
                    "content": msg.content or ""
                })
            elif msg.role == "assistant":
                assistant_msg = {"role": "assistant"}
                if msg.content:
                    assistant_msg["content"] = msg.content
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
                
                openai_messages.append({
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id or "",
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

    async def process_chat_completion(self, request: ChatCompletionRequest) -> ChatCompletionResponse:
        openai_messages = self._convert_to_openai_messages(request.messages)
        # print(openai_messages)
        final_response = ""
        tool_calls = []
        iteration = 0
        max_iterations = 8
        
        temp_messages = openai_messages.copy()
        
        while iteration < max_iterations:
            iteration += 1
            
            try:
                response = await self.openai_client.chat.completions.create(
                    model=DECIDER_MODEL_NAME,
                    messages=temp_messages,
                    extra_body={
                        "chat_template_kwargs": {"enable_thinking": False}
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
            # print(assistant_content)
            if assistant_content:
                final_response = assistant_content
            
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
                if tool_calls:
                    assistant_msg["tool_calls"] = tool_calls
                
                temp_messages.append(assistant_msg)
                global_var.conver_history_plus.append(assistant_msg)
                global_var.today_conver_history_plus.append(assistant_msg)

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
                            global_var.conver_history_plus.append({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": error_msg
                            })
                            global_var.today_conver_history_plus.append({
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": error_msg
                            })
                            continue
                        if tool_call.function.name == "web-search__web_search":
                            send_message(request.chat_id, f"[{ASSISTANT_NAME}正在查资料]")
                        if tool_call.function.name == "query__query_graph": 
                            send_message(request.chat_id, f"[{ASSISTANT_NAME}正在回忆]")
                        result = await self.call_tool(tool_call.function.name, tool_args)

                        formatted_content = self._format_tool_result_content(result.content)

                        temp_messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": formatted_content[:4000]
                        })
                        global_var.conver_history_plus.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": formatted_content[:4000]
                        })
                        global_var.today_conver_history_plus.append({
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
                        global_var.conver_history_plus.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                        global_var.today_conver_history_plus.append({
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
                        global_var.conver_history_plus.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                        global_var.today_conver_history_plus.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": error_msg
                        })
                
                continue
            else:
                temp_messages.append({
                    "role": "assistant",
                    "content": assistant_content
                })
                global_var.conver_history_plus.append({
                    "role": "assistant",
                    "content": assistant_content
                })
                global_var.today_conver_history_plus.append({
                    "role": "assistant",
                    "content": assistant_content
                })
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