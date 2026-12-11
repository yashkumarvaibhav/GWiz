#!/usr/bin/env bash
# Consistent online snapshot of the GWiz SQLite DB (safe while the app runs).
# Keeps 14 daily gzipped copies in /opt/gwiz/backups.
set +x
set -euo pipefail

SRC="${GWIZ_DB:-/opt/gwiz/data/workspace-chat.db}"
DEST="${GWIZ_BACKUPS:-/opt/gwiz/backups}"
PYTHON="${GWIZ_BACKUP_PYTHON:-/opt/gwiz/venv/bin/python}"
par_url="${GWIZ_BACKUP_PAR_URL:-}"
unset GWIZ_BACKUP_PAR_URL
[[ -f "$SRC" ]] || exit 0

OUT="$DEST/workspace-chat-$(date +%F).db"
"$PYTHON" - "$SRC" "$OUT" <<'PY'
import sqlite3
import sys

src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
gzip -f "$OUT"
find "$DEST" -name 'workspace-chat-*.db.gz' -mtime +13 -delete

[[ -n "$par_url" ]] || exit 0

object="$(hostname)/${OUT##*/}.gz"
# Prevent Curl config metacharacters from being interpreted as options.
if [[ "$par_url$object" == *[[:space:]\"\\]* ]]; then
  printf '%s HTTP 000\n' "$object" >&2
  exit 1
fi

# The Bash builtin writes the URL to Curl's stdin. Disable .curlrc and
# discard the response body and diagnostics, which could contain the URL.
if http_status="$(
  printf 'url = "%s%s"\n' "$par_url" "$object" |
    curl --disable --config - --silent --output /dev/null --write-out '%{http_code}' \
      --proto '=https,http' --upload-file "$OUT.gz" --fail --retry 3 --retry-all-errors \
      --retry-delay 1 --connect-timeout 10 --max-time 120 --retry-max-time 180 2>/dev/null
)" && [[ "$http_status" == 2[0-9][0-9] ]]; then
  printf '%s HTTP %s\n' "$object" "$http_status"
else
  printf '%s HTTP %s\n' "$object" "${http_status:-000}" >&2
  exit 1
fi
