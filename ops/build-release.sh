#!/usr/bin/env bash
# Build the minimal runtime bundle for a server: backend code + built frontend
# (backend/static) + hash-locked Python deps + the gws CLI + server install files.
# No tests, docs, frontend sources or git history go to the server.
#
#   ./ops/build-release.sh [output-dir]      -> prints the tarball path
#
# Needs: git, npm, uv, curl, sha256sum.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="${1:-$ROOT/dist-release}"
GWS_VERSION="${GWS_VERSION:-v0.22.5}"
GWS_TARGET="${GWS_TARGET:-x86_64-unknown-linux-gnu}"

RELEASE="$(git -C "$ROOT" rev-parse --short HEAD)"
if [[ -n "$(git -C "$ROOT" status --porcelain -- backend frontend pyproject.toml uv.lock)" ]]; then
  RELEASE="$RELEASE-dirty"
fi

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/gwiz-$RELEASE"
mkdir -p "$PKG/bin"

# 1. Frontend build (frontend/dist)
(cd "$ROOT/frontend" && npm ci --no-audit --no-fund && npm run build) >&2

# 2. Backend code, no caches; the built SPA goes to backend/static (served at /)
tar -C "$ROOT" --exclude='__pycache__' --exclude='*.pyc' --exclude='backend/static' -cf - backend | tar -C "$PKG" -xf -
cp -r "$ROOT/frontend/dist" "$PKG/backend/static"

# 3. Locked runtime dependencies, with hashes
(cd "$ROOT" && uv export --frozen --no-dev --no-emit-project --format requirements-txt) > "$PKG/requirements.lock"

# 4. gws CLI from Google's release, checksum-verified
GWS_TGZ="google-workspace-cli-$GWS_TARGET.tar.gz"
GWS_URL="https://github.com/googleworkspace/cli/releases/download/$GWS_VERSION/$GWS_TGZ"
(
  cd "$STAGE"
  curl -fsSL "$GWS_URL" -o "$GWS_TGZ"
  curl -fsSL "$GWS_URL.sha256" -o "$GWS_TGZ.sha256"
  sha256sum -c "$GWS_TGZ.sha256" >&2
  tar -xzf "$GWS_TGZ" -C "$PKG/bin" ./gws
)

# 5. Server install files
mkdir -p "$PKG/ops"
cp "$ROOT"/ops/install.sh "$ROOT"/ops/backup-db.sh "$ROOT"/ops/*.service "$ROOT"/ops/*.timer "$ROOT"/ops/*.example "$PKG/ops/"
echo "$RELEASE" > "$PKG/RELEASE"

mkdir -p "$OUT"
tar -C "$STAGE" -czf "$OUT/gwiz-$RELEASE.tar.gz" "gwiz-$RELEASE"
echo "$OUT/gwiz-$RELEASE.tar.gz"
