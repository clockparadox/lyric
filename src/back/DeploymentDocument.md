# Lyric Deployment Guide

## Prerequisites

### Local Machine (Bot Server)
- Python 3.12+ with `uv` package manager
- Node.js 18+ (for MCP web-search server)
- OpenCode CLI installed (`npm install -g @anthropic-ai/opencode`)
- CUDA GPU (optional, for FunASR speech recognition)

### External Services (Required)
- **AI Model API**: OpenAI-compatible endpoint serving 3 model roles (DECIDER, MEM, SEARCH)
- **Neo4j 5.x**: With APOC plugin installed
- **Ollama**: For text embeddings

### External Services (Optional)
- **Home Assistant**: For smart home device control
- **Amap (高德) API key**: For weather queries
- **Non-GFW server**: For Telegram API proxy (GFW users only)
- **QQ Bot Platform**: For QQ bot (mainland China users, no GFW needed)

## Quick Start

### 1. Clone and install dependencies

```bash
git clone https://github.com/clockparadox/lyric.git
cd lyric
uv sync
npm install
```

### 2. Configure environment

```bash
cp src/back/.env.example src/back/.env
```

Edit `.env` with your credentials. See `.env.example` for all available variables and README.md for detailed descriptions.

### 3. Set up Neo4j

1. Download APOC plugin matching your Neo4j version:
   ```bash
   wget https://github.com/neo4j/apoc/releases/download/5.14.0/apoc-5.14.0-all.jar
   cp apoc-5.14.0-all.jar /path/to/neo4j/plugins/
   ```
2. Restart Neo4j
3. Verify embedding dimensions (after Ollama is running):
   ```bash
   python src/back/embedding_dimensions.py
   ```
4. Create the vector index in Neo4j Browser:
   ```cypher
   CREATE VECTOR INDEX chunks IF NOT EXISTS
   FOR (n:Chunk) ON (n.embedding)
   OPTIONS {indexConfig: {
     `vector.dimensions`: 4096,
     `vector.similarity_function`: 'cosine'
   }}
   ```

### 4. Set up Ollama

```bash
ollama pull Qwen3-Embedding:0.6B
```

### 5. Configure Telegram API access

**Direct mode (no GFW):**
```
TELEGRAM_BASE_URL=https://api.telegram.org
```

**Proxy mode (behind GFW):**

Deploy an nginx reverse proxy on a non-GFW server. Example config:

```nginx
server {
    server_name your-domain.com;
    listen 443 ssl;
    # ... SSL certs ...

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

Set `TELEGRAM_BASE_URL=https://your-domain.com` in `.env`.

### 6a. QQ Bot Setup (Alternative to Telegram)

1. Create bot at https://q.qq.com → Developer Settings
2. Get AppID and AppSecret
3. Configure in `.env`:
   ```env
   QQ_BOT_APP_ID=102xxxxxx
   QQ_BOT_SECRET=your-app-secret
   QQ_SANDBOX=true
   ```
4. In sandbox mode, add your QQ as a tester
5. Start the QQ bot: `uv run python src/back/qqbot.py`

### 6b. Run

```bash
# Recommended: one-click launcher (detects NapCat, starts everything)
./start.sh

# Quick start (Telegram only starts if TELEGRAM_BOT_TOKEN is set)
./run.sh <username> src/back/mcp_client/config.json [--onebot|--qq]

# Manual
uv run python src/back/main.py <username> src/back/mcp_client/config.json &
uv run python src/back/telebot.py &       # optional, requires TELEGRAM_BOT_TOKEN
uv run python src/back/onebot.py &        # optional, requires ONEBOT_ACCESS_TOKEN
```
```

## Environment Variables Quick Reference

| Variable | Required | Description |
|----------|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | Yes | Telegram bot token from @BotFather |
| `DECIDER_BASE_URL` | Yes | AI model API base URL |
| `DECIDER_API_KEY` | Yes | AI model API key |
| `DECIDER_MODEL_NAME` | Yes | Model name for chat |
| `MEM_BASE_URL` | Yes | Memory extraction model API URL |
| `MEM_API_KEY` | Yes | Memory model API key |
| `MEM_MODEL_NAME` | Yes | Memory extraction model name |
| `SEARCH_BASE_URL` | Yes | Search model API URL |
| `SEARCH_API_KEY` | Yes | Search model API key |
| `SEARCH_MODEL_NAME` | Yes | Search model name |
| `NEO4J_URI` | Yes | Neo4j bolt URI |
| `NEO4J_USERNAME` | Yes | Neo4j username |
| `NEO4J_PASSWORD` | Yes | Neo4j password |
| `EMBEDDER` | Yes | Ollama embedding model name |
| `USERNAME` | Yes | Bot owner's display name |
| `ASSISTANT_NAME` | Yes | Bot's display name |
| `HA_URL` | No | Home Assistant URL |
| `HA_TOKEN` | No | Home Assistant long-lived token |
| `amap_api` | No | Amap weather API key |
| `mail_account` | No | QQ email for sending |
| `mail_api` | No | QQ email SMTP auth code |
| `TERMINAL_ALLOWED_DIR` | No | Sandbox path for terminal server |

## Project Structure

```
src/back/
├── main.py          # FastAPI chat server
├── telebot.py       # Telegram bot (long-polling)
├── init.py          # Startup, shutdown, memory persistence loop
├── mcp_client/      # MCP tool framework
│   ├── client.py    # Server connection, tool dispatch, chat loop
│   └── config.json  # MCP server definitions
├── mcp_server/      # Tool implementations
│   ├── weather/     # Weather, time, email
│   ├── HA/          # Home Assistant
│   ├── query/       # Memory graph query
│   ├── opencode/    # Shell command executor
│   ├── terminal/    # Sandboxed terminal
│   └── skills/      # Skill loader
├── skills/          # Skill instruction files (.md)
├── memorize.py      # Neo4j knowledge graph insertion
├── searchmem.py     # Neo4j vector + GraphRAG retrieval
└── sl.py            # Short-term memory management
```
