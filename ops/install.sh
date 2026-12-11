#!/usr/bin/env bash
# Install or upgrade GWiz on an Ubuntu server from an extracted release folder.
# Idempotent; safe to rerun. Run as root from anywhere:
#
#   sudo ./gwiz-<release>/ops/install.sh
#
# Layout it maintains:
#   /opt/gwiz/app -> releases/<release>   read-only code (backend + built SPA)
#   /opt/gwiz/venv                        Python env from requirements.lock
#   /opt/gwiz/data                        SQLite DB + uploads (service user only)
#   /opt/gwiz/backups                     daily DB snapshots, 14 days kept
#   /opt/gwiz/bin/gws                     Google Workspace CLI
#   /etc/gwiz/gwiz.env                    configuration and secrets (you create it)
#   /etc/cloudflared/gwiz.yml + <id>.json Cloudflare Tunnel (you create them)
set -euo pipefail

[[ "$(id -u)" == 0 ]] || { echo "Run as root (sudo)." >&2; exit 1; }

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HERE="$SRC/ops"
RELEASE="$(cat "$SRC/RELEASE")"
BASE=/opt/gwiz

if [[ ! -f /etc/gwiz/gwiz.env ]]; then
  echo "Missing /etc/gwiz/gwiz.env. Create it from $HERE/gwiz.env.example first." >&2
  exit 1
fi

# 1. OS packages: Python venv support, and cloudflared from Cloudflare's apt repo
export DEBIAN_FRONTEND=noninteractive
if ! dpkg -s python3-venv >/dev/null 2>&1; then
  apt-get update -q && apt-get install -y -q python3-venv
fi
if ! command -v cloudflared >/dev/null 2>&1; then
  install -d -m 0755 /usr/share/keyrings
  curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
  echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
    > /etc/apt/sources.list.d/cloudflared.list
  apt-get update -q && apt-get install -y -q cloudflared
fi

# 2. Service users and folders
id gwiz >/dev/null 2>&1 || useradd --system --home-dir "$BASE/home" --shell /usr/sbin/nologin gwiz
id cloudflared >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin cloudflared
install -d -o root -g root -m 0755 "$BASE" "$BASE/releases" "$BASE/bin"
install -d -o gwiz -g gwiz -m 0700 "$BASE/data" "$BASE/home" "$BASE/backups"
install -d -o root -g gwiz -m 0750 /etc/gwiz
chown root:gwiz /etc/gwiz/gwiz.env
chmod 0640 /etc/gwiz/gwiz.env

# 3. Release code, owned by root so the service cannot modify it
DEST="$BASE/releases/$RELEASE"
rm -rf "$DEST"
mkdir -p "$DEST"
cp -a "$SRC/backend" "$SRC/requirements.lock" "$SRC/RELEASE" "$DEST/"
chown -R root:root "$DEST"
chmod -R u+rwX,go+rX,go-w "$DEST"

# 4. Python environment (hash-checked) and bytecode for faster cold starts
[[ -x "$BASE/venv/bin/python" ]] || python3 -m venv "$BASE/venv"
"$BASE/venv/bin/pip" install -q --upgrade pip
"$BASE/venv/bin/pip" install -q --require-hashes -r "$DEST/requirements.lock"
"$BASE/venv/bin/python" -m compileall -q "$DEST/backend"

# 5. Helpers
[[ -f "$SRC/bin/gws" ]] && install -m 0755 "$SRC/bin/gws" "$BASE/bin/gws"
install -m 0755 "$HERE/backup-db.sh" "$BASE/bin/backup-db.sh"

# 6. systemd units
install -m 0644 "$HERE/gwiz.service" "$HERE/gwiz-tunnel.service" \
  "$HERE/gwiz-backup.service" "$HERE/gwiz-backup.timer" /etc/systemd/system/
systemctl daemon-reload

# 7. Switch the live release atomically, then (re)start
ln -sfn "$DEST" "$BASE/app.new"
mv -T "$BASE/app.new" "$BASE/app"
systemctl enable --now gwiz-backup.timer
systemctl enable gwiz.service
systemctl restart gwiz.service

if [[ -f /etc/cloudflared/gwiz.yml ]]; then
  chown -R root:cloudflared /etc/cloudflared
  chmod 0750 /etc/cloudflared
  chmod 0640 /etc/cloudflared/*
  systemctl enable gwiz-tunnel.service
  systemctl restart gwiz-tunnel.service
else
  echo "No /etc/cloudflared/gwiz.yml yet; tunnel not started (see $HERE/cloudflared.yml.example)."
fi

# Keep the three newest releases for rollback
find "$BASE/releases" -mindepth 1 -maxdepth 1 ! -name '.*' -printf '%T@ %p\0' \
  | sort -z -k1,1nr | tail -z -n +4 | cut -z -d ' ' -f 2- | xargs -0r rm -rf --

echo "GWiz $RELEASE installed. Check: systemctl status gwiz gwiz-tunnel; curl -s 127.0.0.1:8002/health"
