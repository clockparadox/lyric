# Lyric

基于 AI 的 Telegram 聊天机器人，具备知识图谱记忆和可扩展的 MCP 工具框架。机器人人设是一个电玩少女，名叫 Lyric —— 表达自然、随性、富有情感。

## 架构总览

```
 Telegram 用户
      │
      ▼  长轮询 (getUpdates)
┌─────────────┐    HTTP POST     ┌───────────────┐
│  telebot.py  │ ───────────────►│  main.py:8000  │
│  (机器人循环) │                 │  (FastAPI)     │
└─────────────┘                 └───────┬───────┘
                                        │ /chat
                                        ▼
                              ┌─────────────────────┐
                              │  MCPClientAPI        │
                              │  (工具分发)           │
                              └─────────┬───────────┘
                                        │
                          ┌─────────────┼─────────────┐
                          ▼             ▼             ▼
                    ┌──────────┐ ┌──────────┐ ┌──────────┐
                    │ DECIDER  │ │  Neo4j   │ │   MCP    │
                    │  决策模型  │ │  知识图谱 │ │  服务器   │
                    └──────────┘ └──────────┘ └──────────┘
```

## 转发与路由机制

系统采用**三层转发架构**：

### 第一层：Telegram → Chat API

Telegram 机器人（`telebot.py`）通过长轮询获取新消息。每条收到的文本或文件通过 **HTTP POST** 转发到 FastAPI 服务器的 `CHAT_API_URL`（默认 `http://127.0.0.1:8000/chat`）。

- `telebot.py:314` — 文本消息通过 `chat_with_api()` 转发
- `telebot.py:324-350` — 构造 payload `{"messages": [...], "chat_id": "..."}` 并 POST
- `telebot.py:353-378` — 图片/视觉消息同样使用 `/chat` 端点，内容为多模态格式
- `telebot.py:159-183` — 文件（PDF、DOCX、音频）先本地预处理（MarkItDown、FunASR），再将其文本转发至 `/chat`

### 第二层：Chat API → AI 模型 + 工具分发

`/chat` 端点（`api/chat.py`）委托给 `mcp_client/client.py:477-670` 中的 `MCPClientAPI.process_chat_completion()`。

**请求流程：**

1. 消息转换为 OpenAI 兼容格式，并自动生成包含可用工具列表的系统提示词（`client.py:302-475`）
2. **DECIDER 决策模型**（通过 `AsyncOpenAI`）接收对话 + 工具定义（`client.py:491-501`）
3. 如果模型发出 `tool_calls`，每个工具名按**命名空间前缀**解析：

```
"weather__get_weather_by_city"  →  server="weather"  tool="get_weather_by_city"
```

4. 工具被**路由到对应的 MCP 服务器**，通过 stdio 子进程调用（`client.py:260-282`）
5. 工具结果反馈到对话中；循环最多持续 **8 轮**（`client.py:487`）
6. 最终响应返回给机器人，由机器人发送至 Telegram

**关键路由逻辑：**

| 步骤 | 位置 | 机制 |
|------|------|------|
| 工具名解析 | `client.py:253-258` | `_parse_prefixed_tool_name()` 按 `__` 分割 |
| 服务器查找 | `client.py:260-282` | `call_tool()` 查找 `self.servers[server_name]` |
| 工具调用 | `client.py:281` | `server.session.call_tool(tool_name, arguments)` 通过 MCP stdio |
| 回退搜索 | `client.py:264-274` | 无前缀时，扫描所有服务器匹配工具名 |
| 错误传播 | `client.py:550-651` | 工具错误序列化为对话中的 `role: "tool"` 消息 |

### 第三层：MCP 服务器 → 子进程执行

每个 MCP 服务器以 **stdio 子进程** 方式运行（`client.py:181-190`），通过 [Model Context Protocol](https://modelcontextprotocol.io/) 经 stdin/stdout 通信：

```
mcp_client/config.json
  ├── weather       → uv run mcp_server/weather/main.py
  ├── home-assistant → uv run mcp_server/HA/main.py
  ├── query         → uv run mcp_server/query/main.py     (Neo4j 记忆查询)
  ├── opencode      → python3 mcp_server/opencode/main.py (shell/命令执行)
  ├── web-search    → npx -y mcp-search-server
  └── skills        → uv run mcp_server/skills/main.py    (专业化技能加载)
```

工具注册时自动添加**命名空间前缀**（`client.py:209-218`），防止不同服务器导出同名工具时发生冲突。

## 项目结构

```
lyric/
├── src/back/
│   ├── main.py                  # FastAPI 入口，路由定义，uvicorn 服务器
│   ├── telebot.py               # Telegram 机器人：长轮询、文件下载、消息转发
│   ├── init.py                  # 应用生命周期：启动初始化、关闭清理、记忆提取
│   ├── classes.py               # Pydantic 模型：ChatCompletionRequest、MemRequest 等
│   ├── global_var.py            # 全局状态单例（对话历史、MCP 客户端）
│   ├── extract.py               # XML 标签提取器：<emo>、<inf>、<mem>
│   ├── memorize.py              # Neo4j 知识图谱写入（SimpleKGPipeline）
│   ├── searchmem.py             # Neo4j 向量 + Cypher 检索（GraphRAG）
│   ├── sl.py                    # 短期记忆：JSON 对话文件加载/保存
│   ├── async_rwa.py             # 异步文件读写追加工具
│   ├── embedding_dimensions.py  # Ollama 嵌入维度检测
│   ├── .env.example             # 配置模板
│   ├── api/
│   │   ├── chat.py              # POST /chat — 主对话补全处理
│   │   ├── root.py              # GET / — 健康检查
│   │   ├── tool.py              # GET /v1/tools — 列出可用工具
│   │   ├── get_servers.py       # GET /v1/servers — 列出已连接服务器
│   │   └── createmem.py         # POST /createmem — 手动创建记忆条目
│   ├── mcp_client/
│   │   ├── client.py            # MCP 客户端：服务器连接、工具分发、对话循环
│   │   └── config.json          # MCP 服务器定义
│   └── mcp_server/
│       ├── weather/main.py      # 天气、时间、邮件发送工具
│       ├── HA/main.py           # Home Assistant 设备控制
│       ├── query/main.py        # Neo4j 知识图谱查询工具
│       ├── opencode/main.py     # Shell 命令执行器（opencode run）
│       ├── skills/main.py       # 技能加载器（列出/加载专业化指令）
│       └── terminal/terminal_server.py  # 沙箱终端执行器
├── skills/                      # 技能文件（专业化 Agent 指令）
│   ├── code-reviewer.md         # 代码审查指南
│   ├── debugging.md             # 系统化调试方法
│   ├── brainstorming.md         # 结构化头脑风暴
│   └── shell-expert.md          # Shell 命令专业知识
├── tests/
│   ├── test_telebot.py          # Telegram 机器人单元测试
│   ├── test_skills.py           # Skills MCP 服务器测试
│   └── test_memory_persistence.py # 记忆持久化逻辑测试
├── pyproject.toml               # Python 项目配置（uv/pip）
├── run.sh                       # 一键启动脚本
└── .gitignore
```

## 环境搭建

### 前置条件

- Python ≥ 3.12
- [uv](https://docs.astral.sh/uv/)（推荐）或 pip
- Neo4j 数据库（用于知识图谱记忆）
- Ollama 或 OpenAI 兼容 API（用于 AI 模型）
- Telegram Bot Token（从 [@BotFather](https://t.me/BotFather) 获取）
- Node.js（用于 web-search MCP 服务器）

### 安装

```bash
git clone <repo-url>
cd lyric
uv sync
```

### 配置

复制示例环境变量文件并填写你的值：

```bash
cp src/back/.env.example src/back/.env
```

关键环境变量：

| 变量 | 说明 |
|------|------|
| `DECIDER_BASE_URL` | 决策模型 API 地址 |
| `DECIDER_API_KEY` | 决策模型 API 密钥 |
| `DECIDER_MODEL_NAME` | 对话/决策模型名称（如 `qwen3-235b-a22b`） |
| `MEM_BASE_URL` / `MEM_MODEL_NAME` | 记忆提取模型 |
| `SEARCH_BASE_URL` / `SEARCH_MODEL_NAME` | 记忆搜索模型 |
| `EMBEDDER` | 嵌入模型名称（如 `Qwen3-Embedding:0.6B`） |
| `NEO4J_URI` | Neo4j 连接 URI（如 `bolt://localhost:7687`） |
| `NEO4J_USERNAME` / `NEO4J_PASSWORD` | Neo4j 凭证 |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot API 令牌 |
| `TELEGRAM_BASE_URL` | Telegram API 地址（默认 `https://api.telegram.org`；墙内使用代理域名） |
| `CHAT_API_URL` | 机器人发送对话请求的地址（默认 `http://127.0.0.1:8000/chat`） |
| `MAIN_PORT` | FastAPI 服务器端口（默认 `8000`） |
| `MEM_RETENTION_TIME` | 短期记忆文件保留天数（默认 `3`） |

### MCP 服务器配置

编辑 `src/back/mcp_client/config.json` 添加/移除 MCP 服务器：

```json
{
  "mcpServers": {
    "weather": {
      "command": "uv",
      "args": ["--directory", "./mcp_server/weather", "run", "main.py"]
    }
  }
}
```

每个服务器的工具会自动按 `<server_name>__<tool_name>` 格式添加命名空间前缀。

## 运行

### 快速启动

```bash
./run.sh [用户名] [mcp_config.json]
```

该脚本同时启动 FastAPI 服务器和 Telegram 机器人。username 参数将成为对话中机器人的主人名。

### 手动启动

启动 API 服务器：

```bash
python src/back/main.py <用户名> src/back/mcp_client/config.json
```

在另一个终端中启动 Telegram 机器人：

```bash
python src/back/telebot.py
```

### API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| `GET` | `/` | 健康检查 |
| `POST` | `/chat` | 主对话补全（机器人内部调用） |
| `GET` | `/v1/servers` | 列出已连接的 MCP 服务器 |
| `GET` | `/v1/tools` | 列出所有服务器的全部可用工具 |
| `POST` | `/createmem` | 手动创建记忆条目 |
| `GET` | `/doc` | API 文档占位 |

## 记忆系统

### 短期记忆

对话历史以 JSON 文件形式存储在 `memory/<用户名>/memory_plus/<日期>.json`。保留 `MEM_RETENTION_TIME` 天（默认 3 天）。由 `sl.py` 管理。

### 长期记忆（知识图谱）

定期将短期对话通过 `memorize.py` 提取至 Neo4j 知识图谱。提取过程使用专用的 **MEM 模型**，从对话中识别实体、特征、事件和情绪。

**持久化触发**: 自上次持久化以来累积的对话天数达到 `MEM_RETENTION_TIME`（默认 3 天）时触发。后台循环每 30 分钟在 5 AM（可配置时区）之后检查一次。兼容两种场景：
- **每日关机用户**: 启动时检查可捕获累积天数
- **24/7 服务器部署**: 后台循环无需重启即可检测足够天数

记忆检索使用**两种策略**（`searchmem.py`）：

1. **向量相似度** — 基于文本块索引的余弦相似度匹配
2. **GraphRAG** — LLM 生成 Cypher 查询 + AI 重排序（严格模式）

查询 MCP 服务器（`mcp_server/query/main.py`）将记忆搜索暴露为可供决策模型调用的工具。

## MCP 工具框架

### 可用工具服务器

| 服务器 | 工具 | 用途 |
|--------|------|------|
| `weather` | `get_weather_by_city`、`get_current_time`、`send_email` | 天气查询、时间查询、邮件发送 |
| `home-assistant` | 设备控制工具 | 智能家居自动化（灯光、开关等） |
| `query` | `query_graph` | Neo4j 知识图谱搜索 |
| `opencode` | `opencode_run` | Shell 命令和文件操作执行 |
| `web-search` | `web_search` | 互联网搜索 |
| `skills` | `list_skills`、`load_skill` | 列出和加载专业化 Agent 技能指令 |

### 添加新的 MCP 服务器

1. 在 `src/back/mcp_server/` 下创建新目录
2. 使用 `mcp` Python 库实现 MCP 服务器
3. 在 `src/back/mcp_client/config.json` 中添加服务器定义
4. 在 `.env` 中设置所需的环境变量
5. 重启 API 服务器

框架会自动发现工具并以命名空间前缀注册。决策模型通过系统提示词学习工具能力。

## 技能系统

技能系统允许 Agent 为不同任务领域加载专业化指令：

- **`list_skills`** — 列出所有可用技能及其名称和描述
- **`load_skill`** — 将特定技能的完整指令内容加载到对话上下文中

### 可用技能

| 技能 | 描述 |
|------|------|
| `code-reviewer` | 代码审查：检查 bug、风格、性能和安全问题 |
| `debugging` | 系统化调试方法 |
| `brainstorming` | 结构化功能设计和创意问题解决 |
| `shell-expert` | Shell 命令与系统管理最佳实践 |

### 添加新技能

1. 在 `src/back/skills/` 中创建 `.md` 文件，包含前置元数据 `description:` 和指令正文
2. 技能会被 `list_skills` 自动发现
3. 可通过 `SKILLS_DIR` 环境变量设置自定义技能目录

## 测试

```bash
uv run pytest tests/
```

## 许可证

[在此处注明许可证]
