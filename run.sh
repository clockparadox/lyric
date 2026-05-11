#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
BACK_DIR="$DIR/src/back"

echo "=== Lyric Bot ==="
echo "API server:  python src/back/main.py <username> <mcp_config.json>"
echo "Telegram bot: python src/back/telebot.py"
echo ""

"$DIR/.venv/bin/python" "$BACK_DIR/main.py" "${1:-lyric}" "${2:-$BACK_DIR/mcp_client/config.json}" &
API_PID=$!
echo "API server PID: $API_PID"

sleep 2

"$DIR/.venv/bin/python" "$BACK_DIR/telebot.py" &
BOT_PID=$!
echo "Bot PID: $BOT_PID"

trap "kill $API_PID $BOT_PID 2>/dev/null; exit" INT TERM
wait
