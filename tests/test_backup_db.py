from __future__ import annotations

import gzip
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "ops" / "backup-db.sh"
FIXTURE_PAR_PATH = "/p/test-upload-credential/o/"


@pytest.mark.parametrize("mode", ("success", "failure", "unset", "empty"))
def test_daily_sqlite_backup_upload(tmp_path, mode):
    status = 503 if mode == "failure" else 201
    requests = []

    class PutHandler(BaseHTTPRequestHandler):
        def do_PUT(self):
            requests.append((self.path, self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(status)
            self.end_headers()
            # Even an error response containing the URL must not enter logs.
            self.wfile.write(self.path.encode())

        def log_message(self, *_args):
            pass

    arg_file = tmp_path / "curl-argv"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    curl = shutil.which("curl")
    assert curl is not None
    probe = bin_dir / "curl"
    probe.write_text(
        '#!/usr/bin/env bash\n'
        'printf "%s\\0" "$@" > "$CURL_TEST_ARG_FILE"\n'
        'exec "$CURL_TEST_REAL" "$@"\n'
    )
    probe.chmod(0o700)

    source = tmp_path / "live.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("CREATE TABLE fixture (value TEXT)")
        db.execute("INSERT INTO fixture VALUES ('latest data')")

    destination = tmp_path / "snapshots"
    destination.mkdir()
    with ThreadingHTTPServer(("127.0.0.1", 0), PutHandler) as server:
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            env = {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "GWIZ_DB": str(source),
                "GWIZ_BACKUPS": str(destination),
                "GWIZ_BACKUP_PYTHON": sys.executable,
                "CURL_TEST_ARG_FILE": str(arg_file),
                "CURL_TEST_REAL": curl,
            }
            url = f"http://127.0.0.1:{server.server_port}{FIXTURE_PAR_PATH}"
            if mode != "unset":
                env["GWIZ_BACKUP_PAR_URL"] = "" if mode == "empty" else url
            result = subprocess.run(
                ["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20, check=False,
            )
        finally:
            server.shutdown()
            worker.join(timeout=5)

    snapshot, = destination.glob("workspace-chat-*.db.gz")
    backup = snapshot.read_bytes()
    restored = tmp_path / "restored.db"
    restored.write_bytes(gzip.decompress(backup))
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("SELECT value FROM fixture").fetchone() == ("latest data",)

    obj = f"{socket.gethostname()}/{snapshot.name}"
    if mode in ("unset", "empty"):
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
        assert not requests
        assert not arg_file.exists()
    else:
        count = 4 if mode == "failure" else 1
        assert requests == [(FIXTURE_PAR_PATH + obj, backup)] * count
        argv = arg_file.read_bytes().split(b"\0")
        assert argv[0] == b"--disable"
        assert argv[argv.index(b"--config") + 1] == b"-"
        assert all(FIXTURE_PAR_PATH.encode() not in arg for arg in argv)
        expected = f"{obj} HTTP {status}\n"
        if mode == "success":
            assert (result.returncode, result.stdout, result.stderr) == (0, expected, "")
        else:
            assert (result.returncode, result.stdout, result.stderr) == (1, "", expected)
