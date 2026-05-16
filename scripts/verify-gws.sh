#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$ROOT_DIR/.env"

if [[ -f "$ENV_FILE" ]]; then
  ENV_GWS_BIN_PATH="$(grep -E '^GWS_BIN_PATH=' "$ENV_FILE" | tail -n 1 | cut -d= -f2-)"
else
  ENV_GWS_BIN_PATH=""
fi

GWS_BIN_PATH="${GWS_BIN_PATH:-${ENV_GWS_BIN_PATH:-gws}}"

if [[ "$GWS_BIN_PATH" == */* ]]; then
  if [[ ! -x "$GWS_BIN_PATH" ]]; then
    echo "gws binary not found at $GWS_BIN_PATH" >&2
    exit 1
  fi
  RESOLVED_PATH="$GWS_BIN_PATH"
else
  RESOLVED_PATH="$(command -v "$GWS_BIN_PATH" || true)"
  if [[ -z "$RESOLVED_PATH" ]]; then
    echo "gws binary not found on PATH as $GWS_BIN_PATH" >&2
    exit 1
  fi
fi

echo "gws binary: $RESOLVED_PATH"
"$RESOLVED_PATH" --help >/dev/null

if [[ -n "${GOOGLE_WORKSPACE_CLI_TOKEN:-}" ]]; then
  echo "Running Gmail smoke test..."
  GOOGLE_WORKSPACE_CLI_TOKEN="$GOOGLE_WORKSPACE_CLI_TOKEN" "$RESOLVED_PATH" gmail users messages list --params '{"userId":"me","maxResults":5}' --format json | head -c 400
  echo
else
  echo "Set GOOGLE_WORKSPACE_CLI_TOKEN to run the Gmail smoke test."
fi
