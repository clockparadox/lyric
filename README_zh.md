# Lyric

基于 AI 的 Telegram 聊天机器人，具备知识图谱记忆和可扩展的 MCP 工具框架。机器人人设是一个电玩少女，名叫 Lyric —— 表达自然、随性、富有情感。

## 架构总览

```
                          ┌──────────────────────────┐
                          │      外部服务              │
                          │  ┌────────┐ ┌──────────┐ │
                          │  │ Neo4j  │ │  Ollama  │ │
                          │  │(图谱)  │ │(向量嵌入) │ │
                          │  └────────┘ └──────────┘ │
                          │  ┌────────────────────┐  │
                          │  │   AI 模型服务器     │  │
                          │  │ (OpenAI 兼容 API)  │  │
                          │  └────────────────────┘  │
                          │  ┌──────────┐            │
                          │  │Home Asst.│ (可选)     │
                          │  └──────────┘            │
                          └──────────────────────────┘
                                     ▲
                                     │ HTTP/bolt
                                     │
 Telegram 用户 ─► Telegram API ─► 你的服务器
       │          (或代理)          │
       │                           ▼
       │   长轮询           ┌───────────────┐   HTTP POST   ┌──────────────┐
       └──────────────────►│  telebot.py   │ ──────────────►│ main.py:8000 │
                           │  (机器人循环)  │                │  (FastAPI)   │
                           └───────────────┘               └──────┬───────┘
                                                                 │ /chat
                                                                 ▼
                                                      ┌─────────────────────┐
                                                      │  MCPClientAPI        │
                                                      │  (工具分发)           │
                                                      └─────────┬───────────┘
                                                                │
                                          ┌─────────────────────┼─────────────────────┐
                                          ▼                     ▼                     ▼
                                ┌──────────────┐      ┌──────────────┐      ┌──────────────┐
                                │ DECIDER     │      │  Neo4j       │      │  MCP 服务器   │
                                │ 决策模型     │      │  GraphRAG    │      │  (子进程)     │
                                └──────────────┘      └──────────────┘      └──────────────┘
```

## 远端服务器要求

### 需要部署的服务

| 服务 | 角色 | 连接方式 | 必需 |
|------|------|----------|------|
| **AI 模型 API** | 对话、记忆提取、记忆搜索 | HTTP (OpenAI 兼容 `/v1/chat/completions`) | 是 — 三个模型：DECIDER、MEM、SEARCH |
| **Neo4j 5.x** | 知识图谱存储 + 向量索引 | Bolt (`neo4j://` 或 `bolt://`) | 是 — 需要 APOC 插件 |
| **Ollama** | 文本向量嵌入 | HTTP (默认 `http://localhost:11434`) | 是 — 仅需嵌入模型 |
| **Home Assistant** | 智能家居设备控制 | HTTP REST API | 可选 — 需要长期访问令牌 |
| **Telegram API 代理** | 防墙访问 Telegram API | HTTP 反向代理 | 可选 — 墙内部署时需要 |
| **OpenCode CLI** | 通过 AI 执行 Shell 命令 | 本地 CLI (`opencode run`) | 是 — 需安装在机器人服务器上 |
| **高德天气 API** | 天气查询 | HTTP REST API | 可选 — 天气工具需要 |
| **Node.js + npm** | 网络搜索 MCP 服务器 | 本地 npx | 可选 — 搜索工具需要 |

### 远端服务详细配置

#### 1. AI 模型服务器（OpenAI 兼容 API）

需要为三个不同角色提供模型服务，可以使用同一端点：
- **DECIDER**：主对话模型，需支持工具调用。接收系统提示词、用户消息和工具定义。
- **MEM**：记忆提取模型。接收原始对话文本，输出知识图谱实体和关系（需要 JSON 模式）。
- **SEARCH**：记忆搜索模型。生成 Cypher 查询并对检索结果重新排序。

配置：
```env
DECIDER_BASE_URL=http://your-model-server:8080/v1
MEM_BASE_URL=http://your-model-server:8080/v1
SEARCH_BASE_URL=http://your-model-server:8080/v1
DECIDER_API_KEY=sk-xxx
MEM_API_KEY=sk-xxx
SEARCH_API_KEY=sk-xxx
DECIDER_MODEL_NAME=qwen3-235b-a22b
MEM_MODEL_NAME=qwen3-235b-a22b
SEARCH_MODEL_NAME=qwen3-235b-a22b
```

DECIDER 模型**必须支持**：
- 工具调用（chat completions 的 `tools` 参数）
- 聊天模板参数 `enable_thinking: false`

MEM 模型**必须支持**：
- JSON 响应格式（`response_format: {type: "json_object"}`）
- 大上下文窗口（建议 20K+ token）

#### 2. Neo4j 数据库

**安装：**
1. 安装 Neo4j 5.x（Community 或 Enterprise）
2. 安装 **APOC** 插件：
   ```bash
   wget https://github.com/neo4j/apoc/releases/download/5.14.0/apoc-5.14.0-all.jar
   cp apoc-5.14.0-all.jar /path/to/neo4j/plugins/
   ```
3. 重启 Neo4j

**Neo4j 运行后创建向量索引：**
```cypher
CREATE VECTOR INDEX chunks IF NOT EXISTS
FOR (n:Chunk) ON (n.embedding)
OPTIONS {indexConfig: {
  `vector.dimensions`: 4096,
  `vector.similarity_function`: 'cosine'
}}
```

**验证嵌入维度**（Ollama 设置完成后运行）：
```bash
python src/back/embedding_dimensions.py
```

配置：
```env
NEO4J_URI=neo4j://your-neo4j-host:7687
NEO4J_USERNAME=neo4j
NEO4J_PASSWORD=your-password
```

#### 3. Ollama（嵌入服务器）

```bash
ollama pull Qwen3-Embedding:0.6B
```

Ollama 必须能从机器人服务器访问。默认连接到 `http://localhost:11434`。

配置：
```env
EMBEDDER=Qwen3-Embedding:0.6B
```

#### 4. Home Assistant（可选）

1. 在 Home Assistant 中生成长期访问令牌：个人资料 → 安全 → 长期访问令牌
2. 记录 HA 实例 URL

配置：
```env
HA_URL=http://your-ha-instance:8123
HA_TOKEN=eyJhbGciOi...
```

#### 5. Telegram API 代理（墙内部署时需要）

在墙外服务器上部署 nginx 反向代理：

```nginx
server {
    server_name your-proxy-domain.com;
    listen 443 ssl;
    # ... SSL 证书配置 ...

    location /bot {
        proxy_pass https://api.telegram.org;
        proxy_set_header Host api.telegram.org;
        proxy_ssl_server_name on;
        proxy_connect_timeout 60s;
        proxy_send_timeout 120s;
        proxy_read_timeout 120s;
        client_max_body_size 50M;
    }
}
```

配置：
```env
TELEGRAM_BASE_URL=https://your-proxy-domain.com
```

#### 6. OpenCode CLI

必须在机器人服务器上安装：
```bash
npm install -g @anthropic-ai/opencode
```

配置：
```env
OPENCODE_MODEL_NAME=q36
```

#### 7. QQ 机器人（官方 API，无封号风险）

面向无法使用 Telegram 的国内用户。使用 QQ 开放平台官方 API，通过 `botpy` SDK 实现。

**设置步骤：**
1. 在 [https://q.qq.com](https://q.qq.com)（QQ开放平台）创建机器人
2. 进入开发者设置 → 获取 **AppID**（机器人ID）和 **AppSecret**（凭证）
3. 沙箱模式（`QQ_SANDBOX=true`）下，将自己添加为测试者。仅测试者可互动。
4. 公开使用需提交审核，设置 `QQ_SANDBOX=false`

**互动模式：**
| 模式 | 使用方式 | 对话 ID 前缀 |
|------|---------|-------------|
| C2C（私聊） | 直接向机器人发消息 | `qq_c2c_{openid}` |
| 群聊 | 将机器人加入群聊，@提及 | `qq_group_{group_id}` |
| 频道 | 在频道中 @提及机器人 | `qq_guild_{channel}` |
| 频道私信 | 频道内私信机器人 | `qq_dm_{guild}` |

**频率限制**（QQ 官方机器人限制）：
- 被动回复（回复用户消息）：每用户每分钟 3 条
- 主动消息（机器人主动发送）：需用户同意接收

配置：
```env
QQ_BOT_APP_ID=102xxxxxx
QQ_BOT_SECRET=your-app-secret
QQ_SANDBOX=true
```

#### 8. OneBot v11（个人 QQ 账号 — 最大隐私保护）

⚠️ **风险提示**：使用个人 QQ 账号进行自动化违反 QQ 服务条款。可能会被限制或封号，尤其是高频发消息时。已内置保护措施：默认群聊仅回复 @提及、限制回复频率、不主动发消息。使用需自行承担风险。

**为什么选择 OneBot？隐私对比：**

| 方面 | 官方 QQ Bot API | OneBot（个人账号） |
|------|----------------|-------------------|
| 消息路由 | 经过 QQ 机器人服务器 | QQ 标准加密协议 |
| 谁能看到消息 | 腾讯（机器人平台） | 仅你自己（本地解密） |
| 封号风险 | 无（官方） | 有（违反 ToS） |
| 部署难度 | 简单（在线创建） | 中等（安装插件） |
| 群消息获取 | 仅 @提及 | 所有消息（可配置） |

**架构：**
```
QQ 服务器 ←→ QQ 客户端（NapCatQQ 插件）←→ onebot.py → Lyric Chat API
   ↑              ↑                               ↑
 加密传输    本地对消息解密                      本地处理
 QQ 协议    通过本地 WS                       通过本地 HTTP
```

**设置步骤：**
1. 安装 OneBot v11 兼容的 QQ 客户端插件：
   - [NapCatQQ](https://github.com/NapNeko/NapCatQQ)（推荐，持续维护）
   - [LLOneBot](https://github.com/LLOneBot/LLOneBot)
2. 配置插件：
   - 启用反向 WebSocket 服务
   - 地址：`127.0.0.1`，端口：`3001`
   - 设置 access token
3. 通过客户端登录 QQ
4. 配置 `.env`：
```env
ONEBOT_WS_URL=ws://127.0.0.1:3001
ONEBOT_ACCESS_TOKEN=your-token
ONEBOT_BOT_QQ=          # 自动检测
ONEBOT_GROUP_ONLY_AT=true   # 安全：群聊仅回复 @提及
ONEBOT_RATE_LIMIT=0.5       # 每次回复间隔秒数
```

**内置安全功能：**
- `ONEBOT_GROUP_ONLY_AT=true` — 群聊中仅在被 @提及 时才回复
- 每个对话独立限制频率（`ONEBOT_RATE_LIMIT`）— 防止连续发消息
- 从不主动向用户或群发送消息
- 所有聊天内容仅保存在本地，完全在你的机器上处理

**启动：**
```bash
uv run python src/back/onebot.py
# 或通过 run.sh：
./run.sh lyric --onebot
```

### 7. 提示词注入检测模型（强烈推荐）

使用 [ProtectAI 的 DeBERTa-v3 提示词注入检测器](https://huggingface.co/protectai/deberta-v3-base-prompt-injection-v2) — 99.93% F1，527k+ 下载量，行业标准。未安装时自动回退到正则匹配。

**下载：**

```bash
# 从 HuggingFace 下载（需翻墙）：
pip install huggingface_hub
python3 -c "
from huggingface_hub import snapshot_download
snapshot_download(
    'protectai/deberta-v3-base-prompt-injection-v2',
    local_dir='src/back/models/blocker/model/',
    ignore_patterns=['*.msgpack','*.h5','*.ot','onnx/*'],
)
"

# 国内使用 hf-mirror 镜像：
mkdir -p src/back/models/blocker/model
cd src/back/models/blocker/model
curl -o config.json          https://hf-mirror.com/protectai/deberta-v3-base-prompt-injection-v2/resolve/main/config.json
curl -o model.safetensors    https://hf-mirror.com/protectai/deberta-v3-base-prompt-injection-v2/resolve/main/model.safetensors
curl -o tokenizer.json       https://hf-mirror.com/protectai/deberta-v3-base-prompt-injection-v2/resolve/main/tokenizer.json
curl -o tokenizer_config.json https://hf-mirror.com/protectai/deberta-v3-base-prompt-injection-v2/resolve/main/tokenizer_config.json
curl -o special_tokens_map.json https://hf-mirror.com/protectai/deberta-v3-base-prompt-injection-v2/resolve/main/special_tokens_map.json
curl -o added_tokens.json    https://hf-mirror.com/protectai/deberta-v3-base-prompt-injection-v2/resolve/main/added_tokens.json
```

**文件位置：**

```
src/back/models/blocker/model/
├── added_tokens.json
├── config.json
├── model.safetensors       (~704 MB)
├── special_tokens_map.json
├── tokenizer.json
└── tokenizer_config.json
```

启动时自动检测，文件缺失则自动回退到正则匹配。

## 转发与路由机制

系统采用**三层转发架构**：

### 第一层：Telegram → Chat API

Telegram 机器人（`telebot.py`）通过长轮询获取新消息。每条收到的文本或文件通过 **HTTP POST** 转发到 FastAPI 服务器的 `CHAT_API_URL`（默认 `http://127.0.0.1:8000/chat`）。

- `telebot.py:371-397` — 文本消息通过 `chat_with_api()` 转发
- `telebot.py:400-425` — 图片使用 `vision_with_api()` 并 base64 编码多模态内容
- `telebot.py:206-230` — 文件本地预处理：
  - 文档 → MarkItDown（文本提取）
  - 音频 → FunASR（`paraformer-zh` 语音转文字）
  - 照片 → base64 编码供视觉模型使用

### 第二层：Chat API → AI 模型 + 工具分发

`/chat` 端点（`api/chat.py`）委托给 `mcp_client/client.py:474-700` 中的 `MCPClientAPI.process_chat_completion()`。

**请求流程：**

1. 消息转换为 OpenAI 兼容格式，并自动生成包含可用工具列表的系统提示词（`client.py:298-471`）
2. **DECIDER 决策模型**（通过 `AsyncOpenAI`）接收对话 + 工具定义（`client.py:488-498`）
3. 如果模型发出 `tool_calls`，每个工具名按**命名空间前缀**解析：

```
"weather__get_weather_by_city"  →  server="weather"  tool="get_weather_by_city"
```

4. 工具被**路由到对应的 MCP 服务器**，通过 stdio 子进程调用（`client.py:259-281`）
5. 工具结果反馈到对话中；循环最多持续 **8 轮**（`client.py:484`）
6. 最终响应被处理：提取 `<emo>`、`<inf>` 标签；内容保存到短期记忆；响应返回给机器人

**关键路由逻辑：**

| 步骤 | 位置 | 机制 |
|------|------|------|
| 工具名解析 | `client.py:252-257` | `_parse_prefixed_tool_name()` 按 `__` 分割 |
| 服务器查找 | `client.py:259-281` | `call_tool()` 查找 `self.servers[server_name]` |
| 工具调用 | `client.py:280` | `server.session.call_tool(tool_name, arguments)` 通过 MCP stdio |
| 回退搜索 | `client.py:263-274` | 无前缀时，扫描所有服务器匹配工具名 |
| 错误传播 | `client.py:549-648` | 工具错误序列化为对话中的 `role: "tool"` 消息 |

### 第三层：MCP 服务器 → 子进程执行

每个 MCP 服务器以 **stdio 子进程** 方式运行（`client.py:181-190`），通过 [Model Context Protocol](https://modelcontextprotocol.io/) 经 stdin/stdout 通信：

```
mcp_client/config.json
  ├── weather       → uv run mcp_server/weather/main.py
  ├── home-assistant → uv run mcp_server/HA/main.py
  ├── query         → uv run mcp_server/query/main.py     (Neo4j 记忆查询)
  ├── opencode      → python3 mcp_server/opencode/main.py (shell/命令执行)
  ├── web-search    → npx -y mcp-search-server
  ├── skills        → uv run mcp_server/skills/main.py    (专业化技能加载)
  └── terminal      → python3 mcp_server/terminal/terminal_server.py (沙箱终端)
```

工具注册时自动添加**命名空间前缀**（`client.py:208-217`），防止不同服务器导出同名工具时发生冲突。

## 项目结构

```
lyric/
├── src/back/
│   ├── main.py                  # FastAPI 入口，路由定义，uvicorn 服务器
│   ├── telebot.py               # Telegram 机器人：长轮询、文件下载、消息转发
│   ├── qqbot.py                 # QQ 机器人：WebSocket via botpy SDK，支持 C2C + 群聊 + 频道
│   ├── onebot.py                # OneBot v11：个人 QQ 账号，本地隐私保护
│   ├── init.py                  # 应用生命周期：启动初始化、关闭清理、记忆持久化循环
│   ├── classes.py               # Pydantic 模型：ChatCompletionRequest、MemRequest 等
│   ├── global_var.py            # 全局状态单例（对话历史、MCP 客户端）
│   ├── extract.py               # XML 标签提取器：<emo>、<inf>、<mem>
│   ├── memorize.py              # Neo4j 知识图谱写入（SimpleKGPipeline）
│   ├── searchmem.py             # Neo4j 向量 + Cypher 检索（GraphRAG）
│   ├── sl.py                    # 短期记忆：JSON 对话文件加载/保存
│   ├── async_rwa.py             # 异步文件读写追加工具
│   ├── embedding_dimensions.py  # Ollama 嵌入维度检测
│   ├── tmp.py                   # 一次性工具：合并 Neo4j 中 Lyric/lyric 节点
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
│   ├── mcp_server/
│   │   ├── weather/main.py      # 天气、时间、邮件发送工具
│   │   ├── HA/main.py           # Home Assistant 设备控制
│   │   ├── query/main.py        # Neo4j 知识图谱查询工具
│   │   ├── opencode/main.py     # Shell 命令执行器（opencode run）
│   │   ├── skills/main.py       # 技能加载器（列出/加载专业化指令）
│   │   └── terminal/terminal_server.py  # 沙箱终端执行器
│   └── skills/
│       ├── code-reviewer.md     # 代码审查指南
│       ├── debugging.md         # 系统化调试方法
│       ├── brainstorming.md     # 结构化头脑风暴
│       └── shell-expert.md      # Shell 命令专业知识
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
- Node.js（用于 web-search MCP 服务器）
- 上述[远端服务器要求](#远端服务器要求)中列出的外部服务

### 安装

```bash
git clone <repo-url>
cd lyric
uv sync
npm install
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
| `MEM_API_KEY` | 记忆模型 API 密钥 |
| `SEARCH_BASE_URL` / `SEARCH_MODEL_NAME` | 记忆搜索模型 |
| `SEARCH_API_KEY` | 搜索模型 API 密钥 |
| `EMBEDDER` | 嵌入模型名称（如 `Qwen3-Embedding:0.6B`） |
| `NEO4J_URI` | Neo4j 连接 URI（如 `neo4j://localhost:7687`） |
| `NEO4J_USERNAME` / `NEO4J_PASSWORD` | Neo4j 凭证 |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot API 令牌 |
| `TELEGRAM_BASE_URL` | Telegram API 地址（默认 `https://api.telegram.org`；墙内使用代理域名） |
| `CHAT_API_URL` | 机器人发送对话请求的地址（默认 `http://127.0.0.1:8000/chat`） |
| `MAIN_PORT` | FastAPI 服务器端口（默认 `8000`） |
| `MEM_RETENTION_TIME` | 短期记忆文件保留天数（默认 `3`） |
| `USERNAME` | 对话中用户显示名称 |
| `ASSISTANT_NAME` | 机器人显示名称（默认 `lyric`） |
| `amap_api` | 高德天气 API 密钥 |
| `HA_URL` / `HA_TOKEN` | Home Assistant URL 和长期令牌 |
| `mail_account` / `mail_api` | QQ 邮箱账号和 SMTP 授权码 |
| `OPENCODE_MODEL_NAME` | 传递给 opencode CLI 的模型名称 |
| `TERMINAL_ALLOWED_DIR` | 终端 MCP 服务器的文件系统沙箱路径 |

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
# 仅 Telegram 机器人
./run.sh [用户名] [mcp_config.json]

# Telegram + QQ 机器人（官方）
./run.sh [用户名] [mcp_config.json] --qq

# Telegram + OneBot（个人 QQ 账号）
./run.sh [用户名] [mcp_config.json] --onebot
```

该脚本同时启动 FastAPI 服务器、Telegram 机器人，可选启动 QQ 前端。username 参数将成为对话中机器人的主人名。

### 手动启动

启动 API 服务器：

```bash
uv run python src/back/main.py <用户名> src/back/mcp_client/config.json
```

在不同终端中分别启动前端机器人：

```bash
# Telegram 机器人
uv run python src/back/telebot.py

# QQ 机器人（国内用户，官方 API）
uv run python src/back/qqbot.py

# OneBot（个人 QQ 账号，最大隐私保护）
uv run python src/back/onebot.py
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

每条消息存储为 `{"role": "...", "content": "..."}` — 与 OpenAI API 调用相同的格式，便于直接拼接到对话上下文中。

### 长期记忆（知识图谱）

定期将短期对话通过 `memorize.py` 提取至 Neo4j 知识图谱。提取过程使用专用的 **MEM 模型**，从对话中识别实体、特征、事件和情绪。

**持久化触发**：自上次持久化以来累积的对话天数达到 `MEM_RETENTION_TIME`（默认 3 天）时触发。后台循环每 30 分钟在 5 AM 之后检查一次。兼容两种场景：
- **每日关机用户**：启动时检查可捕获累积天数
- **24/7 服务器部署**：后台循环无需重启即可检测足够天数

记忆检索使用**两种策略**（`searchmem.py`）：

1. **向量相似度** — `Searchmem`（`searchmem.py:11-66`）：通过 `VectorCypherRetriever` 对 `Chunk` 文本嵌入索引进行余弦相似度匹配
2. **GraphRAG** — `Searchmemstrict`（`searchmem.py:67-134`）：`VectorCypherRetriever` + LLM 重排序，通过 `GraphRAG` 管道将检索到的子图合成为自然语言答案

查询 MCP 服务器（`mcp_server/query/main.py`）将记忆搜索暴露为可供决策模型调用的工具。

## MCP 工具框架

### 可用工具服务器

| 服务器 | 工具 | 用途 |
|--------|------|------|
| `weather` | `get_weather_by_city`、`get_current_time`、`send_qq_email` | 天气查询、时间查询、邮件发送 |
| `home-assistant` | `ha_get_device_states`、`ha_control_device` | 智能家居自动化（灯光、开关、空调等） |
| `query` | `query_graph` | Neo4j 知识图谱自然语言搜索 |
| `opencode` | `opencode_run` | 通过 opencode CLI 执行 Shell 命令和文件操作 |
| `terminal` | `execute_command` | 带安全过滤和后台执行的沙箱终端 |
| `web-search` | `web_search` | 互联网搜索 |
| `skills` | `list_skills`、`load_skill` | 列出和加载专业化 Agent 技能指令 |

### 添加新的 MCP 服务器

1. 在 `src/back/mcp_server/` 下创建新目录
2. 使用 `mcp` Python 库实现 MCP 服务器（stdio 传输）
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

## 完整请求生命周期

```
1. 用户在 Telegram 中发送消息
2. telebot.py 通过长轮询接收 (getUpdates)
3. telebot.py POST 到 main.py:8000/chat
4. chat.py 将用户消息追加到对话历史
5. chat.py 调用 MCPClientAPI.process_chat_completion()
6. MCP 客户端将对话 + 工具定义发送给 DECIDER 模型
7. 如果模型返回 tool_calls:
   a. 解析工具名前缀 → 路由到正确的 MCP 服务器
   b. 通过 stdio 子进程调用工具
   c. 将工具结果追加到对话
   d. 循环回到第 6 步（最多 8 次迭代）
8. 模型返回最终文本响应
9. chat.py 从响应中提取 <emo> 和 <inf> XML 标签
10. chat.py 将对话保存到今日短期记忆文件
11. chat.py 将清理后的响应返回给 telebot.py
12. telebot.py 发送响应给 Telegram 用户
13. 后台循环：每 30 分钟，如果积累天数足够，持久化到 Neo4j
```

## 墙内部署注意事项

在墙内运行机器人时：

1. **Telegram API 被封锁** — 使用 `TELEGRAM_BASE_URL` 指向代理服务器
2. **长轮询超时** — `POLLING_TIMEOUT`（默认 30s）防止长 TCP 连接被检测
3. **SSL 验证** — 可关闭 `TELEGRAM_SSL_VERIFY`（使用自签名证书时，不推荐生产环境）

## 测试

```bash
uv run pytest tests/
```

## 许可证

MIT
