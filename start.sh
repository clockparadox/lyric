#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
BACK_DIR="$DIR/src/back"
ENV_FILE="$BACK_DIR/.env"
LOG_DIR="$DIR/logs"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

log()  { echo -e "${GREEN}[lyric]${NC} $1"; }
warn() { echo -e "${YELLOW}[warn]${NC}  $1"; }
err()  { echo -e "${RED}[error]${NC} $1"; }

cleanup() {
    echo ""
    log "Shutting down..."
    for pid in $API_PID $BOT_PID; do
        if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
            kill -TERM "$pid" 2>/dev/null || true
        fi
    done
    for i in $(seq 1 10); do
        alive=""
        for pid in $API_PID $BOT_PID; do
            [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null && alive="$alive $pid"
        done
        [ -z "$alive" ] && break
        sleep 0.5
    done
    for pid in $API_PID $BOT_PID; do
        [ -n "${pid:-}" ] && kill -9 "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
    log "All services stopped."
    exit 0
}
trap cleanup INT TERM

# ====== Pre-flight checks ======

echo ""
echo -e "${CYAN}╔══════════════════════════════════════╗${NC}"
echo -e "${CYAN}║        Lyric Bot Launcher            ║${NC}"
echo -e "${CYAN}╚══════════════════════════════════════╝${NC}"
echo ""

if [ ! -f "$ENV_FILE" ]; then
    err ".env not found at $ENV_FILE"
    err "Copy .env.example to .env and fill in your settings:"
    err "  cp $BACK_DIR/.env.example $ENV_FILE"
    exit 1
fi

# Source .env to check variables
set -a; source "$ENV_FILE"; set +a

mkdir -p "$LOG_DIR"

MCP_CONFIG="${1:-$BACK_DIR/mcp_client/config.json}"
USERNAME="${USERNAME:-lyric}"
USE_TELEGRAM="${USE_TELEGRAM:-true}"
USE_ONEBOT="${USE_ONEBOT:-true}"
NAP_CAT_DIR="${NAP_CAT_DIR:-}"
NAP_CAT_CMD="${NAP_CAT_CMD:-}"

# ====== Step 1: Check NapCat ======

ONEBOT_WS_READY=false
if [ "$USE_ONEBOT" = "true" ]; then
    ONEBOT_WS_URL="${ONEBOT_WS_URL:-ws://127.0.0.1:3001}"
    ONEBOT_WS_HOST=$(echo "$ONEBOT_WS_URL" | sed 's|ws://||;s|/.*||')
    ONEBOT_WS_PORT=$(echo "$ONEBOT_WS_HOST" | cut -d: -f2)
    ONEBOT_WS_HOST=$(echo "$ONEBOT_WS_HOST" | cut -d: -f1)
    ONEBOT_WS_PORT="${ONEBOT_WS_PORT:-3001}"

    # Check if NapCat WS is accessible
    if timeout 2 bash -c "echo > /dev/tcp/$ONEBOT_WS_HOST/$ONEBOT_WS_PORT" 2>/dev/null; then
        log "NapCat WebSocket already running at $ONEBOT_WS_HOST:$ONEBOT_WS_PORT"
        ONEBOT_WS_READY=true
    elif [ -n "$NAP_CAT_CMD" ]; then
        log "Starting NapCat with custom command..."
        eval "$NAP_CAT_CMD" > "$LOG_DIR/napcat.log" 2>&1 &
        NAPCAT_PID=$!
        log "NapCat PID: $NAPCAT_PID (logs: $LOG_DIR/napcat.log)"

        # Wait for NapCat WS to be ready
        log "Waiting for NapCat WebSocket..."
        for i in $(seq 1 30); do
            if timeout 2 bash -c "echo > /dev/tcp/$ONEBOT_WS_HOST/$ONEBOT_WS_PORT" 2>/dev/null; then
                log "NapCat WebSocket ready at $ONEBOT_WS_HOST:$ONEBOT_WS_PORT"
                ONEBOT_WS_READY=true
                break
            fi
            sleep 2
        done
    elif [ -n "$NAP_CAT_DIR" ] && [ -f "$NAP_CAT_DIR/napcat.sh" ]; then
        log "Starting NapCat from $NAP_CAT_DIR ..."
        (cd "$NAP_CAT_DIR" && bash napcat.sh > "$LOG_DIR/napcat.log" 2>&1) &
        NAPCAT_PID=$!
        log "NapCat PID: $NAPCAT_PID (logs: $LOG_DIR/napcat.log)"

        # Wait for NapCat WS to be ready
        log "Waiting for NapCat WebSocket..."
        for i in $(seq 1 30); do
            if timeout 2 bash -c "echo > /dev/tcp/$ONEBOT_WS_HOST/$ONEBOT_WS_PORT" 2>/dev/null; then
                log "NapCat WebSocket ready at $ONEBOT_WS_HOST:$ONEBOT_WS_PORT"
                ONEBOT_WS_READY=true
                break
            fi
            sleep 2
        done
    else
        warn "NapCat not found. Set NAP_CAT_CMD or NAP_CAT_DIR in .env"
        warn "  NAP_CAT_DIR=/home/user/Napcat"
        warn "  NAP_CAT_CMD=xvfb-run -a /home/user/Napcat/opt/QQ/qq --no-sandbox"
        warn "  Expected NapCat WS at: $ONEBOT_WS_URL"
        # Continue anyway — user might start it manually
    fi
fi

# ====== Step 2: Start API Server ======

log "Starting API server..."
"$DIR/.venv/bin/python"  "$BACK_DIR/main.py" "$USERNAME" "$MCP_CONFIG" > "$LOG_DIR/api.log" 2>&1 &
API_PID=$!
log "API server PID: $API_PID (logs: $LOG_DIR/api.log)"

# Wait for API to be ready
sleep 3
API_URL="${CHAT_API_URL:-http://127.0.0.1:8000}"
if curl -s "${API_URL}/" > /dev/null 2>&1; then
    log "API server ready at $API_URL"
else
    warn "API server may not be ready yet — check $LOG_DIR/api.log"
fi

# ====== Step 3: Start Telegram Bot ======

if [ "$USE_TELEGRAM" = "true" ] && [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ "${TELEGRAM_BOT_TOKEN}" != "" ]; then
    log "Starting Telegram bot..."
    uv run python "$BACK_DIR/telebot.py" > "$LOG_DIR/telebot.log" 2>&1 &
    BOT_PID=$!
    log "Telegram Bot PID: $BOT_PID (logs: $LOG_DIR/telebot.log)"
else
    BOT_PID=""
    warn "Telegram bot skipped (TELEGRAM_BOT_TOKEN not set or USE_TELEGRAM=false)"
fi

# ====== Step 4: Start OneBot ======

if [ "$USE_ONEBOT" = "true" ] && [ -n "${ONEBOT_WS_URL:-}" ]; then
    log "OneBot running in-process (status callbacks enabled)"
elif [ "$USE_ONEBOT" = "true" ]; then
    warn "OneBot skipped (ONEBOT_WS_URL not set)"
fi

# ====== Status ======

echo ""
echo -e "${CYAN}════════════════════════════════════════${NC}"
echo -e "${GREEN}  Lyric is running!${NC}"
echo -e "${CYAN}════════════════════════════════════════${NC}"
echo ""
echo "  API:        ${API_URL:-http://127.0.0.1:8000}"
echo "  BERT model: $(uv run python -c "import sys;sys.path.insert(0,'$BACK_DIR');from models.blocker import get_blocker;print('active' if get_blocker().using_bert else 'inactive')" 2>/dev/null || echo '?')"
echo "  Telegram:   $([ -n "${BOT_PID:-}" ] && echo 'running' || echo 'stopped')"
echo "  OneBot:     $([ -n "${ONEBOT_WS_URL:-}" ] && echo 'in-process' || echo 'stopped')"
echo "  Logs:       $LOG_DIR/"
echo ""
echo "  Press Ctrl+C to stop all services."
echo ""

# Keep running
wait
