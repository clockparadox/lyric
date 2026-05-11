# Lyric

AI-powered Telegram chatbot with knowledge graph memory and extensible MCP tool framework. The bot persona is an electric-gaming girl named Lyric — expressive, casual, and emotionally present.

## Architecture Overview

```
 Telegram User
      │
      ▼  long-polling (getUpdates)
┌─────────────┐    HTTP POST     ┌───────────────┐
│  telebot.py  │ ───────────────►│  main.py:8000  │
│  (bot loop)  │                 │  (FastAPI)     │
└─────────────┘                 └───────┬───────┘
                                        │ /chat
                                        ▼
                              ┌─────────────────────┐
                              │  MCPClientAPI        │
                              │  (tool dispatch)     │
                              └─────────┬───────────┘
                                        │
                          ┌─────────────┼─────────────┐
                          ▼             ▼             ▼
                    ┌──────────┐ ┌──────────┐ ┌──────────┐
                    │ DECIDER  │ │  Neo4j   │ │   MCP    │
                    │  Model   │ │  Graph   │ │ Servers  │
                    └──────────┘ └──────────┘ └──────────┘
```

## Forwarding & Routing

The system has a **three-layer forwarding architecture**:

### Layer 1: Telegram → Chat API

The Telegram bot (`telebot.py`) long-polls the Telegram API for new messages. Each incoming text or file is forwarded via **HTTP POST** to the FastAPI server at `CHAT_API_URL` (default `http://127.0.0.1:8000/chat`).

- `telebot.py:314` — text messages forwarded via `chat_with_api()`
- `telebot.py:324-350` — constructs payload `{"messages": [...], "chat_id": "..."}` and POSTs
- `telebot.py:353-378` — image/vision messages use the same `/chat` endpoint with multi-modal content
- `telebot.py:159-183` — files (PDF, DOCX, audio) are pre-processed locally (MarkItDown, FunASR) and their text forwarded to `/chat`

### Layer 2: Chat API → AI Model + Tool Dispatch

The `/chat` endpoint (`api/chat.py`) delegates to `MCPClientAPI.process_chat_completion()` in `mcp_client/client.py:477-670`.

**Request flow:**

1. Messages are converted to OpenAI-compatible format, including an auto-generated system prompt listing available tools (`client.py:302-475`)
2. The **DECIDER model** (via `AsyncOpenAI`) receives the conversation + tool definitions (`client.py:491-501`)
3. If the model emits `tool_calls`, each tool name is parsed by **namespace prefix**:

```
"weather__get_weather_by_city"  →  server="weather"  tool="get_weather_by_city"
```

4. The tool is **routed to the matching MCP server** via stdio subprocess call (`client.py:260-282`)
5. Tool results are fed back into the conversation; the loop continues up to **8 iterations** (`client.py:487`)
6. Final response is returned to the bot, which sends it to Telegram

**Key routing logic:**

| Step | Location | Mechanism |
|------|----------|-----------|
| Tool name parsing | `client.py:253-258` | `_parse_prefixed_tool_name()` splits on `__` |
| Server lookup | `client.py:260-282` | `call_tool()` looks up `self.servers[server_name]` |
| Tool invocation | `client.py:281` | `server.session.call_tool(tool_name, arguments)` via MCP stdio |
| Fallback search | `client.py:264-274` | If no prefix, scans all servers for matching tool name |
| Error propagation | `client.py:550-651` | Tool errors serialized as `role: "tool"` messages in conversation |

### Layer 3: MCP Server → Subprocess Execution

Each MCP server runs as a **stdlib subprocess** (`client.py:181-190`), communicating via the [Model Context Protocol](https://modelcontextprotocol.io/) over stdin/stdout:

```
mcp_client/config.json
  ├── weather       → uv run mcp_server/weather/main.py
  ├── home-assistant → uv run mcp_server/HA/main.py
  ├── query         → uv run mcp_server/query/main.py     (Neo4j memory query)
  ├── opencode      → python3 mcp_server/opencode/main.py (shell/cmd executor)
  ├── web-search    → npx -y mcp-search-server
  └── skills        → uv run mcp_server/skills/main.py    (specialized skill loader)
```

Tools are **namespace-prefixed** on registration (`client.py:209-218`) to avoid collisions when multiple servers export identically named tools.

## Project Structure

```
lyric/
├── src/back/
│   ├── main.py                  # FastAPI entry point, route definitions, uvicorn server
│   ├── telebot.py               # Telegram bot: long-polling, file download, message dispatch
│   ├── init.py                  # App lifecycle: startup init, shutdown cleanup, memory extraction
│   ├── classes.py               # Pydantic models: ChatCompletionRequest, MemRequest, etc.
│   ├── global_var.py            # Global state singleton (conversation history, MCP client)
│   ├── extract.py               # XML tag extractor for <emo>, <inf>, <mem> tags
│   ├── memorize.py              # Neo4j knowledge graph insertion (SimpleKGPipeline)
│   ├── searchmem.py             # Neo4j vector + cypher retrieval (GraphRAG)
│   ├── sl.py                    # Short-term memory: load/save JSON conversation files
│   ├── async_rwa.py             # Async file read/write/append utility
│   ├── embedding_dimensions.py  # Ollama embedding dimension detection
│   ├── .env.example             # Configuration template
│   ├── api/
│   │   ├── chat.py              # POST /chat — main chat completion handler
│   │   ├── root.py              # GET / — health check
│   │   ├── tool.py              # GET /v1/tools — list available tools
│   │   ├── get_servers.py       # GET /v1/servers — list connected servers
│   │   └── createmem.py         # POST /createmem — manually create memory entry
│   ├── mcp_client/
│   │   ├── client.py            # MCP client: server connection, tool dispatch, chat loop
│   │   └── config.json          # MCP server definitions
│   └── mcp_server/
│       ├── weather/main.py      # Weather, time, email sending tools
│       ├── HA/main.py           # Home Assistant device control
│       ├── query/main.py        # Neo4j knowledge graph query tool
│       ├── opencode/main.py     # Shell command executor (opencode run)
│       ├── skills/main.py       # Skill loader (list/load specialized instructions)
│       └── terminal/terminal_server.py  # Sandboxed terminal executor
├── skills/                      # Skill files (specialized agent instructions)
│   ├── code-reviewer.md         # Code review guidelines
│   ├── debugging.md             # Systematic debugging approach
│   ├── brainstorming.md         # Structured brainstorming
│   └── shell-expert.md          # Shell command expertise
├── tests/
│   ├── test_telebot.py          # Telegram bot unit tests
│   ├── test_skills.py           # Skills MCP server tests
│   └── test_memory_persistence.py # Memory persistence logic tests
├── pyproject.toml               # Python project configuration (uv/pip)
├── run.sh                       # Convenience launcher script
└── .gitignore
```

## Setup

### Prerequisites

- Python ≥ 3.12
- [uv](https://docs.astral.sh/uv/) (recommended) or pip
- Neo4j database (for knowledge graph memory)
- Ollama or OpenAI-compatible API (for AI models)
- Telegram Bot Token (from [@BotFather](https://t.me/BotFather))
- Node.js (for web-search MCP server)

### Installation

```bash
git clone <repo-url>
cd lyric
uv sync
```

### Configuration

Copy the example env file and fill in your values:

```bash
cp src/back/.env.example src/back/.env
```

Key environment variables:

| Variable | Description |
|----------|-------------|
| `DECIDER_BASE_URL` | Base URL for the decision-making model API |
| `DECIDER_API_KEY` | API key for the decider model |
| `DECIDER_MODEL_NAME` | Model name for chat/decision (e.g., `qwen3-235b-a22b`) |
| `MEM_BASE_URL` / `MEM_MODEL_NAME` | Model for memory extraction |
| `SEARCH_BASE_URL` / `SEARCH_MODEL_NAME` | Model for memory search queries |
| `EMBEDDER` | Embedding model name (e.g., `Qwen3-Embedding:0.6B`) |
| `NEO4J_URI` | Neo4j connection URI (e.g., `bolt://localhost:7687`) |
| `NEO4J_USERNAME` / `NEO4J_PASSWORD` | Neo4j credentials |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot API token |
| `TELEGRAM_BASE_URL` | Telegram API URL (default: `https://api.telegram.org`; use proxy domain for GFW) |
| `CHAT_API_URL` | Where the bot sends chat requests (default: `http://127.0.0.1:8000/chat`) |
| `MAIN_PORT` | FastAPI server port (default: `8000`) |
| `MEM_RETENTION_TIME` | Days to retain short-term memory files (default: `3`) |

### MCP Server Configuration

Edit `src/back/mcp_client/config.json` to add/remove MCP servers:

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

Each server's tools are automatically namespaced as `<server_name>__<tool_name>`.

## Running

### Quick Start

```bash
./run.sh [username] [mcp_config.json]
```

This launches both the FastAPI server and the Telegram bot. The username argument becomes the bot's owner name in conversation.

### Manual Start

Start the API server:

```bash
python src/back/main.py <username> src/back/mcp_client/config.json
```

In a separate terminal, start the Telegram bot:

```bash
python src/back/telebot.py
```

### API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/` | Health check |
| `POST` | `/chat` | Main chat completion (bot calls this internally) |
| `GET` | `/v1/servers` | List connected MCP servers |
| `GET` | `/v1/tools` | List all available tools across all servers |
| `POST` | `/createmem` | Manually create a memory entry |
| `GET` | `/doc` | API documentation stub |

## Memory System

### Short-Term Memory

Conversation history is stored as JSON files under `memory/<username>/memory_plus/<date>.json`. Retained for `MEM_RETENTION_TIME` days (default 3). Managed by `sl.py`.

### Long-Term Memory (Knowledge Graph)

Periodically, short-term conversations are extracted into a Neo4j knowledge graph via `memorize.py`. The extraction uses a dedicated **MEM model** that identifies entities, traits, events, and emotions from conversations.

**Persistence trigger**: Runs when the number of distinct conversation days accumulated since the last persistence reaches `MEM_RETENTION_TIME` (default 3). A background loop checks every 30 minutes at or after 5 AM (configurable timezone). This works for both:
- **Daily restart users**: on-startup check catches accumulated days
- **24/7 server deployments**: background loop detects when enough days accumulate without restarts

Memory retrieval uses **two strategies** (`searchmem.py`):

1. **Vector similarity** — cosine similarity against a text chunk index
2. **GraphRAG** — LLM-generated cypher queries with AI re-ranking (strict mode)

The query MCP server (`mcp_server/query/main.py`) exposes memory search as a tool callable by the decider model.

## MCP Tool Framework

### Available Tool Servers

| Server | Tools | Purpose |
|--------|-------|---------|
| `weather` | `get_weather_by_city`, `get_current_time`, `send_email` | Weather lookup, time queries, email sending |
| `home-assistant` | Device control tools | Smart home automation (lights, switches, etc.) |
| `query` | `query_graph` | Neo4j knowledge graph search |
| `opencode` | `opencode_run` | Shell command and file operation execution |
| `web-search` | `web_search` | Internet search |
| `skills` | `list_skills`, `load_skill` | List and load specialized agent skill instructions |

### Adding a New MCP Server

1. Create a new directory under `src/back/mcp_server/`
2. Implement an MCP server using the `mcp` Python library
3. Add the server definition to `src/back/mcp_client/config.json`
4. Set any required environment variables in `.env`
5. Restart the API server

The framework auto-discovers tools and registers them with namespace prefixes. The decider model learns tool capabilities from the system prompt.

## Skills System

The skills system allows the agent to load specialized instructions for different task domains:

- **`list_skills`** — lists all available skills with names and descriptions
- **`load_skill`** — loads a specific skill's full instruction content into the conversation context

### Available Skills

| Skill | Description |
|-------|-------------|
| `code-reviewer` | Code review for bugs, style, performance, and security |
| `debugging` | Systematic debugging approach |
| `brainstorming` | Structured feature design and creative problem-solving |
| `shell-expert` | Shell commands and system administration best practices |

### Adding a New Skill

1. Create a `.md` file in `src/back/skills/` with frontmatter-style `description:` and the instruction body
2. The skill is automatically discovered by `list_skills`
3. Custom skills directory can be set via `SKILLS_DIR` environment variable

## Testing

```bash
uv run pytest tests/
```

## License

[Specify your license here]
