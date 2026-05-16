#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UVICORN_BIN="$ROOT_DIR/.venv/bin/uvicorn"
BACKEND_HOST="${BACKEND_HOST:-0.0.0.0}"
BACKEND_PORT="${BACKEND_PORT:-8000}"
FRONTEND_HOST="${FRONTEND_HOST:-0.0.0.0}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
BACKEND_ORIGIN="${BACKEND_ORIGIN:-http://localhost:${BACKEND_PORT}}"
FRONTEND_ORIGIN="${FRONTEND_ORIGIN:-http://localhost:${FRONTEND_PORT}}"

if [[ ! -x "$UVICORN_BIN" ]]; then
  echo "Backend virtual environment missing at $ROOT_DIR/.venv. Create workspace-chat/.venv with Python 3.11 first." >&2
  exit 1
fi

LOCAL_NODE_BIN_DIR="${NODE_BIN_DIR:-}"
if [[ -z "$LOCAL_NODE_BIN_DIR" && -d "$HOME/.local/lib/nodejs" ]]; then
  LOCAL_NODE_BIN_DIR="$(find "$HOME/.local/lib/nodejs" -maxdepth 3 -type f -path '*/bin/node' -printf '%h\n' | head -n 1)"
fi

if [[ -n "$LOCAL_NODE_BIN_DIR" ]]; then
  export PATH="$LOCAL_NODE_BIN_DIR:$PATH"
fi

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "node/npm not found. Install Node.js or set NODE_BIN_DIR to the directory containing node and npm." >&2
  exit 1
fi

NPM_BIN="$(command -v npm)"
export APP_BASE_URL="${APP_BASE_URL:-$BACKEND_ORIGIN}"
export FRONTEND_BASE_URL="${FRONTEND_BASE_URL:-$FRONTEND_ORIGIN}"
export CORS_ORIGINS="${CORS_ORIGINS:-$FRONTEND_ORIGIN}"
export VITE_BACKEND_ORIGIN="${VITE_BACKEND_ORIGIN:-$BACKEND_ORIGIN}"

cleanup() {
  if [[ -n "${BACKEND_PID:-}" ]]; then
    kill "$BACKEND_PID" 2>/dev/null || true
  fi
  if [[ -n "${FRONTEND_PID:-}" ]]; then
    kill "$FRONTEND_PID" 2>/dev/null || true
  fi
}

trap cleanup EXIT

cd "$ROOT_DIR/backend"
"$UVICORN_BIN" app.main:app --reload --host "$BACKEND_HOST" --port "$BACKEND_PORT" &
BACKEND_PID=$!

cd "$ROOT_DIR/frontend"
"$NPM_BIN" run dev -- --host "$FRONTEND_HOST" --port "$FRONTEND_PORT" &
FRONTEND_PID=$!

wait -n "$BACKEND_PID" "$FRONTEND_PID"
