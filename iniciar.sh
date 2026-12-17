#!/usr/bin/env bash
# VictorIA · arranca el servidor web (y el bot de Telegram si está activo en .env).
# Pensado para ejecutarse en Termux / Linux (idealmente dentro de tmux).

set -euo pipefail

cd "$(dirname "$0")"

HOST="${VICTORIA_HOST:-0.0.0.0}"
PORT="${VICTORIA_PORT:-8000}"

if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock || true
fi

if [ -f ".venv/bin/activate" ]; then
    # shellcheck disable=SC1091
    source ".venv/bin/activate"
fi

echo "VictorIA · escuchando en http://${HOST}:${PORT}/"
exec python -m uvicorn app:app --host "$HOST" --port "$PORT"
