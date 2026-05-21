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

# Source .env for token checks
if [ -f "$ENV_FILE" ]; then
    set -a; source "$ENV_FILE"; set +a
fi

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
for arg in "$@"; do
    case "$arg" in
        --qq)
            "$PYTHON" "$BACK_DIR/qqbot.py" &
            QQ_PID=$!
            echo "QQ Bot PID: $QQ_PID"
            ;;
        --onebot)
            "$PYTHON" "$BACK_DIR/onebot.py" &
            ONEBOT_PID=$!
            echo "OneBot PID: $ONEBOT_PID"
            ;;
    esac
done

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
