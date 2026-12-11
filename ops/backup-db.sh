#!/usr/bin/env bash
# Consistent online snapshot of the GWiz SQLite DB (safe while the app runs).
# Keeps 14 daily gzipped copies in /opt/gwiz/backups.
set -euo pipefail

SRC="${GWIZ_DB:-/opt/gwiz/data/workspace-chat.db}"
DEST="${GWIZ_BACKUPS:-/opt/gwiz/backups}"
[[ -f "$SRC" ]] || exit 0

OUT="$DEST/workspace-chat-$(date +%F).db"
/opt/gwiz/venv/bin/python - "$SRC" "$OUT" <<'PY'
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
