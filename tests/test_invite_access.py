import json
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from argon2 import PasswordHasher
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main, setup_account
from backend.api import access, actions, auth, sessions
from backend.chat_engine import TurnResult
from backend.config.config import get_settings
from backend.core.action_classifier import ThreadScanOut, ThreadInsight
from backend.legal import TERMS_VERSION
from backend.persistence.db import connect, create_web_session, initialize_database, upsert_user_with_tokens
from backend.services import action_scanner as scanner
from backend.services.usage import usage
from backend.session import sign_session_id

SITE = "https://test.example"
PASSWORD = secrets.token_urlsafe(20)


def browser():
    return TestClient(main.app, base_url=SITE, headers={"origin": SITE}, follow_redirects=False)


def credentials(name="priya.r", password=PASSWORD):
    return {"user_id": name, "password": password}


def signup_data(*args, **kwargs):
    return dict(credentials(*args, **kwargs), accept_terms=True)


@pytest.fixture
def owner(monkeypatch, capsys):
    s = get_settings()
    s.app_base_url = s.frontend_base_url = SITE
    s.operator_emails = "owner@example.org"
    s.app_session_secret = secrets.token_urlsafe()
    s.tombstone_pepper = secrets.token_urlsafe()
    s.google_client_id = s.google_client_secret = "fixture"
    account = upsert_user_with_tokens(
        profile={"sub": "owner", "email": s.operator_emails, "name": "Yash V"},
        refresh_token="fixture",
        access_token="fixture",
        expires_in=600,
        scopes=["openid"],
    )
    client = browser()
    client.cookies.set(s.session_cookie_name, sign_session_id(create_web_session(account)), domain="test.example")
    s.invite_only = True
    initialize_database()
    assert client.get("/auth/me").status_code == 401
    monkeypatch.setattr(sys, "argv", ["setup", s.operator_emails])
    setup_account.main()
    token = capsys.readouterr().out.strip().split("#reset=")[1]
    assert client.post("/auth/reset/check", json={"token": token}).json() == {"needs_user_id": True}
    payload = dict(credentials("owner"), token=token)
    assert client.post("/auth/reset", json=payload).status_code == 200
    assert client.post("/auth/reset/check", json={"token": token}).status_code == 400
    assert client.post("/auth/reset", json=payload).status_code == 400
    assert client.post("/auth/signin", json=credentials("owner")).status_code == 200
    assert client.get("/auth/me").json()["is_operator"] is True
    assert client.get("/auth/me").json()["invite_only"] is True
    assert client.get("/operator/stats").json()["google_accounts"] == 1
    return client


def invite(owner, n=1):
    response = owner.post("/operator/invites", json={"label": "private", "note": "Hello", "max_uses": n})
    assert response.status_code == 201
    data = response.json()
    assert data["link"] in data["email_text"] and "private" not in data["email_text"]
    return data


def invited(link):
    client = browser()
    result = client.get(link)
    assert result.headers["location"] == SITE + "/?invite=open"
    cookie = result.headers["set-cookie"]
    assert all(word in cookie for word in ("HttpOnly", "Secure", "SameSite=lax", "Max-Age=1800"))
    return client


@pytest.fixture
def member(owner):
    client = invited(invite(owner)["link"])
    result = client.post("/auth/signup", json=signup_data())
    assert result.status_code == 201
    return client


def test_consent(owner):
    assert owner.get("/auth/usage").json()["terms_current"] is False
    client = invited(invite(owner)["link"])
    for extra in ({}, {"accept_terms": False}):
        response = client.post("/auth/signup", json=credentials() | extra)
        assert response.status_code == 422
        assert response.json()["detail"] == {"code": "terms_required"}
    assert client.post("/auth/signup", json=credentials() | {"accept_terms": 1}).status_code == 422
    assert client.post("/auth/signup", json=signup_data()).status_code == 201
    assert client.get("/auth/usage").json()["terms_current"] is True
    initialize_database()
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE user_id='priya.r'").fetchone()
        assert row["terms_accepted_at"] == row["created_at"]
        assert row["terms_version"] == TERMS_VERSION
        db.execute("UPDATE users SET terms_version='older' WHERE user_id='priya.r'")
    assert client.get("/auth/usage").json()["terms_current"] is False


def test_off():
    assert not get_settings().invite_only
    assert browser().get("/auth/config").json() == {"invite_only": False}
    assert browser().get("/auth/invite").status_code == 404
    assert browser().post("/auth/signup", json=credentials()).status_code == 404
    assert browser().post("/auth/reset/check", json={"token": "x"}).status_code == 404
    assert browser().post("/auth/logout", headers={"origin": "null"}).status_code == 204


def test_origins_and_invites(owner):
    client = browser()
    assert client.get("/auth/google/login").headers["location"] == SITE + "/?signin=1"
    assert client.post("/auth/signup", json=signup_data()).status_code == 403
    assert client.post("/auth/availability", json=credentials()).status_code == 403
    assert owner.post("/auth/logout", headers={"origin": SITE + ".evil"}).status_code == 403
    assert TestClient(main.app).post("/auth/logout").status_code == 403
    for bad in ({"note": "x" * 281}, {"days": 1}, {"max_uses": 21}, {"max_uses": 0}):
        assert owner.post("/operator/invites", json={"label": "l", **bad}).status_code == 422
    for flag in ("expired", "revoked"):
        data = invite(owner)
        client = invited(data["link"])
        assert client.get("/auth/invite").json() == dict(
            inviter="Yash", note="Hello", expires_at=data["expires_at"], max_uses=1
        )
        raw = data["link"].split("/")[-1]
        assert raw not in owner.get("/operator/invites").text
        with connect() as db:
            assert db.execute("SELECT token_hash FROM invites WHERE id=?", (data["id"],)).fetchone()[
                0
            ] == access.digest(raw)
        if flag == "expired":
            with connect() as db:
                db.execute("UPDATE invites SET expires_at=0 WHERE id=?", (data["id"],))
        else:
            assert owner.post(f"/operator/invites/{data['id']}/revoke").status_code == 200
        assert client.post("/auth/signup", json=signup_data()).status_code == 403
        assert client.get("/auth/invite").status_code == 403
        assert client.get(data["link"]).headers["location"].endswith("expired" if flag == "expired" else "invalid")
    assert {i["status"] for i in owner.get("/operator/invites").json()} == {"expired", "revoked"}


def test_race(owner, monkeypatch):
    data = invite(owner)
    clients = [invited(data["link"]) for _ in range(2)]
    barrier = Barrier(2)
    original = access.password_hash

    def rendezvous(value):
        result = original(value)
        barrier.wait(timeout=10)
        return result

    monkeypatch.setattr(access, "password_hash", rendezvous)

    def signup(i):
        return clients[i].post("/auth/signup", json=signup_data(f"user{i}")).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(signup, range(2))) == [201, 403]
    assert browser().get(data["link"]).headers["location"].endswith("used")
    row = owner.get("/operator/invites").json()[0]
    assert row["uses"] == 1 and row["status"] == "used"


def test_validation(owner):
    client = invited(invite(owner, 2)["link"])
    for bad in ("ab", "a" * 33, "abc/", "name@", "üser"):
        assert client.post("/auth/signup", json=signup_data(bad)).status_code == 422
    for bad in ("short", "Password123", "x" * 129):
        assert client.post("/auth/signup", json=signup_data(password=bad)).status_code == 422
    assert client.post("/auth/signup", json=signup_data("PRIYA.R")).status_code == 201
    client = invited(invite(owner)["link"])
    assert client.post("/auth/signup", json=signup_data()).status_code == 409
    for _ in range(30):
        assert client.post("/auth/availability", json=credentials()).json() == {"available": False}
    assert client.post("/auth/availability", json=credentials()).status_code == 429


def test_lockout(member):
    start = int(time.time())
    for i in range(5):
        a, b = [member.post("/auth/signin", json=credentials(name, "invalid")) for name in ("PRIYA.r", "missing")]
        assert a.status_code == b.status_code == (401 if i < 4 else 429)
        if i < 4:
            assert a.json() == b.json()
        else:
            assert a.json()["detail"]["retry_at"] >= start + 900
    assert member.post("/auth/signin", json=credentials()).status_code == 429
    with connect() as db:
        db.execute("UPDATE auth_attempts SET expires_at=0 WHERE bucket LIKE 'login%'")
    for _ in range(8):
        assert member.post("/auth/signin", json=credentials()).status_code == 200
    assert member.post("/auth/signin", json=credentials()).status_code == 429


def test_rehash_rotation_reset_and_disable(member, owner):
    cookie = get_settings().session_cookie_name
    old = member.cookies[cookie]
    with connect() as db:
        db.execute(
            "UPDATE users SET password_hash=? WHERE user_id='priya.r'",
            (PasswordHasher(time_cost=1, memory_cost=8192).hash(PASSWORD),),
        )
    response = member.post("/auth/signin", json=credentials())
    assert member.cookies[cookie] != old
    assert all(word in response.headers["set-cookie"] for word in ("HttpOnly", "Secure", "SameSite=lax"))
    with connect() as db:
        encoded = db.execute("SELECT password_hash FROM users WHERE user_id='priya.r'").fetchone()[0]
        assert encoded.startswith("$argon2id$") and not access.HASHER.check_needs_rehash(encoded)
    path = "/operator/people/" + owner.get("/operator/people").json()[0]["id"]
    for method, url in [
        ("GET", "/operator/invites"),
        ("POST", "/operator/invites"),
        ("GET", "/operator/stats"),
        ("GET", "/operator/people"),
        ("POST", path + "/disable"),
        ("POST", path + "/reset"),
        ("DELETE", "/operator/tombstones/key"),
        ("POST", "/operator/invites/key/revoke"),
    ]:
        assert member.request(method, url, json={}).status_code == 403
    second = browser()
    second.post("/auth/signin", json=credentials())
    assert second.get("/auth/config").json() == {"invite_only": True}
    assert second.get("/auth/me").json()["is_operator"] is False
    token = owner.post(path + "/reset").json()["link"].split("#reset=")[1]
    assert second.post("/auth/reset/check", json={"token": token}).json() == {"needs_user_id": False}
    with connect() as db:
        row = db.execute("SELECT * FROM password_resets").fetchone()
        assert row["token_hash"] == access.digest(token) and 86390 < row["expires_at"] - time.time() <= 86400
    payload = {"token": token, "password": secrets.token_urlsafe()}
    assert second.post("/auth/reset", json=payload).status_code == 200
    assert member.post("/auth/reset", json=payload).status_code == 400
    assert all(c.get("/auth/me").status_code == 401 for c in (member, second))
    assert member.post("/auth/signin", json=credentials()).status_code == 401
    login = credentials(password=payload["password"])
    assert member.post("/auth/signin", json=login).status_code == 200
    assert owner.post(path + "/disable").status_code == 200
    assert member.get("/auth/me").status_code == 401
    assert member.post("/auth/signin", json=login).json()["disabled"]
    assert member.get("/auth/me").status_code == 401
    assert owner.post(path + "/enable").status_code == 200
    assert member.get("/auth/me").status_code == 401


def test_binding(member, owner, monkeypatch):
    monkeypatch.setattr(
        auth, "exchange_code_for_tokens", AsyncMock(return_value={"access_token": "fake", "refresh_token": "fake"})
    )
    monkeypatch.setattr(auth, "revoke_google_token", Mock())

    def oauth(client, sub):
        monkeypatch.setattr(
            auth, "fetch_google_userinfo", AsyncMock(return_value={"sub": sub, "email": "p@example.org"})
        )
        url = client.get("/auth/google/login").headers["location"]
        state = parse_qs(urlsplit(url).query)["state"][0]
        return client.get("/auth/google/callback", params={"code": "fixture", "state": state}).headers["location"]

    assert oauth(member, "unique-subject").endswith("login=success")
    assert oauth(member, "other").endswith("wrong_google_account")
    assert oauth(member, "unique-subject").endswith("login=success")
    assert owner.get("/operator/people").json()[0]["email"] == "p•••@example.org"
    other = invited(invite(owner)["link"])
    assert other.post("/auth/signup", json=signup_data("other")).status_code == 201
    assert oauth(other, "unique-subject").endswith("google_account_used")
    assert member.post("/auth/account/delete", json={"confirmation": "DELETE"}).status_code == 204
    assert oauth(other, "unique-subject").endswith("google_account_used")
    blocked = next(p for p in owner.get("/operator/people").json() if p["status"] == "deleted_blocked")
    with connect() as db:
        assert "unique-subject" not in "\n".join(db.iterdump())
    assert owner.delete("/operator/tombstones/" + blocked["id"]).status_code == 200
    assert oauth(other, "unique-subject").endswith("login=success")


def test_migration(temp_db):
    import sqlite3

    with sqlite3.connect(temp_db) as db:
        db.executescript("""
        DROP TABLE users;
        DROP TABLE web_sessions;

        CREATE TABLE users(id TEXT PRIMARY KEY,google_sub TEXT UNIQUE NOT NULL,email TEXT NOT NULL,
            name TEXT,picture_url TEXT,created_at TEXT NOT NULL);
        CREATE TABLE web_sessions(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),created_at TEXT,last_seen_at TEXT);
        INSERT INTO users VALUES('original','google','o@example.org','Owner',NULL,'before');
        INSERT INTO web_sessions VALUES('session','original','before','before');
        INSERT INTO chat_sessions(id,user_id,title,created_at,updated_at) VALUES('chat','original','Keep me','before','before');
        """)
    get_settings().invite_only = True
    initialize_database()
    initialize_database()
    with connect() as db:
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert (
            db.execute(
                "SELECT title FROM chat_sessions JOIN users ON users.id=chat_sessions.user_id WHERE google_sub='google'"
            ).fetchone()[0]
            == "Keep me"
        )
        assert db.execute("SELECT user_id FROM web_sessions").fetchone()[0] == "original"
        assert db.execute("SELECT total FROM connection_total").fetchone()[0] == 1


def test_meter_and_summary(member, owner, monkeypatch):
    settings = get_settings()
    settings.invited_daily_ai_limit = 2
    settings.chat_planner_mode = "off"
    turn = Mock(return_value=TurnResult("Hello", []))
    monkeypatch.setattr(sessions, "handle_chat_turn", turn)
    chat = member.post("/sessions", json={}).json()["id"]
    path = f"/sessions/{chat}/messages"
    assert member.post(path, json={"text": "Hello"}).status_code == 200
    assert member.get("/auth/usage").json()["used"] == 1
    monkeypatch.setattr(actions, "_run_panel_gws", lambda *args: {"id": "thread", "messages": [{"id": "mail"}]})
    summarize = Mock(return_value=ThreadInsight(summary="Summary", suggestion="Read it"))
    monkeypatch.setattr(actions, "summarize_thread", summarize)
    for _ in range(2):
        assert member.get("/actions/gmail-insight/thread").status_code == 200
    summarize.assert_called_once()
    assert member.get("/actions/gmail-insight/new").status_code == 429
    assert member.post("/actions/scan").status_code == 429
    denied = member.post(path, json={"text": "again"})
    assert denied.status_code == 429
    detail = denied.json()["detail"]
    assert detail["code"] == "daily_limit_reached" and detail["reset_at"].endswith("T00:00:00+05:30")
    turn.assert_called_once()
    assert owner.get("/operator/people").json()[0]["status"] == "limit_reached"
    assert owner.get("/operator/stats").json()["ai_today"] == 2
    account = owner.get("/auth/me").json()["user"]["id"]
    for _ in range(3):
        assert usage(account, charge=True)["remaining"] is None


def test_concurrent_budget(member):
    account = member.get("/auth/me").json()["user"]["id"]
    get_settings().invited_daily_ai_limit = 1

    def debit(_):
        try:
            return usage(account, charge=True)["used"]
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(debit, range(2))) == [1, 429]


@pytest.mark.parametrize("budget,expected", [(30, 10), (3, 3)])
def test_scan(member, monkeypatch, budget, expected):
    get_settings().invited_daily_ai_limit = budget
    now = 1800000000000
    monkeypatch.setattr(scanner, "_now_ms", lambda: now)
    monkeypatch.setattr(scanner, "_current_access_token", lambda user: "fixture")
    monkeypatch.setattr(scanner, "_user_addresses", lambda *args: set())
    calls = []

    def listing(user, argv):
        assert argv[2:4] == ["messages", "list"]
        params = json.loads(argv[-1])
        assert params["maxResults"] == expected
        assert params["q"] == f"after:{now // 1000 - 2 * 86400}"
        return {"messages": [{"id": str(i)} for i in range(15)], "nextPageToken": "ignored"}

    def fetch(argv, token):
        assert argv[2:4] == ["messages", "get"]
        key = json.loads(argv[-1])["id"]
        calls.append(key)
        return {"threadId": "t" + key, "id": key, "internalDate": str(now - int(key) * 1000), "labelIds": ["INBOX"]}

    monkeypatch.setattr(scanner, "_run_panel_gws", listing)
    monkeypatch.setattr(scanner, "_run_panel_gws_with_token", fetch)
    classify = Mock(
        return_value=[ThreadScanOut(thread_id="0", disposition="announcement", title="News", summary="Read")]
    )
    monkeypatch.setattr(scanner, "classify_threads", classify)
    assert member.post("/actions/scan").status_code == 202
    assert calls == list(map(str, range(expected)))
    assert classify.call_count == expected
    assert member.get("/auth/usage").json()["used"] == expected


def test_stale_oauth_and_scope_upgrade(member, monkeypatch):
    exchange = AsyncMock(return_value={"access_token": "fixture", "refresh_token": "fixture"})
    monkeypatch.setattr(auth, "exchange_code_for_tokens", exchange)
    monkeypatch.setattr(
        auth, "fetch_google_userinfo", AsyncMock(return_value={"sub": "scope-account", "email": "u@example.org"})
    )
    start = member.get("/auth/google/login").headers["location"]
    state = parse_qs(urlsplit(start).query)["state"][0]
    assert member.post("/auth/signin", json=credentials()).status_code == 200
    assert member.get("/auth/google/callback", params={"code": "fake", "state": state}).status_code == 400
    exchange.assert_not_called()
    upgrade = member.post("/auth/scope_upgrade", json={"scopes": ["openid"]})
    state = parse_qs(urlsplit(upgrade.json()["auth_url"]).query)["state"][0]
    assert (
        member.get("/auth/google/callback", params={"code": "fake", "state": state})
        .headers["location"]
        .endswith("login=success")
    )
    assert member.get("/auth/usage").json()["connected"]


def test_disabled_can_only_erase_data(member, owner):
    account = member.get("/auth/me").json()["user"]["id"]
    assert owner.post(f"/operator/people/{account}/disable").status_code == 200
    assert member.post("/auth/signin", json=credentials()).json()["disabled"]
    assert member.get("/auth/google/login").headers["location"] == SITE + "/?signin=1"
    assert member.post("/sessions", json={}).status_code == 401
    assert member.post("/auth/account/delete", json={"confirmation": "DELETE"}).status_code == 204
    assert owner.get("/operator/people").json() == []


def test_secret_redaction_and_expiry(member, owner):
    import logging

    value = secrets.token_urlsafe(120)
    response = member.post("/auth/signup", json=signup_data(password=value))
    assert response.status_code == 422 and value not in response.text
    record = logging.makeLogRecord({"args": ("client", "GET", "/invite/" + value + "?state=" + value, "1.1", 303)})
    assert main._PathOnlyAccessLog().filter(record)
    assert value not in str(record.args)
    account = member.get("/auth/me").json()["user"]["id"]
    path = f"/operator/people/{account}/reset"
    token = owner.post(path).json()["link"].split("#reset=")[1]
    with connect() as db:
        db.execute("UPDATE password_resets SET expires_at=0")
    assert member.post("/auth/reset", json={"token": token, "password": PASSWORD}).status_code == 400
    assert member.get("/actions/gmail-insight/id", headers={"origin": "https://untrusted.example"}).status_code == 403


def test_india_midnight(member):
    from freezegun import freeze_time

    account = member.get("/auth/me").json()["user"]["id"]
    with freeze_time("2026-12-12 18:29:59+00:00"):
        assert usage(account, charge=True)["used"] == 1
    with freeze_time("2026-12-12 18:30:00+00:00"):
        assert usage(account)["used"] == 0
