"""Verify a GWiz runtime tarball on the CI runner."""

import json
import os
import secrets
import subprocess
import sys
import tarfile
import time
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


def check_endpoints(server: subprocess.Popen, base_url: str, gws: Path) -> None:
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

        for path, title in (("/privacy", "Privacy Policy"), ("/terms", "Terms of Service")):
            connection.request("GET", path)
            response = connection.getresponse()
            assert response.status == 200, f"GET {path} returned {response.status}"
            assert response.headers.get_content_type() == "text/html", f"GET {path} did not serve HTML"
            assert f"<h1>{title}</h1>" in response.read().decode(), f"GET {path} did not serve the legal page"
            print(f"GET {path} serves the bundled legal HTML", flush=True)

        connection.request("GET", "/health")
        response = connection.getresponse()
        assert response.status == 200, f"GET /health returned {response.status}"
        health = json.loads(response.read())
        assert health["status"] == "ok", health
        assert health["gws"]["available"] and health["gws"]["resolved_path"] == str(gws), health
        assert health["gws"]["version"] == "gws 0.22.5", health
        print("GET /health found bundled gws 0.22.5", flush=True)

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
        with subprocess.Popen(
            [str(python), "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", port],
            cwd=release,
            env={
                **os.environ,
                "APP_ENV": "production",
                "DATABASE_PATH": str(directory / "smoke.db"),
                "GWS_BIN_PATH": str(gws),
                "GOOGLE_CLIENT_ID": "ci-dummy.apps.googleusercontent.com",
                "GOOGLE_CLIENT_SECRET": "ci-dummy",
                "APP_TOKEN_KEY": secrets.token_urlsafe(32),
                "APP_SESSION_SECRET": secrets.token_urlsafe(32),
                "APP_BASE_URL": base_url,
            },
        ) as server:
            try:
                check_endpoints(server, base_url, gws)
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()


if __name__ == "__main__":
    smoke_release(Path(sys.argv[1]))
