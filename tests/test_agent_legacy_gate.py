"""Tests for the WORKSPACE_AGENT_LEGACY_ENABLED flag on /agent/* routes.

Phase 7 M0.7. Verifies:
- /agent/respond, /agent/execute, /agent/review, /agent/langchain return
  HTTP 410 by default (flag off).
- /agent/transcribe is NOT gated — it's a separate Whisper endpoint and
  must remain available regardless of the legacy flag.
- When WORKSPACE_AGENT_LEGACY_ENABLED=true the four legacy routes are
  reachable (they may still return errors from missing OPENAI_API_KEY or
  similar runtime config, but specifically NOT 410).
"""

from __future__ import annotations

import io
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.config.config import get_settings
from backend.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset_legacy_flag(monkeypatch: pytest.MonkeyPatch):
    """Ensure each test sees a known starting flag value."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


# ---------------------------------------------------------------------------
# Default (flag off) — four routes return 410
# ---------------------------------------------------------------------------


def test_agent_langchain_returns_410_by_default(client: TestClient) -> None:
    response = client.get("/agent/langchain")
    assert response.status_code == 410
    assert "legacy" in response.json()["detail"].lower()


def test_agent_respond_returns_410_by_default(client: TestClient) -> None:
    response = client.post(
        "/agent/respond",
        json={"text": "anything"},
    )
    assert response.status_code == 410


def test_agent_execute_returns_410_by_default(client: TestClient) -> None:
    response = client.post(
        "/agent/execute",
        json={"action_type": "noop", "payload": {}},
    )
    assert response.status_code == 410


def test_agent_review_returns_410_by_default(client: TestClient) -> None:
    response = client.post(
        "/agent/review",
        json={"task_id": "t1", "action_type": "noop", "decision": "approved"},
    )
    assert response.status_code == 410


# ---------------------------------------------------------------------------
# /agent/transcribe is NEVER gated (Codex caveat 3, PHASE-07.21)
# ---------------------------------------------------------------------------


def test_agent_transcribe_is_NOT_gated_by_legacy_flag(client: TestClient) -> None:
    """/agent/transcribe must remain available even when the legacy flag
    is off. It's a standalone Whisper endpoint with no AgentController
    dependency. A 410 here would silently kill voice transcription.

    Note: without OPENAI_API_KEY, the endpoint returns 500. We only
    assert NOT 410 (and not 404, in case future routing changes).
    """
    fake_audio = io.BytesIO(b"fake-audio-bytes")
    response = client.post(
        "/agent/transcribe",
        files={"file": ("audio.webm", fake_audio, "audio/webm")},
    )
    assert response.status_code != 410, (
        f"/agent/transcribe MUST NOT be gated by WORKSPACE_AGENT_LEGACY_ENABLED "
        f"(got {response.status_code}). See DECISIONS_LOG PHASE-07.21."
    )
    assert response.status_code != 404
    # Will be 500 (no OPENAI_API_KEY) or 200 (if configured) — both acceptable
    # for this test; the contract here is purely "not 410, not 404".


# ---------------------------------------------------------------------------
# Flag-on path — routes are reachable (may still error for other reasons)
# ---------------------------------------------------------------------------


def test_agent_langchain_reachable_when_flag_enabled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the flag is on, /agent/langchain returns the capabilities dict.
    May report LangChain as unavailable if langchain-openai isn't installed,
    but the route itself must respond 200 (not 410)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "workspace_agent_legacy_enabled", True, raising=True)
    response = client.get("/agent/langchain")
    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload, dict)
    assert "available" in payload


def test_legacy_routes_no_longer_410_when_flag_enabled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All four legacy routes must NOT return 410 when the flag is on.
    They may return other errors (500 / 422 / 404 etc.) depending on
    payload, but specifically NOT 410."""
    settings = get_settings()
    monkeypatch.setattr(settings, "workspace_agent_legacy_enabled", True, raising=True)

    cases = [
        ("get", "/agent/langchain", None),
        ("post", "/agent/respond", {"text": "anything"}),
        ("post", "/agent/execute", {"action_type": "noop", "payload": {}}),
        ("post", "/agent/review",
         {"task_id": "t1", "action_type": "noop", "decision": "approved"}),
    ]
    for method, path, body in cases:
        if method == "get":
            response = client.get(path)
        else:
            response = client.post(path, json=body)
        assert response.status_code != 410, f"{method.upper()} {path} returned 410 with flag on"
