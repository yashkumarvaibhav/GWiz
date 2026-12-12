"""Verify a GWiz runtime tarball on the CI runner."""

import json
import os
import secrets
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from functools import partial
from http.client import HTTPConnection
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit


def unpack_release(tarball: Path, directory: Path) -> Path:
    release_name = tarball.name.removesuffix(".tar.gz")
    with tarfile.open(tarball, "r:gz") as archive:
        members = archive.getmembers()
        for member in members:
            root, *parts = PurePosixPath(member.name).parts
            assert root == release_name, f"Unexpected archive root: {member.name}"
            forbidden = (
                {"tests", ".git", "node_modules"}.intersection(parts)
                or any(part.startswith(".env") for part in parts)
                or parts[:2] in (["frontend", "src"], ["frontend", "e2e"])
            )
            assert not forbidden, f"Forbidden release entry: {member.name}"
            assert member.isfile() or member.isdir(), f"Unexpected archive entry: {member.name}"
        archive.extractall(directory, members=members, filter="data")
    return directory / release_name


def create_smoke_session_cookie(python: Path, release: Path, env: dict[str, str]) -> str:
    result = subprocess.run(  # noqa: S603  Run the installed release interpreter with a fixed fixture script.
        [str(python), "-c", """
from backend.config.config import get_settings
from backend.persistence.db import create_web_session, upsert_user_with_tokens
from backend.session import sign_session_id

user_id = upsert_user_with_tokens(
    profile={"sub": "release-smoke", "email": "release-smoke@example.test"},
    refresh_token="fixture-refresh",
    access_token="fixture-access",
    expires_in=3600,
    scopes=["openid"],
)
session = sign_session_id(create_web_session(user_id))
print(f"{get_settings().session_cookie_name}={session}")
"""],
        cwd=release,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def check_endpoints(
    server: subprocess.Popen, base_url: str, gws: Path, session_cookie: Callable[[], str]
) -> None:
    address = urlsplit(base_url)
    connection = HTTPConnection(address.hostname, address.port, timeout=5)
    try:
        deadline = time.monotonic() + 30
        while True:
            assert server.poll() is None, f"Uvicorn exited early with code {server.returncode}"
            try:
                connection.connect()
                break
            except ConnectionRefusedError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Uvicorn did not start within 30 seconds") from None
                time.sleep(0.25)

        connection.request("GET", "/")
        response = connection.getresponse()
        assert response.status == 200, f"GET / returned {response.status}"
        assert response.headers.get_content_type() == "text/html", "GET / did not serve HTML"
        response.read()
        print("GET / serves the bundled SPA", flush=True)

        for path, title in (("/privacy", "Privacy policy"), ("/terms", "Terms of service")):
            connection.request("GET", path)
            response = connection.getresponse()
            assert response.status == 200, f"GET {path} returned {response.status}"
            assert response.headers.get_content_type() == "text/html", f"GET {path} did not serve HTML"
            assert f"<h1>{title}</h1>" in response.read().decode(), f"GET {path} did not serve the legal page"
            print(f"GET {path} serves the bundled legal HTML", flush=True)

        connection.request("GET", "/health")
        response = connection.getresponse()
        assert response.status == 200, f"GET /health returned {response.status}"
        assert json.loads(response.read()) == {"status": "ok"}
        connection.request("HEAD", "/health")
        response = connection.getresponse()
        assert response.status == 200, f"HEAD /health returned {response.status}"
        assert response.read() == b""
        print("GET and HEAD /health report liveness", flush=True)

        connection.request("GET", "/system/health")
        response = connection.getresponse()
        assert response.status == 401, f"Anonymous GET /system/health returned {response.status}"
        response.read()

        connection.request("GET", "/system/health", headers={"Cookie": session_cookie()})
        response = connection.getresponse()
        assert response.status == 200, f"Signed-in GET /system/health returned {response.status}"
        health = json.loads(response.read())
        assert health["status"] == "ok", health
        assert health["gws"]["available"] and health["gws"]["resolved_path"] == str(gws), health
        assert health["gws"]["version"] == "gws 0.22.5", health
        print("Signed-in GET /system/health found bundled gws 0.22.5", flush=True)

        connection.request("GET", "/auth/google/login")
        response = connection.getresponse()
        assert response.status == 302, f"Google login returned {response.status}"
        location = urlsplit(response.headers["Location"])
        assert location.scheme == "https" and location.hostname == "accounts.google.com", location.hostname
        assert parse_qs(location.query).get("redirect_uri") == [f"{base_url}/auth/google/callback"]
        print("Google login redirects to accounts.google.com with the configured callback", flush=True)
    finally:
        connection.close()


def smoke_release(tarball: Path) -> None:
    with TemporaryDirectory(prefix="gwiz-release-") as temp:
        directory = Path(temp)
        release = unpack_release(tarball, directory)
        venv = directory / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        python = venv / "bin" / "python"
        subprocess.run(
            [str(python), "-m", "pip", "install", "--require-hashes", "-r", "requirements.lock"],
            cwd=release,
            check=True,
        )

        port = "8002"
        base_url = f"http://127.0.0.1:{port}"
        gws = release / "bin" / "gws"
        env = {
            **os.environ,
            "APP_ENV": "production",
            "DATABASE_PATH": str(directory / "smoke.db"),
            "GWS_BIN_PATH": str(gws),
            "GOOGLE_CLIENT_ID": "ci-dummy.apps.googleusercontent.com",
            "GOOGLE_CLIENT_SECRET": "ci-dummy",
            "APP_TOKEN_KEY": secrets.token_urlsafe(32),
            "APP_SESSION_SECRET": secrets.token_urlsafe(32),
            "APP_BASE_URL": base_url,
        }
        with subprocess.Popen(
            [str(python), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", port],
            cwd=release,
            env=env,
        ) as server:
            try:
                check_endpoints(server, base_url, gws, partial(create_smoke_session_cookie, python, release, env))
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()


if __name__ == "__main__":
    smoke_release(Path(sys.argv[1]))
