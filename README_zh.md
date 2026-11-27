# Lyric

一个住在你聊天软件里的个人智能体。它记得你，会用工具，在 Telegram 和 QQ 上和你说话。


## 它能做什么

- **住在你已经在用的聊天工具里。** Telegram 机器人、QQ 官方机器人、OneBot v11（个人 QQ 账号）。同一个智能体，同一份记忆，前端随便换。
- **记得你。** 对话会被提炼进 Neo4j 知识图谱——性格特质、事件、偏好、情绪状态——检索时走向量相似度和 GraphRAG 重排两条路。
- **会用工具。** 天气、智能家居控制、联网搜索、沙箱终端、图谱查询、技能加载，全部是 MCP server，可以自己加。
- **会主动找你说话。** 空闲超过设定窗口后它会自己开启对话，活跃时段可配置。
- **看得懂你发的东西。** PDF 和 DOCX 走 MarkItDown，语音走 FunASR，图片走本地 Qwen3-VL。
- **回复不只是文字。** 回复里的情绪标签可以触发表情包，以及"正在回忆"之类的状态提示。

## 快速开始

```bash
uv sync && npm install
cp src/back/.env.example src/back/.env   # 填模型端点和 Neo4j 连接信息
./start.sh                               # API 服务 + Telegram + OneBot
```

需要三个服务先跑起来：一个 OpenAI 兼容的模型端点、带 APOC 插件的 Neo4j 5.x、以及做向量嵌入的 Ollama。完整部署流程，包括大陆访问 Telegram 的中转配置，在 [src/back/DeploymentDocument.md](src/back/DeploymentDocument.md)。

面板地址 `http://localhost:8000/dashboard`。

## 架构

```
 Telegram / QQ / OneBot
        │  长轮询、WebSocket
        ▼
   telebot.py · qqbot.py · onebot.py      文件预处理：MarkItDown、FunASR、视觉
        │  POST /chat
        ▼
   FastAPI (main.py:8000)
        │
        ▼
   MCPClientAPI  ──────────────►  DECIDER 模型  （对话 + 工具调用）
        │
        ├─ 工具调用 ──► MCP server（stdio 子进程），按名字前缀路由
        │
        ├─ 回忆 ──────► Neo4j  （向量索引 + GraphRAG，由 SEARCH 模型驱动）
        │
        └─ 沉淀 ──────► Neo4j  （由 MEM 模型驱动，后台循环）
```

一次请求的完整链路：

1. 前端收到消息，POST 到 `/chat`。
2. 从短期记忆载入对话，连同工具列表一起发给 DECIDER 模型。
3. 模型返回 `tool_calls` 时，按 `__` 切分工具名，路由到对应的 MCP server。
4. 工具结果回填对话，继续推理，最多循环 8 轮。
5. 最终回复剥掉 `<emo>` / `<inf>` 标签，写入短期记忆，返回给前端。
6. 另有一个后台循环，把攒下来的对话沉淀进知识图谱。

## 设计上的几个选择

**三个模型角色，不是一个。** DECIDER 负责对话和工具调用，MEM 以 JSON mode 从原始对话里抽实体和关系，SEARCH 负责写 Cypher 并重排检索结果。拆开之后，记忆这种脏活可以跑小模型，推理这种要紧活跑大模型。三个角色也可以指向同一个端点。

**工具按 server 名做命名空间。** `weather` 下的 `get_weather` 注册出来是 `weather__get_weather_by_city`，多个 server 导出同名工具也不会撞。路由就是一次字符串切分。简单，而且够用——直到工具名字语义上开始接近，见下面的局限。

**记忆分两层，中间有一道显式的沉淀工序。** 短期是按天存的 JSON 文件，格式和 OpenAI 的消息格式一致，可以直接拼进上下文。长期是 Neo4j 图谱。沉淀由累计对话天数触发（`MEM_RETENTION_TIME`，默认 3 天），每 30 分钟检查一次，凌晨五点之前不触发。这样每天重启一次的人和 7×24 挂着的服务都能正常沉淀。

**检索走两条路。** 一条是在 `Chunk` 嵌入索引上做余弦相似度；另一条是 GraphRAG，让 SEARCH 模型基于取回的子图合成一个自然语言答案。智能体通过 `query` 这个 MCP server 调它们。

**技能是指令，不是代码。** `list_skills` 和 `load_skill` 让智能体按需把某个领域的操作手册（代码审查、调试、shell 实践）拉进上下文。加一个技能就是往 `src/back/skills/` 丢一个 `.md` 文件。

**安全是分层的，而且会优雅降级。** 管理员白名单限制危险工具。提示注入检测在权重文件存在时用 DeBERTa 分类器，不存在时自动退回正则规则。终端工具被限制在 `TERMINAL_ALLOWED_DIR` 里。

## 配置

全部走环境变量，完整带注释的清单见 [src/back/.env.example](src/back/.env.example)。

| 分组 | 变量 |
|---|---|
| 模型角色 | `DECIDER_*`、`MEM_*`、`SEARCH_*`（端点、密钥、模型名）、`OPENCODE_MODEL_NAME` |
| 向量嵌入 | `EMBEDDER` |
| 知识图谱 | `NEO4J_URI`、`NEO4J_USERNAME`、`NEO4J_PASSWORD` |
| 记忆 | `MEM_RETENTION_TIME`（天，默认 3） |
| 前端 | `TELEGRAM_BOT_TOKEN`、`TELEGRAM_BASE_URL`、`QQ_BOT_APP_ID`、`QQ_BOT_SECRET`、`QQ_SANDBOX`、`ONEBOT_WS_URL`、`ONEBOT_ACCESS_TOKEN` |
| 视觉 | `MODEL_VISION`、`VISION_MODEL_NAME`、`VISION_LOAD_IN_4BIT`（4 位量化约 2 GB，fp16 约 6 GB）、`VISION_MAX_TOKENS` |
| 主动对话 | `PROACTIVE_ENABLE`、`PROACTIVE_START`、`PROACTIVE_END`、`PROACTIVE_MIN_INTERVAL`、`PROACTIVE_MAX_INTERVAL` |
| 安全 | `ADMIN_USERS`、`TERMINAL_ALLOWED_DIR`、`ONEBOT_GROUP_ONLY_AT`、`ONEBOT_RATE_LIMIT` |
| 表现 | `STICKER_ENABLE`、`STATUS_NOTIFY`、`VOICE` |

MCP server 在 [src/back/mcp_client/config.json](src/back/mcp_client/config.json) 里声明。加一个的方法：在 `src/back/mcp_server/` 下写一个 stdio MCP server，往那个文件里加一条，重启。

## 目录结构

```
src/back/
  main.py            FastAPI 入口、路由、面板挂载
  telebot.py         Telegram 前端
  qqbot.py           QQ 官方机器人前端
  onebot.py          OneBot v11 前端，表情包、状态提示
  proactive.py       空闲触发的主动对话
  security.py        管理员白名单、注入检测、消息清洗
  vision.py          本地 Qwen3-VL 推理
  memorize.py        对话 → Neo4j 图谱
  searchmem.py       向量 + GraphRAG 检索
  sl.py              短期记忆文件
  init.py            生命周期、沉淀循环
  api/               路由处理
  mcp_client/        MCP 客户端、工具分发、对话循环
  mcp_server/        weather、HA、query、opencode、skills、terminal
  skills/            markdown 操作手册
  models/blocker/    DeBERTa 注入分类器
tests/               记忆沉淀、技能、telebot
```

## 没解决的部分

这些是我目前没做对的，也是最值得继续做的部分。

- **记忆沉淀是个启发式。** 每攒够三天就写进图谱，这是拍脑袋定的。真正要紧的是什么时候写、写到什么粒度，这个决定直接控制后面能召回什么。现在没有一套有依据的策略。
- **工具一多，路由就开始退化。** 前缀路由是精确字符串匹配，两个工具描述接近时模型会选错 server。现在只能靠手改工具描述硬调。
- **八轮上限是硬编码的。** 长任务在循环里某处失败，我没有量化过失败集中在哪一步。
- **注入检测是外挂的。** 在输入边界放分类器，覆盖不到藏在工具返回结果里的间接注入，而那才是一个有 shell 权限的智能体真正面对的威胁面。
- **单用户单进程。** 对话状态是全局单例。它是个人智能体，不是服务。

## 测试

```bash
uv run pytest tests/
```

## 许可

MIT
