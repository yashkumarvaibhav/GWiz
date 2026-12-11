from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def production_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_TOKEN_KEY", base64.b64encode(bytes(range(32))).decode())
    monkeypatch.setenv("APP_SESSION_SECRET", "test-session-signing-value")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        pytest.param("APP_TOKEN_KEY", "", id="missing-key"),
        pytest.param("APP_TOKEN_KEY", "invalid-key!", id="invalid-base64"),
        pytest.param(
            "APP_TOKEN_KEY", "!" + base64.b64encode(bytes(32)).decode(), id="base64-with-invalid-character"
        ),
        pytest.param("APP_TOKEN_KEY", base64.b64encode(bytes(31)).decode(), id="wrong-key-length"),
        pytest.param("APP_SESSION_SECRET", "", id="missing-session-secret"),
        pytest.param("APP_SESSION_SECRET", " ", id="blank-session-secret"),
        pytest.param("APP_SESSION_SECRET", "change-this-session-secret", id="default-session-secret"),
        pytest.param("GOOGLE_CLIENT_ID", "", id="missing-google-client-id"),
        pytest.param("GOOGLE_CLIENT_SECRET", "", id="missing-google-client-secret"),
    ],
)
def test_production_startup_refuses_unsafe_config(
    production_env: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, variable: str, value: str
) -> None:
    database_path = tmp_path / "uninitialized.db"
    monkeypatch.setenv("DATABASE_PATH", str(database_path))
    monkeypatch.setenv(variable, value)

    with pytest.raises(RuntimeError, match=rf"^{variable}\b") as error, TestClient(app):
        pytest.fail("Startup accepted unsafe production settings")

    if value.strip():
        assert value not in str(error.value)
    assert not database_path.exists()


@pytest.mark.parametrize(
    "key",
    [
        pytest.param(base64.b64encode(bytes([255]) * 32).decode(), id="standard-base64"),
        pytest.param(base64.urlsafe_b64encode(bytes([255]) * 32).decode().rstrip("="), id="unpadded-urlsafe-base64"),
    ],
)
def test_production_startup_accepts_valid_config(
    production_env: None, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv("APP_TOKEN_KEY", key)

    with TestClient(app) as client:
        assert client.get("/").status_code == 200


@pytest.mark.parametrize("app_env", ["development", "test"])
def test_nonproduction_startup_still_accepts_development_defaults(
    monkeypatch: pytest.MonkeyPatch, app_env: str
) -> None:
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("APP_TOKEN_KEY", "")
    monkeypatch.setenv("APP_SESSION_SECRET", "change-this-session-secret")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "")

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
