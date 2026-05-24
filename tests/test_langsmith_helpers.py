"""Unit tests for backend/observability/langsmith_helpers.py.

Phase 7 M0.3. Verifies:
- No-op behavior when LangSmith is not configured (chat never breaks).
- Hard secret blocklist applies regardless of TRACE_CONTENT.
- Truncation kicks in for TRACE_CONTENT=redacted.
- 'off' suppresses content entirely.
- 'full' keeps content but still applies the blocklist.
"""

from __future__ import annotations

import os
from unittest import mock

import pytest

from backend.observability.langsmith_helpers import (
    SECRET_FIELD_NAMES,
    is_tracing_enabled,
    redact_for_trace,
    trace_content_mode,
    turn_span,
)


@pytest.fixture(autouse=True)
def _clean_env():
    """Ensure LangSmith env vars don't leak between tests."""
    keys = [
        "LANGSMITH_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT",
        "LANGCHAIN_TRACING_V2", "LANGCHAIN_API_KEY", "LANGCHAIN_PROJECT",
        "TRACE_CONTENT", "APP_ENV",
    ]
    saved = {k: os.environ.get(k) for k in keys}
    for k in keys:
        os.environ.pop(k, None)
    yield
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


# ---------------------------------------------------------------------------
# is_tracing_enabled / trace_content_mode
# ---------------------------------------------------------------------------

def test_tracing_disabled_by_default() -> None:
    assert is_tracing_enabled() is False


def test_tracing_requires_both_flag_and_key_modern() -> None:
    os.environ["LANGSMITH_TRACING"] = "true"
    assert is_tracing_enabled() is False  # no key yet
    os.environ["LANGSMITH_API_KEY"] = "lsv2_pt_test"
    assert is_tracing_enabled() is True


def test_tracing_requires_both_flag_and_key_legacy() -> None:
    os.environ["LANGCHAIN_TRACING_V2"] = "true"
    assert is_tracing_enabled() is False
    os.environ["LANGCHAIN_API_KEY"] = "lsv2_pt_test"
    assert is_tracing_enabled() is True


def test_trace_content_mode_explicit_values() -> None:
    for mode in ("full", "redacted", "off"):
        os.environ["TRACE_CONTENT"] = mode
        assert trace_content_mode() == mode


def test_trace_content_mode_default_in_dev_is_full() -> None:
    os.environ["APP_ENV"] = "development"
    assert trace_content_mode() == "full"


def test_trace_content_mode_default_outside_dev_is_redacted() -> None:
    os.environ["APP_ENV"] = "production"
    assert trace_content_mode() == "redacted"


# ---------------------------------------------------------------------------
# Hard secret blocklist (always applies)
# ---------------------------------------------------------------------------

def test_secret_field_names_are_redacted_in_full_mode() -> None:
    os.environ["TRACE_CONTENT"] = "full"
    payload = {
        "user": "alice",
        "access_token": "ya29.real-token-value",
        "refresh_token": "1//0not-real-but-pattern-matches-anyway",
        "nested": {"client_secret": "GOCSPX-secret"},
    }
    result = redact_for_trace(payload)
    assert result["user"] == "alice"
    assert result["access_token"] == "<redacted: secret field>"
    assert result["refresh_token"] == "<redacted: secret field>"
    assert result["nested"]["client_secret"] == "<redacted: secret field>"


def test_secret_field_names_redacted_case_insensitively() -> None:
    os.environ["TRACE_CONTENT"] = "full"
    result = redact_for_trace({"Access_Token": "x", "ID_TOKEN": "y", "Authorization": "Bearer z"})
    for v in result.values():
        assert v == "<redacted: secret field>"


def test_secret_pattern_strings_are_redacted_in_full_mode() -> None:
    os.environ["TRACE_CONTENT"] = "full"
    cases = {
        "openai": "the key is sk-proj-abcdefghijklmnopqrstuvwxyz123456",
        "google_api": "config has AIzaSyABCDEFGHIJKLMNOPQRSTUVWXYZ123456",
        "google_oauth_access": "tok = ya29.A0AfH6SMBxyz123abc",
        "google_oauth_refresh": "rt = 1//0gABCabc1234567890xyz",
        "langsmith": "saved lsv2_pt_abcdef123456_more",
    }
    for label, raw in cases.items():
        out = redact_for_trace(raw)
        assert out == "<redacted: matches secret pattern>", f"{label} leaked: {out!r}"


def test_bytes_are_redacted() -> None:
    os.environ["TRACE_CONTENT"] = "full"
    result = redact_for_trace({"attachment": b"\x89PNG\r\n\x1a\n..." })
    assert result["attachment"] == "<redacted: binary content>"


def test_blocklist_applies_in_redacted_mode_too() -> None:
    os.environ["TRACE_CONTENT"] = "redacted"
    out = redact_for_trace({"access_token": "anything"})
    assert out["access_token"] == "<redacted: secret field>"


# ---------------------------------------------------------------------------
# Truncation in 'redacted' mode
# ---------------------------------------------------------------------------

def test_long_strings_truncated_in_redacted_mode() -> None:
    os.environ["TRACE_CONTENT"] = "redacted"
    long_text = "x" * 1200
    out = redact_for_trace(long_text)
    assert out.startswith("x" * 400)
    assert "truncated 800 chars" in out


def test_long_strings_not_truncated_in_full_mode() -> None:
    os.environ["TRACE_CONTENT"] = "full"
    long_text = "x" * 1200
    out = redact_for_trace(long_text)
    assert out == long_text


def test_off_mode_suppresses_content_entirely() -> None:
    os.environ["TRACE_CONTENT"] = "off"
    out = redact_for_trace({"user_prompt": "anything sensitive"})
    assert out == "<trace content disabled>"


# ---------------------------------------------------------------------------
# turn_span no-op behavior (chat must NEVER fail because LangSmith is off)
# ---------------------------------------------------------------------------

def test_turn_span_no_op_when_disabled_yields_null_span() -> None:
    with turn_span(session_id="s", user_id="u") as span:
        assert span is not None
        # null span supports .metadata and .end() without raising
        span.metadata["x"] = 1
        span.end(outputs={"y": 2})


def test_turn_span_no_op_does_not_raise_on_arbitrary_metadata() -> None:
    with turn_span(session_id="s", user_id="u", metadata={"k": "v"}) as span:
        span.metadata["another"] = "thing"
    # if we got here, no exception was raised — that's the contract


def test_secret_field_names_includes_workspace_specific_keys() -> None:
    # Spec: PHASE_7_PLAN_V3 §H.2 secret blocklist.
    expected = {
        "access_token", "refresh_token",
        "encrypted_token", "decrypted_token",
        "session_cookie", "oauth_state",
        "app_token_key", "app_session_secret",
        "gemini_api_key", "openai_api_key", "openrouter_api_key", "groq_api_key",
        "google_client_secret", "langsmith_api_key", "langchain_api_key",
    }
    missing = expected - SECRET_FIELD_NAMES
    assert not missing, f"missing from blocklist: {missing}"
