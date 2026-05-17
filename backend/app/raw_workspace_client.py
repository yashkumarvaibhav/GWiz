"""Raw Google Workspace REST client — Layer 2 of the resilience ladder.

When the `gws` CLI is unavailable or fails with a binary/argv error (not an
auth error), this module attempts the same operation against Google's REST
APIs directly using the caller's OAuth access token.

Coverage is intentionally narrow: Gmail, Calendar, and Drive — the highest
traffic services. Other argv shapes return None from `dispatch`, leaving the
caller to surface the original CLI error rather than silently masking it.

Design notes
- Dispatcher pattern: argv path tokens (everything except `--params`,
  `--json`, `--format`) map to a handler.
- Handlers return `SourcedResult`; `source="rest_fallback"` flows up to the
  chat UI as a `via_fallback` marker so the user always knows which layer
  produced the data.
- This module never returns mock data. Demo data lives behind the explicit
  `WORKSPACE_DEMO_MODE` flag (see config.py) — never silent.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Literal

ResultSource = Literal["cli", "rest_fallback"]


@dataclass
class SourcedResult:
    source: ResultSource
    payload: Any
    error: str | None = None
    http_status: int | None = None

    @property
    def via_fallback(self) -> bool:
        return self.source == "rest_fallback"

    @property
    def ok(self) -> bool:
        return self.error is None


Handler = Callable[[tuple[str, ...], dict[str, Any], str], SourcedResult]


_HANDLERS: dict[tuple[str, ...], Handler] = {}


def register(path: tuple[str, ...], handler: Handler) -> None:
    _HANDLERS[path] = handler


def supported_paths() -> list[tuple[str, ...]]:
    return list(_HANDLERS.keys())


def split_argv(argv: list[str]) -> tuple[tuple[str, ...], dict[str, Any]]:
    """Split a gws argv into (path tokens, merged params dict).

    `--params <json>` (query/path parameters) and `--json <json>` (request body)
    are both consumed and merged into one dict; handlers decide which fields
    map to URL vs body based on the API spec. `--format <value>` is dropped.
    """
    path: list[str] = []
    params: dict[str, Any] = {}
    i = 0
    while i < len(argv):
        token = argv[i]
        if token in ("--params", "--json") and i + 1 < len(argv):
            try:
                parsed = json.loads(argv[i + 1])
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                params.update(parsed)
            i += 2
            continue
        if token == "--format" and i + 1 < len(argv):
            i += 2
            continue
        path.append(token)
        i += 1
    return tuple(path), params


def dispatch(argv: list[str], access_token: str) -> SourcedResult | None:
    """Look up a handler for `argv` and run it.

    Returns None if no handler is registered for this argv shape — caller
    should then surface the original CLI error so the user sees the real
    failure rather than fake success.
    """
    path, params = split_argv(argv)
    handler = _HANDLERS.get(path)
    if handler is None:
        return None
    try:
        return handler(path, params, access_token)
    except Exception as exc:
        return SourcedResult(source="rest_fallback", payload=None, error=str(exc))
