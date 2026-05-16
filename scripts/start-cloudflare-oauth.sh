#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_PORT="${FRONTEND_PORT:-5176}"
LOCAL_ORIGIN="${LOCAL_ORIGIN:-http://localhost:${FRONTEND_PORT}}"
CLOUDFLARED_BIN="${CLOUDFLARED_BIN:-cloudflared}"

if ! command -v "$CLOUDFLARED_BIN" >/dev/null 2>&1; then
  echo "cloudflared is not installed or not on PATH." >&2
  echo "Install cloudflared, or set CLOUDFLARED_BIN to its full path, then rerun this script." >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
cleanup() {
  if [[ -n "${CLOUDFLARED_PID:-}" ]]; then
    kill "$CLOUDFLARED_PID" 2>/dev/null || true
  fi
  rm -rf "$tmp_dir"
}
trap cleanup EXIT

"$CLOUDFLARED_BIN" tunnel --url "http://127.0.0.1:${FRONTEND_PORT}" --no-autoupdate >"$tmp_dir/cloudflared.log" 2>&1 &
CLOUDFLARED_PID=$!

public_url=""
for _ in $(seq 1 60); do
  if ! kill -0 "$CLOUDFLARED_PID" 2>/dev/null; then
    break
  fi

  if [[ -f "$tmp_dir/cloudflared.log" ]]; then
    public_url="$(python3 - <<'PY' "$tmp_dir/cloudflared.log"
import re
import sys

path = sys.argv[1]
with open(path, 'r', encoding='utf-8', errors='replace') as handle:
    text = handle.read()

match = re.search(r"https://[-a-z0-9]+\.trycloudflare\.com", text, flags=re.IGNORECASE)
if match:
    print(match.group(0))
PY
)"
    if [[ -n "$public_url" ]]; then
      break
    fi
  fi

  sleep 1
done

if [[ -z "$public_url" ]]; then
  echo "Unable to determine the Cloudflare public URL." >&2
  echo "Recent cloudflared output:" >&2
  tail -n 30 "$tmp_dir/cloudflared.log" >&2 || true
  exit 1
fi

cat <<EOF
Cloudflare tunnel is running.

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

wait "$CLOUDFLARED_PID"