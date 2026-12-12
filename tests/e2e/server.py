"""CI-only server for the browser tests (frontend/e2e). Never shipped: releases exclude tests/.

It runs the real FastAPI app and the built SPA (backend/static) with everything external faked:
- a throwaway SQLite DB in a temp folder,
- Workspace data from the built-in demo mode (no Google calls, no gws binary),
- a dummy OAuth client (the sign-in redirect is asserted, never followed),
- a deterministic fake LLM ("E2E reply: <your message>"),
- seeded Playwright sessions for the shared app tests, sign-out, and separate
  disposable accounts for each deletion test project and retry,
- a fake Google revocation call for the deletion tests.

Usage: python tests/e2e/server.py --port 8765 --auth-dir frontend/e2e/.auth
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import secrets
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E_USER = {"sub": "e2e-user-0001", "email": "e2e.tester@example.com", "name": "E2E Tester", "picture": ""}
REPLY_PREFIX = "E2E reply:"


def configure_environment(
    port: int,
    data_dir: Path,
    *,
    invite_only: bool = False,
    invite_daily_limit: int = 6,
) -> None:
    origin = f"http://127.0.0.1:{port}"
    os.environ.update(
        {
            "APP_ENV": "test",
            "APP_BASE_URL": origin,
            "FRONTEND_BASE_URL": origin,
            "CORS_ORIGINS": origin,
            "DATABASE_PATH": str(data_dir / "e2e.db"),
            "WORKSPACE_DEMO_MODE": "true",
            "GWS_BIN_PATH": str(data_dir / "no-gws"),
            "GOOGLE_CLIENT_ID": "e2e-client-id.apps.googleusercontent.com",
            "GOOGLE_CLIENT_SECRET": "e2e-client-secret",
            "APP_TOKEN_KEY": base64.b64encode(secrets.token_bytes(32)).decode(),
            "APP_SESSION_SECRET": secrets.token_urlsafe(32),
            "OPERATOR_EMAILS": "owner@example.com,setup.operator@example.com" if invite_only else "",
            "INVITE_ONLY": "true" if invite_only else "false",
            "TOMBSTONE_PEPPER": secrets.token_urlsafe(32) if invite_only else "",
            "INVITED_DAILY_AI_LIMIT": str(invite_daily_limit),
            "CHAT_PLANNER_MODE": "off",
            "LANGSMITH_TRACING": "false",
            "TRACE_CONTENT": "off",
        }
    )
    # Real provider keys must never reach the browser tests.
    for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "VERTEX_API_KEY", "OPENROUTER_API_KEY", "GROQ_API_KEY",
                "OPENAI_API_KEY", "LANGSMITH_API_KEY", "GOOGLE_WORKSPACE_ACCESS_TOKEN", "WORKSPACE_ACCESS_TOKEN"):
        os.environ[key] = ""


def install_fake_llm() -> None:
    from google.genai import types

    from backend.llm import providers

    class FakeProvider:
        """Answers every chat turn with a fixed prefix plus the user's last message; no tool calls."""

        def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):
            last_user = ""
            for content in contents:
                if content.role == "user":
                    text = "".join(part.text or "" for part in (content.parts or []))
                    if text.strip():
                        last_user = text.strip()
            text = f"{REPLY_PREFIX} {last_user}" if last_user else REPLY_PREFIX
            return providers.LLMResponse(
                text=text,
                model_content=types.Content(role="model", parts=[types.Part(text=text)]),
            )

        def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
            raise providers.ProviderUnavailableError("The e2e fake provider has no structured output")

    fake = FakeProvider()
    modules = ["backend.llm.providers", "backend.chat_engine", "backend.core.action_classifier",
               "backend.agents.planner", "backend.agents.planner_graph"]
    for name in modules:
        module = __import__(name, fromlist=["get_llm_provider"])
        if hasattr(module, "get_llm_provider"):
            module.get_llm_provider = lambda: fake


def seed_sessions(auth_dir: Path) -> None:
    from backend.config.config import get_settings
    from backend.persistence.db import connect, create_web_session, initialize_database, upsert_user_with_tokens
    from backend.session import sign_session_id

    settings = get_settings()
    initialize_database()

    def seed_user(profile: dict[str, str], *, scopes: list[str] | None = None) -> str:
        return upsert_user_with_tokens(
            profile=profile,
            refresh_token=f"e2e-refresh-{profile['sub']}",
            access_token=f"e2e-access-{profile['sub']}",
            expires_in=3600,
            scopes=settings.base_scopes if scopes is None else scopes,
        )

    def write_state(name: str, user_id: str) -> None:
        cookie = {
            "name": settings.session_cookie_name,
            "value": sign_session_id(create_web_session(user_id)),
            "domain": "127.0.0.1",
            "path": "/",
            "expires": -1,
            "httpOnly": True,
            "secure": False,
            "sameSite": "Lax",
        }
        (auth_dir / name).write_text(json.dumps({"cookies": [cookie], "origins": []}, indent=2))

    auth_dir.mkdir(parents=True, exist_ok=True)
    user_id = seed_user(E2E_USER)
    for name in ("user.json", "signout.json"):
        write_state(name, user_id)

    legacy_id = seed_user(
        {"sub": "legacy-scope", "email": "older-permissions@example.com", "name": "Workspace Tester", "picture": ""},
        scopes=["openid", "email", "profile", "https://mail.google.com/"],
    )
    write_state("legacy-scope.json", legacy_id)

    alias_id = seed_user(
        {"sub": "scope-alias", "email": "scope-alias@example.com", "name": "Workspace Tester", "picture": ""},
    )
    # Bypass the canonicalizing writer to represent a database created before the fix.
    stored_scopes = ",".join(settings.base_scopes).replace(
        "classroom.coursework.me.readonly", "classroom.student-submissions.me.readonly"
    ).replace("classroom.coursework.students.readonly", "classroom.student-submissions.students.readonly")
    with closing(connect()) as connection, connection:
        connection.execute("UPDATE user_tokens SET scopes_csv = ? WHERE user_id = ?", (stored_scopes, alias_id))
    write_state("scope-alias.json", alias_id)

    for project in ("desktop-1280", "mobile-360"):
        for retry in range(2):
            account = f"delete-{project}-{retry}"
            user_id = seed_user({
                "sub": account, "email": f"{account}@example.com", "name": "Deletion Tester", "picture": "",
            })
            write_state(f"{account}.json", user_id)


def install_fake_revoke(*, allow_fake_oauth: bool = False) -> None:
    from backend.api import auth

    def revoke(token: str) -> None:
        if token.startswith("e2e-refresh-delete-"):
            return
        if allow_fake_oauth and token.startswith("fake-refresh-"):
            return
        raise RuntimeError("Expected a disposable browser test account")

    auth.revoke_google_token = revoke


def install_fake_google_oauth() -> None:
    from backend.api import auth
    from backend.config.config import get_settings
    from backend.services import google_oauth

    async def fake_exchange(code: str, *, redirect_uri: str | None = None) -> dict:
        tag = (code or "e2e-google").strip()
        return {
            "access_token": f"fake-access-{tag}",
            "refresh_token": f"fake-refresh-{tag}",
            "expires_in": 3600,
            "scope": " ".join(get_settings().base_scopes),
        }

    async def fake_userinfo(access_token: str) -> dict:
        tag = access_token.removeprefix("fake-access-").strip() or "e2e-google"
        if tag == "unverified":
            return {
                "sub": "sub-unverified",
                "email": "unverified@example.com",
                "name": "Unverified User",
                "email_verified": False,
                "picture": "",
            }
        return {
            "sub": f"sub-{tag}",
            "email": f"{tag}@example.com",
            "name": tag.replace("-", " ").replace(".", " ").title(),
            "email_verified": True,
            "picture": "",
        }

    auth.exchange_code_for_tokens = fake_exchange
    auth.fetch_google_userinfo = fake_userinfo
    google_oauth.exchange_code_for_tokens = fake_exchange
    google_oauth.fetch_google_userinfo = fake_userinfo


def seed_invite_only_state(auth_dir: Path) -> None:
    import time
    from pydantic import SecretStr

    from backend.api.access import digest, password_hash
    from backend.config.config import get_settings
    from backend.persistence.db import (
        connect,
        delete_web_session,
        initialize_database,
        upsert_user_with_tokens,
        utc_now,
    )
    from backend.session import sign_session_id

    settings = get_settings()
    initialize_database()
    now = int(time.time())
    now_iso = utc_now()

    def create_invite_session(account_id: str) -> str:
        sid = secrets.token_urlsafe(32)
        with closing(connect()) as connection, connection:
            connection.execute(
                """INSERT INTO web_sessions(id,user_id,created_at,last_seen_at,session_version)
                   SELECT ?,id,?,?,session_version FROM users WHERE id=?""",
                (sid, now_iso, now_iso, account_id),
            )
        return sid

    def write_state(name: str, session_id: str) -> None:
        cookie = {
            "name": settings.session_cookie_name,
            "value": sign_session_id(session_id),
            "domain": "127.0.0.1",
            "path": "/",
            "expires": -1,
            "httpOnly": True,
            "secure": settings.session_cookie_secure,
            "sameSite": "Lax",
        }
        (auth_dir / name).write_text(json.dumps({"cookies": [cookie], "origins": []}, indent=2))

    auth_dir.mkdir(parents=True, exist_ok=True)

    owner_hash = password_hash(SecretStr("Correct-Owner-Pass123"))
    owner_id = "e2e-acct-owner"
    setup_owner_id = "e2e-acct-setup"

    with closing(connect()) as connection, connection:
        connection.execute(
            "INSERT INTO users(id,user_id,password_hash,created_at) VALUES(?,?,?,?)",
            (owner_id, "yash.owner", owner_hash, now_iso),
        )
        connection.execute(
            "INSERT INTO users(id,created_at) VALUES(?,?)",
            (setup_owner_id, now_iso),
        )

    owner_sid = create_invite_session(owner_id)
    upsert_user_with_tokens(
        profile={
            "sub": "e2e-owner-0001",
            "email": "owner@example.com",
            "name": "Yash Kumar",
            "email_verified": True,
            "picture": "",
        },
        refresh_token="fake-refresh-owner",
        access_token="fake-access-owner",
        expires_in=3600,
        scopes=settings.base_scopes,
        login_session=owner_sid,
    )
    setup_sid = create_invite_session(setup_owner_id)
    upsert_user_with_tokens(
        profile={
            "sub": "e2e-owner-setup",
            "email": "setup.operator@example.com",
            "name": "Setup Owner",
            "email_verified": True,
            "picture": "",
        },
        refresh_token="fake-refresh-setup-owner",
        access_token="fake-access-setup-owner",
        expires_in=3600,
        scopes=settings.base_scopes,
        login_session=setup_sid,
    )
    delete_web_session(setup_sid)

    with closing(connect()) as connection, connection:
        connection.execute(
            "INSERT OR REPLACE INTO password_resets VALUES(?,?,?)",
            (digest("e2e-owner-setup-token"), setup_owner_id, now + 86400),
        )
        connection.execute(
            """INSERT OR REPLACE INTO invites(id,token_hash,inviter,label,note,created_at,expires_at,max_uses,revoked)
               VALUES(?,?,?,?,?,?,?,?,0)""",
            ("inv-open-e2e", digest("e2e-open-invite"), "Yash", "For Sam", "try asking it to clean up your inbox", now - 60, now + 7 * 86400, 5),
        )
        connection.execute(
            """INSERT OR REPLACE INTO invites(id,token_hash,inviter,label,note,created_at,expires_at,max_uses,revoked)
               VALUES(?,?,?,?,?,?,?,?,0)""",
            ("inv-expired-e2e", digest("e2e-expired-invite"), "Yash", "Old link", "", now - 10 * 86400, now - 60, 1),
        )
        connection.execute(
            """INSERT OR REPLACE INTO invites(id,token_hash,inviter,label,note,created_at,expires_at,max_uses,revoked)
               VALUES(?,?,?,?,?,?,?,?,0)""",
            ("inv-used-e2e", digest("e2e-used-invite"), "Yash", "Used link", "", now - 3600, now + 7 * 86400, 1),
        )
        connection.execute("DELETE FROM invite_uses WHERE invite_id = ?", ("inv-used-e2e",))
        connection.execute("INSERT INTO invite_uses VALUES(?,?,?)", ("inv-used-e2e", owner_id, now - 60))

    write_state("owner.json", owner_sid)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--auth-dir", type=Path, required=True)
    parser.add_argument("--invite-only", action="store_true")
    parser.add_argument("--invite-daily-limit", type=int, default=6)
    args = parser.parse_args()

    if not (ROOT / "backend" / "static" / "index.html").is_file():
        sys.exit("backend/static/index.html is missing: build the frontend and copy frontend/dist to backend/static.")

    configure_environment(
        args.port,
        Path(tempfile.mkdtemp(prefix="gwiz-e2e-invite-" if args.invite_only else "gwiz-e2e-")),
        invite_only=args.invite_only,
        invite_daily_limit=args.invite_daily_limit,
    )
    sys.path.insert(0, str(ROOT))
    install_fake_llm()
    if args.invite_only:
        seed_invite_only_state(args.auth_dir.resolve())
        install_fake_google_oauth()
        install_fake_revoke(allow_fake_oauth=True)
    else:
        seed_sessions(args.auth_dir.resolve())
        install_fake_revoke()

    import uvicorn

    from backend.main import app

    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
