"""Legacy routes are disabled by default and use session auth when enabled."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.api import agent, parse_plan
from backend.config.config import get_settings
from backend.main import app
from backend.persistence.db import create_web_session, upsert_user_with_tokens
from backend.session import sign_session_id

CASES = [
    ("GET", "/agent/langchain", {}),
    ("POST", "/agent/respond", {"json": {"text": "request"}}),
    ("POST", "/agent/execute", {"json": {"action_type": "noop", "payload": {}}}),
    ("POST", "/agent/review", {"json": {"task_id": "task", "action_type": "noop", "decision": "approved"}}),
    ("POST", "/agent/transcribe", {"files": {"file": ("audio.webm", b"fake audio", "audio/webm")}}),
    ("POST", "/parse", {"json": {"text": "request"}}),
    ("POST", "/plan", {"json": {"text": "request"}}),
    ("POST", "/documents/summarize", {"json": {"document_query": "sample"}}),
]


@pytest.mark.parametrize(("method", "path", "options"), CASES)
def test_legacy_routes_gate_and_auth(method, path, options, monkeypatch) -> None:
    settings = get_settings()
    assert not settings.workspace_agent_legacy_enabled
    user_id = upsert_user_with_tokens(
        profile={"sub": "legacy-test", "email": "test@example.com"},
        refresh_token="fixture-refresh", access_token="fixture-access", expires_in=3600, scopes=["openid"],
    )
    cookies = {settings.session_cookie_name: sign_session_id(create_web_session(user_id))}
    signed_in = TestClient(app, cookies=cookies)
    signed_out = TestClient(app)
    assert signed_in.request(method, path, **options).status_code == 410
    assert signed_out.request(method, path, **options).status_code == 410

    monkeypatch.setattr(settings, "workspace_agent_legacy_enabled", True)
    assert signed_out.request(method, path, **options).status_code == 401

    async def fake_transcription(_file):
        return "Transcribed"

    fake_controller = SimpleNamespace(
        respond_to_email=lambda *_args, **_kwargs: {"ok": True},
        execute_suggestion=lambda *_args: {"ok": True},
        log_review_action=lambda **_kwargs: {"ok": True},
    )
    monkeypatch.setattr(agent, "_controller", lambda: fake_controller)
    monkeypatch.setattr(agent, "transcribe_audio", fake_transcription)
    monkeypatch.setattr(agent, "get_langchain_capabilities", lambda: {"available": False})
    monkeypatch.setattr(parse_plan, "get_telemetry", lambda: SimpleNamespace(log=lambda *_args, **_kwargs: None))
    monkeypatch.setattr(parse_plan, "parse_email", lambda _text: SimpleNamespace(intent_type="noop"))
    monkeypatch.setattr(parse_plan, "_serialize", lambda _value: {"ok": True})
    monkeypatch.setattr(parse_plan, "plan_from_intent", lambda *_args, **_kwargs: {"action_type": "noop"})
    monkeypatch.setattr(parse_plan, "summarize_document", lambda *_args, **_kwargs: SimpleNamespace(title="title"))
    assert signed_in.request(method, path, **options).status_code == 200
