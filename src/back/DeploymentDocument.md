# Lyric Deployment Guide

## Prerequisites

- Python 3.12+ with `uv` package manager
- Node.js 18+ (for MCP web-search server)
- Redis server
- Neo4j 5.x with APOC plugin
- Ollama (for embeddings)
- CUDA GPU (optional, for ASR)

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
# Edit .env with your credentials
```

### 3. Configure Telegram API access

**Direct mode (no GFW):**
```
TELEGRAM_BASE_URL=https://api.telegram.org
```
Just set your bot token, no extra setup needed.

**Proxy mode (behind GFW):**
```
TELEGRAM_BASE_URL=https://your-proxy-server.com
```
Deploy `deploy/nginx-hk.conf` to a server outside GFW (e.g., Hong Kong VPS).
Update the `server_name` in the nginx config to match your domain.

### 4. Run

```bash
# Start the API server
uv run python src/back/main.py <username> src/back/mcp_client/config.json

# In another terminal, start the Telegram bot
uv run python src/back/telebot.py
```

Or use the convenience script:
```bash
./run.sh <username>
```

## Infrastructure Setup

### Redis
```bash
redis-cli
CONFIG SET requirepass lyric
```

### Neo4j
1. Download APOC plugin: `apoc-5.14.0-all.jar`
2. Copy to Neo4j plugins directory
3. Restart Neo4j
4. Run `uv run python src/back/embedding_dimensions.py` to check embedding dims
5. Create vector index:
```cypher
CREATE VECTOR INDEX chunks IF NOT EXISTS
FOR (n:Chunk) ON (n.embedding)
OPTIONS {indexConfig: {
  `vector.dimensions`: 4096,
  `vector.similarity_function`: 'cosine'
}}
```

### Ollama
```bash
ollama pull Qwen3-Embedding:0.6B
```

## Nginx Reverse Proxy (for GFW users)

Deploy `deploy/nginx-hk.conf` to your non-GFW server. The proxy:
- Forwards `/bot/<TOKEN>/...` to `https://api.telegram.org/bot/<TOKEN>/...`  
- Handles long-polling with 120s read timeout
- Supports webhook endpoint at `/webhook`

```bash
scp deploy/nginx-hk.conf your-server:/etc/nginx/sites-enabled/default
ssh your-server "nginx -t && nginx -s reload"
```

## Project Structure

```
src/back/
├── main.py          # FastAPI chat server
├── telebot.py       # Telegram bot (long-polling)
├── mcp_client/      # MCP tool framework
├── mcp_server/      # Tool implementations
│   ├── weather/     # Weather, time, email
│   ├── HA/          # Home Assistant
│   ├── query/       # Memory graph query
│   └── opencode/    # Shell command executor
└── memory/          # Conversation storage
```
