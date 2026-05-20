#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
BACK_DIR="$DIR/src/back"

echo "=== Lyric Bot ==="
echo "Usage: ./run.sh [username] [mcp_config.json] [--qq|--onebot]"
echo ""
echo "  API server:   python src/back/main.py <username> <mcp_config.json>"
echo "  Telegram bot: python src/back/telebot.py"
echo "  QQ bot (official):  python src/back/qqbot.py"
echo "  OneBot (personal):  python src/back/onebot.py"
echo "  Use --qq for official QQ bot, --onebot for personal QQ account"
echo ""

PYTHON="${DIR}/.venv/bin/python"
USERNAME="${1:-lyric}"
MCP_CONFIG="${2:-$BACK_DIR/mcp_client/config.json}"

"$PYTHON" "$BACK_DIR/main.py" "$USERNAME" "$MCP_CONFIG" &
API_PID=$!
echo "API server PID: $API_PID"

sleep 2

"$PYTHON" "$BACK_DIR/telebot.py" &
BOT_PID=$!
echo "Telegram Bot PID: $BOT_PID"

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
    kill $BOT_PID 2>/dev/null || true
    [ -n "$QQ_PID" ] && kill $QQ_PID 2>/dev/null || true
    [ -n "$ONEBOT_PID" ] && kill $ONEBOT_PID 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup INT TERM

wait
