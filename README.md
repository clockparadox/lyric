# Lyric

A personal AI agent that lives in your chat apps. It remembers you, uses tools, and talks to you on Telegram and QQ.

Built solo from when MCP first appeared. 117 commits.

## What it does

- **Lives where you already chat.** Telegram bot, QQ official bot, and OneBot v11 (personal QQ account). Same agent, same memory, any frontend.
- **Remembers you.** Conversations are distilled into a Neo4j knowledge graph — traits, events, preferences, emotional states — and retrieved by vector similarity plus GraphRAG re-ranking.
- **Uses tools.** Weather, smart home control, web search, sandboxed shell, graph query, and a skill loader, all as MCP servers you can extend.
- **Initiates conversation.** After an idle window it can start talking on its own, inside a configurable active-hours range.
- **Reads what you send.** PDF and DOCX via MarkItDown, voice via FunASR, images via a local Qwen3-VL model.
- **Sends more than text.** Emotion tags in the reply can trigger sticker images and "thinking about it" status notices.

## Quick start

```bash
uv sync && npm install
cp src/back/.env.example src/back/.env   # fill in model endpoints and Neo4j credentials
./start.sh                                # API server + Telegram + OneBot
```

You need three services running: an OpenAI-compatible model endpoint, Neo4j 5.x with APOC, and Ollama for embeddings. Full deployment walkthrough, including the Telegram proxy for mainland China, is in [src/back/DeploymentDocument.md](src/back/DeploymentDocument.md).

Dashboard at `http://localhost:8000/dashboard`.

## Architecture

```
 Telegram / QQ / OneBot
        │  long-poll, WebSocket
        ▼
   telebot.py · qqbot.py · onebot.py      file pre-processing: MarkItDown, FunASR, vision
        │  POST /chat
        ▼
   FastAPI (main.py:8000)
        │
        ▼
   MCPClientAPI  ──────────────►  DECIDER model  (chat + tool calls)
        │
        ├─ tool_calls ──► MCP server (stdio subprocess), routed by name prefix
        │
        ├─ recall ──────► Neo4j  (vector index + GraphRAG, via SEARCH model)
        │
        └─ persist ─────► Neo4j  (via MEM model, background loop)
```

One request, end to end:

1. A frontend receives a message and POSTs it to `/chat`.
2. The conversation is loaded from short-term memory and sent to the DECIDER model with the tool list.
3. If the model returns `tool_calls`, each name is split on `__` and routed to the matching MCP server.
4. Tool results are appended to the conversation and the loop repeats, capped at 8 iterations.
5. The final reply is cleaned of `<emo>` / `<inf>` tags, saved to short-term memory, and returned.
6. Separately, a background loop promotes accumulated conversations into the knowledge graph.

## Design notes

**Three model roles, not one.** DECIDER handles conversation and tool calls, MEM extracts entities and relations from raw conversation text in JSON mode, SEARCH writes Cypher and re-ranks retrieval. Splitting them lets you run a small model for memory work and a big one for reasoning. All three can point at the same endpoint.

**Tools are namespaced by server.** Registering `get_weather` under server `weather` exposes it as `weather__get_weather_by_city`, so servers never collide on tool names. Routing is a string split. This is simple and it works, until tool names get semantically close — see Limitations.

**Memory is two tiers with an explicit promotion step.** Short-term is plain JSON per day, in OpenAI message format so it concatenates straight into context. Long-term is a Neo4j graph. Promotion is triggered by accumulated conversation days (`MEM_RETENTION_TIME`, default 3), checked every 30 minutes after 5 AM, so it works for both daily-restart and always-on deployments.

**Retrieval runs two strategies.** Plain cosine similarity over a `Chunk` embedding index, and a GraphRAG path that lets the SEARCH model synthesize an answer from the retrieved subgraph. The agent calls them through the `query` MCP server.

**Skills are instructions, not code.** `list_skills` and `load_skill` let the agent pull a domain playbook (code review, debugging, shell practice) into context on demand. Adding one is dropping a `.md` file in `src/back/skills/`.

**Security is layered and degrades gracefully.** An admin allowlist gates dangerous tools. Prompt injection detection uses a DeBERTa classifier when the weights are present and falls back to regex patterns when they are not. The terminal server is confined to `TERMINAL_ALLOWED_DIR`.

## Configuration

Everything is environment variables; see [src/back/.env.example](src/back/.env.example) for the full annotated list.

| Group | Variables |
|---|---|
| Model roles | `DECIDER_*`, `MEM_*`, `SEARCH_*` (base URL, key, model name), `OPENCODE_MODEL_NAME` |
| Embeddings | `EMBEDDER` |
| Knowledge graph | `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD` |
| Memory | `MEM_RETENTION_TIME` (days, default 3) |
| Frontends | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_BASE_URL`, `QQ_BOT_APP_ID`, `QQ_BOT_SECRET`, `QQ_SANDBOX`, `ONEBOT_WS_URL`, `ONEBOT_ACCESS_TOKEN` |
| Vision | `MODEL_VISION`, `VISION_MODEL_NAME`, `VISION_LOAD_IN_4BIT` (4-bit ≈ 2 GB, fp16 ≈ 6 GB), `VISION_MAX_TOKENS` |
| Proactive chat | `PROACTIVE_ENABLE`, `PROACTIVE_START`, `PROACTIVE_END`, `PROACTIVE_MIN_INTERVAL`, `PROACTIVE_MAX_INTERVAL` |
| Safety | `ADMIN_USERS`, `TERMINAL_ALLOWED_DIR`, `ONEBOT_GROUP_ONLY_AT`, `ONEBOT_RATE_LIMIT` |
| Presentation | `STICKER_ENABLE`, `STATUS_NOTIFY`, `VOICE` |

MCP servers are declared in [src/back/mcp_client/config.json](src/back/mcp_client/config.json). To add one, drop a stdio MCP server under `src/back/mcp_server/`, add its entry to that file, restart.

## Layout

```
src/back/
  main.py            FastAPI entry, routes, dashboard mount
  telebot.py         Telegram frontend
  qqbot.py           QQ official bot frontend
  onebot.py          OneBot v11 frontend, stickers, status notices
  proactive.py       idle-triggered bot-initiated chat
  security.py        admin ACL, injection detection, sanitization
  vision.py          local Qwen3-VL inference
  memorize.py        conversation → Neo4j graph
  searchmem.py       vector + GraphRAG retrieval
  sl.py              short-term memory files
  init.py            lifecycle, persistence loop
  api/               route handlers
  mcp_client/        MCP client, tool dispatch, chat loop
  mcp_server/        weather, HA, query, opencode, skills, terminal
  skills/            markdown playbooks
  models/blocker/    DeBERTa injection classifier
tests/               memory persistence, skills, telebot
```

