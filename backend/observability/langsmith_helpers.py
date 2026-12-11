"""LangSmith tracing helpers with hard secret-blocklist redaction.

Phase 7 M0.3. See PHASE_7_PLAN_V3.md §H.

Design:
- No-op when LangSmith is not configured. Chat must NEVER fail because
  observability isn't set up (invariant I4).
- Hard secret blocklist always applies, regardless of TRACE_CONTENT value.
  Even TRACE_CONTENT=full does not leak access/refresh tokens, OAuth
  cookies, attachment bytes, or anything matching known API-key patterns.
- TRACE_CONTENT=redacted (default outside development) additionally
  truncates long strings to bound trace size.
- TRACE_CONTENT=off stops content from being attached at all; structural
  metadata still flows.
- Supports both modern LANGSMITH_* and legacy LANGCHAIN_* env var names.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from backend.services.google_oauth import WorkspaceReconnectRequired

_logger = logging.getLogger("workspace_chat.observability")

# langsmith is in pyproject.toml as a required dep, but the helper is built
# defensively in case future packaging changes make it optional.
try:
    from langsmith import trace as _langsmith_trace
    _LANGSMITH_AVAILABLE = True
except ImportError:  # pragma: no cover — defensive only
    _LANGSMITH_AVAILABLE = False


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def _modern_tracing_enabled() -> bool:
    return (
        os.getenv("LANGSMITH_TRACING", "").strip().lower() == "true"
        and bool(os.getenv("LANGSMITH_API_KEY", "").strip())
    )


def _legacy_tracing_enabled() -> bool:
    return (
        os.getenv("LANGCHAIN_TRACING_V2", "").strip().lower() == "true"
        and bool(os.getenv("LANGCHAIN_API_KEY", "").strip())
    )


def is_tracing_enabled() -> bool:
    """True only when langsmith is installed AND tracing+key are configured."""
    if not _LANGSMITH_AVAILABLE:
        return False
    return _modern_tracing_enabled() or _legacy_tracing_enabled()


def _project_name() -> str:
    return (
        os.getenv("LANGSMITH_PROJECT")
        or os.getenv("LANGCHAIN_PROJECT")
        or "workspace-chat"
    )


def trace_content_mode() -> str:
    """Return 'full' | 'redacted' | 'off'.

    Defaults to 'redacted' outside APP_ENV=development, 'full' inside it.
    Always returns 'off' if explicitly set.
    """
    raw = os.getenv("TRACE_CONTENT", "").strip().lower()
    if raw in ("full", "redacted", "off"):
        return raw
    return "full" if os.getenv("APP_ENV", "").strip().lower() == "development" else "redacted"


# ---------------------------------------------------------------------------
# Redaction — hard blocklist (always applied)
# ---------------------------------------------------------------------------

# Field-name blocklist. Case-insensitive match against dict keys.
SECRET_FIELD_NAMES: frozenset[str] = frozenset({
    "access_token", "refresh_token", "id_token",
    "encrypted_token", "encrypted_token_blob", "decrypted_token",
    "session_cookie", "session_secret", "oauth_state",
    "app_token_key", "app_session_secret",
    "gemini_api_key", "openai_api_key", "openrouter_api_key", "groq_api_key",
    "google_client_secret", "client_secret",
    "langsmith_api_key", "langchain_api_key",
    "authorization", "cookie",
})

# Value-pattern blocklist for free-form strings.
_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),          # OpenAI / OpenRouter style
    re.compile(r"AIza[A-Za-z0-9_-]{30,}"),         # Google API keys
    re.compile(r"ya29\.[A-Za-z0-9_-]+"),           # Google OAuth access tokens
    re.compile(r"1//0[A-Za-z0-9_-]+"),             # Google OAuth refresh tokens
    re.compile(r"lsv2_(pt|sk)_[A-Za-z0-9_]+"),     # LangSmith API keys
    re.compile(r"gho_[A-Za-z0-9]{36,}"),           # GitHub OAuth tokens
    re.compile(r"xoxb-[0-9-]+-[A-Za-z0-9]+"),      # Slack bot tokens
)

# Truncation cap when TRACE_CONTENT=redacted.
_REDACTED_STRING_CAP = 400

# Sentinel marker for raw email/MIME bodies, attachments, etc.
_BYTES_REDACTION = "<redacted: binary content>"


def _redact_secret_fields(value: Any, key: Any | None = None) -> Any:
    """Recursively replace SECRET_FIELD_NAMES values and pattern-matched strings."""
    if isinstance(key, str) and key.lower() in SECRET_FIELD_NAMES:
        return "<redacted: secret field>"
    if isinstance(value, (bytes, bytearray, memoryview)):
        return _BYTES_REDACTION
    if isinstance(value, str):
        for pat in _SECRET_VALUE_PATTERNS:
            if pat.search(value):
                return "<redacted: matches secret pattern>"
        return value
    if isinstance(value, dict):
        return {k: _redact_secret_fields(v, key=k) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_secret_fields(v) for v in value]
    return value


def _truncate_long_strings(value: Any, *, cap: int) -> Any:
    if isinstance(value, str):
        if len(value) > cap:
            return value[:cap] + f"...<truncated {len(value) - cap} chars>"
        return value
    if isinstance(value, dict):
        return {k: _truncate_long_strings(v, cap=cap) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_truncate_long_strings(v, cap=cap) for v in value]
    return value


def redact_for_trace(value: Any) -> Any:
    """Apply redaction policy + hard blocklist before sending to LangSmith.

    Use this on EVERY value that goes into span inputs/outputs/metadata
    if there's any chance it contains user content, tool results, or
    OAuth data.
    """
    mode = trace_content_mode()
    if mode == "off":
        return "<trace content disabled>"
    redacted = _redact_secret_fields(value)
    if mode == "full":
        return redacted
    return _truncate_long_strings(redacted, cap=_REDACTED_STRING_CAP)


# ---------------------------------------------------------------------------
# Span context managers
# ---------------------------------------------------------------------------

class _NullSpan:
    """No-op replacement for a real LangSmith run; used when tracing is off."""

    metadata: dict[str, Any]

    def __init__(self) -> None:
        self.metadata = {}

    def end(self, **_: Any) -> None:
        return

    def add_outputs(self, outputs: dict[str, Any]) -> None:  # pragma: no cover
        return

    def add_tags(self, tags: list[str]) -> None:  # pragma: no cover
        return


@contextmanager
def turn_span(
    *,
    session_id: str,
    user_id: str,
    name: str = "chat_turn",
    metadata: dict[str, Any] | None = None,
    tags: list[str] | None = None,
) -> Iterator[Any]:
    """Open one span per chat turn. Yields the run object (or _NullSpan).

    Always passes structural metadata (session_id, user_id). Callers may
    attach additional outputs after the body completes using
    redact_for_trace() on any user content.

    Never raises: tracing failures are swallowed so they cannot break chat.
    """
    if not is_tracing_enabled():
        yield _NullSpan()
        return

    full_metadata = {
        "session_id": session_id,
        "user_id": user_id,
        **(metadata or {}),
    }
    try:
        with _langsmith_trace(
            name=name,
            run_type="chain",
            project_name=_project_name(),
            metadata=full_metadata,
            tags=tags or [],
        ) as run:
            yield run
    except WorkspaceReconnectRequired:
        raise
    except Exception:  # pragma: no cover — tracing must not fail chat
        # Swallow silently per invariant I4 (and Codex P1.3 — observability
        # failures must never re-raise to the user).
        yield _NullSpan()


def _argv_summary(argv: list[str] | None) -> str:
    """Summarize an argv as a short string for trace metadata.

    Uses only the first 3 positional tokens — these are always service +
    resource + verb (e.g. 'gmail users messages'). Flag values are
    excluded because they can carry user content (queries, addresses,
    bodies).
    """
    if not argv:
        return ""
    positional: list[str] = []
    for token in argv:
        if token.startswith("-"):
            break
        positional.append(token)
        if len(positional) >= 3:
            break
    return " ".join(positional)


@contextmanager
def tool_span(
    *,
    tool: str,
    argv: list[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> Iterator[Any]:
    """Open a child span for a tool execution (gws_exec, remember, ...).

    Nests under whatever turn_span is currently active via langsmith's
    contextvar-based parent tracking. When tracing is disabled OR there
    is no outer span, yields a _NullSpan (still safe to .metadata[] and
    .end() against).

    Never raises. Argv is summarized to first three positional tokens
    only — flag values can carry user content.
    """
    if not is_tracing_enabled():
        yield _NullSpan()
        return

    base_metadata: dict[str, Any] = {"tool": tool}
    summary = _argv_summary(argv)
    if summary:
        base_metadata["argv_summary"] = summary
    if argv is not None:
        base_metadata["argv_len"] = len(argv)
    if metadata:
        base_metadata.update(metadata)

    try:
        with _langsmith_trace(
            name=f"tool:{tool}",
            run_type="tool",
            project_name=_project_name(),
            metadata=base_metadata,
        ) as run:
            yield run
    except WorkspaceReconnectRequired:
        raise
    except Exception:  # pragma: no cover
        yield _NullSpan()


def emit_event(name: str, *, metadata: dict[str, Any] | None = None) -> None:
    """Fire-and-forget structured observability event.

    Always logs via the python logger (so events are visible in stdout/file
    logs even when LangSmith is off). When tracing is enabled this could
    additionally attach to the active langsmith run, but doing so reliably
    from outside an open `with` block requires deeper integration than this
    helper provides today — the log line is the durable record.

    HALLUCINATION_MITIGATION_PLAN.md §5 R1 fires
    `verification_intent_gate.retry` and `verification_intent_gate.refused`.
    §5 R6 will use the same helper for `numeric_grounding.turn_summary`.

    Never raises: telemetry failures must not break chat (invariant I4).
    """
    try:
        _logger.info("observability.event", extra={
            "event": name,
            "event_metadata": metadata or {},
        })
    except Exception:  # noqa: S110  Event logger failures must never break chat (invariant I4).
        pass
