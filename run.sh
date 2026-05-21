#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
BACK_DIR="$DIR/src/back"
ENV_FILE="$BACK_DIR/.env"

echo "=== Lyric Bot ==="
echo "Usage: ./run.sh [username] [mcp_config.json] [--qq|--onebot]"
echo ""
echo "  API server:   python src/back/main.py <username> <mcp_config.json>"
echo "  Telegram bot: python src/back/telebot.py  (auto: if TELEGRAM_BOT_TOKEN set)"
echo "  QQ bot (official):  python src/back/qqbot.py"
echo "  OneBot (personal):  python src/back/onebot.py"
echo ""

PYTHON="${DIR}/.venv/bin/python"
USERNAME="${1:-lyric}"
MCP_CONFIG="${2:-$BACK_DIR/mcp_client/config.json}"

# Source .env for token checks (after cmdline so cmdline wins)
if [ -f "$ENV_FILE" ]; then
    set -a; source "$ENV_FILE"; set +a
fi

# Command line overrides .env
USERNAME="${1:-${USERNAME:-lyric}}"

"$PYTHON" "$BACK_DIR/main.py" "$USERNAME" "$MCP_CONFIG" &
API_PID=$!
echo "API server PID: $API_PID"

sleep 2

# Telegram: only start if TELEGRAM_BOT_TOKEN is actually set
BOT_PID=""
if [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ "${TELEGRAM_BOT_TOKEN}" != "" ]; then
    "$PYTHON" "$BACK_DIR/telebot.py" &
    BOT_PID=$!
    echo "Telegram Bot PID: $BOT_PID"
else
    echo "Telegram bot skipped (TELEGRAM_BOT_TOKEN not set)"
fi

# Optional frontends
QQ_PID=""
ONEBOT_PID=""
NAPCAT_PID=""
USE_ONEBOT=false
for arg in "$@"; do
    case "$arg" in
        --qq)
            "$PYTHON" "$BACK_DIR/qqbot.py" &
            QQ_PID=$!
            echo "QQ Bot PID: $QQ_PID"
            ;;
        --onebot)
            USE_ONEBOT=true
            ;;
    esac
done

# NapCat auto-start for --onebot mode
if [ "$USE_ONEBOT" = true ]; then
    ONEBOT_WS_URL="${ONEBOT_WS_URL:-ws://127.0.0.1:3001}"
    ws_host=$(echo "$ONEBOT_WS_URL" | sed 's|ws://||;s|/.*||')
    ws_port=$(echo "$ws_host" | cut -d: -f2)
    ws_host=$(echo "$ws_host" | cut -d: -f1)
    ws_port="${ws_port:-3001}"

    if timeout 2 bash -c "echo > /dev/tcp/$ws_host/$ws_port" 2>/dev/null; then
        echo "NapCat WebSocket already running at $ws_host:$ws_port"
    elif [ -n "${NAP_CAT_CMD:-}" ]; then
        echo "Starting NapCat..."
        eval "$NAP_CAT_CMD" &
        NAPCAT_PID=$!
        echo "NapCat PID: $NAPCAT_PID"
        echo "Waiting for NapCat WebSocket ($ws_host:$ws_port)..."
        for i in $(seq 1 15); do
            if timeout 2 bash -c "echo > /dev/tcp/$ws_host/$ws_port" 2>/dev/null; then
                echo "NapCat WebSocket ready"
                break
            fi
            sleep 2
        done
    else
        echo "Warning: NAP_CAT_CMD not set — start NapCat manually before OneBot can connect"
        echo "  e.g. xvfb-run -a /home/user/Napcat/opt/QQ/qq --no-sandbox &"
    fi

    if [ -n "${ONEBOT_WS_URL:-}" ]; then
        echo "OneBot running in-process (status callbacks enabled)"
    else
        echo "Warning: ONEBOT_WS_URL not set — OneBot will not start"
    fi
fi

cleanup() {
    echo "Shutting down..."
    kill $API_PID 2>/dev/null || true
    [ -n "${BOT_PID:-}" ] && kill $BOT_PID 2>/dev/null || true
    [ -n "${QQ_PID:-}" ] && kill $QQ_PID 2>/dev/null || true
    [ -n "${ONEBOT_PID:-}" ] && kill $ONEBOT_PID 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup INT TERM

wait
