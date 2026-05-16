#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_PORT="${FRONTEND_PORT:-5176}"
LOCAL_ORIGIN="${LOCAL_ORIGIN:-http://localhost:${FRONTEND_PORT}}"
NGROK_API_URL="${NGROK_API_URL:-http://127.0.0.1:4040/api/tunnels}"
NGROK_AUTHTOKEN="${NGROK_AUTHTOKEN:-}"

find_ngrok_runner() {
  if command -v ngrok >/dev/null 2>&1; then
    echo "ngrok"
    return 0
  fi

  if command -v npx >/dev/null 2>&1; then
    echo "npx ngrok"
    return 0
  fi

  return 1
}

NGROK_RUNNER="$(find_ngrok_runner || true)"
if [[ -z "$NGROK_RUNNER" ]]; then
  echo "ngrok is not installed and npx is unavailable." >&2
  echo "Install ngrok or ensure Node.js/npm is available, then rerun this script." >&2
  exit 1
fi

run_ngrok() {
  local subcommand=("$@")
  if [[ "$NGROK_RUNNER" == "ngrok" ]]; then
    ngrok "${subcommand[@]}"
  else
    npx ngrok "${subcommand[@]}"
  fi
}

if [[ -n "$NGROK_AUTHTOKEN" ]]; then
  run_ngrok config add-authtoken "$NGROK_AUTHTOKEN" >/dev/null
fi

tmp_dir="$(mktemp -d)"
cleanup() {
  if [[ -n "${NGROK_PID:-}" ]]; then
    kill "$NGROK_PID" 2>/dev/null || true
  fi
  rm -rf "$tmp_dir"
}
trap cleanup EXIT

run_ngrok http "$FRONTEND_PORT" >"$tmp_dir/ngrok.log" 2>&1 &
NGROK_PID=$!

public_url=""
for _ in $(seq 1 40); do
  if curl -fsS "$NGROK_API_URL" >"$tmp_dir/tunnels.json" 2>/dev/null; then
    public_url="$(python3 - <<'PY' "$tmp_dir/tunnels.json"
import json
import sys

path = sys.argv[1]
with open(path, 'r', encoding='utf-8') as handle:
    payload = json.load(handle)

for tunnel in payload.get('tunnels', []):
    public_url = str(tunnel.get('public_url') or '')
    if public_url.startswith('https://'):
        print(public_url)
        break
PY
)"
    if [[ -n "$public_url" ]]; then
      break
    fi
  fi
done

if [[ -z "$public_url" ]]; then
  echo "Unable to determine the ngrok public URL." >&2
  echo "Recent ngrok output:" >&2
  tail -n 20 "$tmp_dir/ngrok.log" >&2 || true
  exit 1
fi

cat <<EOF
ngrok tunnel is running.

Open the app at:
${public_url}

Paste these into Google Console for this temporary tunnel:

Authorized JavaScript origins
${LOCAL_ORIGIN}
${public_url}

Authorized redirect URIs
${LOCAL_ORIGIN}/auth/google/callback
${public_url}/auth/google/callback

Press Ctrl+C to stop the tunnel.
EOF

wait "$NGROK_PID"