from __future__ import annotations

import asyncio
import logging
import socket

import httpx
import pytest
import uvicorn

from backend.main import app


@pytest.mark.parametrize("protocol", ["h11", "httptools"])
def test_uvicorn_access_logs_record_path_and_status_without_queries(caplog, monkeypatch, protocol) -> None:
    logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(logger, "propagate", True)

    async def exercise_access_logs() -> None:
        config = uvicorn.Config(app, http=protocol, lifespan="off", log_config=None, access_log=True)
        server = uvicorn.Server(config)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        await asyncio.sleep(0.01)
                async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                    callback = await client.get(
                        "/auth/google/callback", params={"code": "fixture-oauth-code", "state": "fixture-oauth-state"},
                    )
                    assert callback.status_code == 400
                    search = await client.get("/panels/gmail/threads", params={"query": "fixture search text"})
                    assert search.status_code == 401
                    assert (await client.get("/health")).status_code == 200
            finally:
                server.should_exit = True
                await asyncio.wait_for(serving, timeout=5)

    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        asyncio.run(exercise_access_logs())

    access_lines = [record.getMessage() for record in caplog.records if record.name == "uvicorn.access"]
    assert len(access_lines) == 3
    assert access_lines[0].endswith('"GET /auth/google/callback HTTP/1.1" 400')
    assert access_lines[1].endswith('"GET /panels/gmail/threads HTTP/1.1" 401')
    assert access_lines[2].endswith('"GET /health HTTP/1.1" 200')
    assert all("?" not in line for line in access_lines)
