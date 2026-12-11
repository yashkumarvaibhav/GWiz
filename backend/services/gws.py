from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from backend.services import demo_data, raw_workspace_client
from backend.config.config import get_settings


def resolve_gws_binary() -> str | None:
    settings = get_settings()
    configured = settings.gws_bin_path

    if Path(configured).is_absolute():
        path = Path(configured)
        return str(path) if path.exists() else None

    return shutil.which(configured)


def is_gws_available() -> bool:
    return resolve_gws_binary() is not None


@lru_cache(maxsize=1)
def gws_version() -> str | None:
    """Probe `gws --version` once and cache. Returns None if binary missing
    or the version line can't be parsed."""
    binary = resolve_gws_binary()
    if not binary:
        return None
    try:
        completed = subprocess.run(  # noqa: S603  Configured gws binary with an argv list and no shell.
            [binary, "--version"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    # Output looks like: "gws 0.22.5\nThis is not an officially supported..."
    first_line = completed.stdout.strip().splitlines()[0] if completed.stdout.strip() else ""
    return first_line or None


def run_gws(argv: list[str], access_token: str | None = None) -> subprocess.CompletedProcess[str]:
    binary = resolve_gws_binary()

    if not binary:
        raise FileNotFoundError("gws binary is not available")

    environment = os.environ.copy()
    if access_token:
        environment["GOOGLE_WORKSPACE_CLI_TOKEN"] = access_token

    return subprocess.run(  # noqa: S603  Configured gws binary with an argv list and no shell.
        [binary, *argv, "--format", "json"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=environment,
    )


# ---------------------------------------------------------------------------
# Layered execution: CLI primary, REST fallback secondary, loud failure tertiary.
# ---------------------------------------------------------------------------

ExecutionSource = Literal["cli", "rest_fallback", "demo"]


@dataclass
class ExecutionOutcome:
    """Result of executing a Workspace argv through the resilience ladder.

    `source` indicates which layer produced the result so the UI can mark
    fallback-sourced data. `payload` is the parsed JSON (already decoded);
    `raw_stdout` is the CLI's untouched stdout when source=="cli", or "" for
    REST/demo.
    """
    source: ExecutionSource
    exit_code: int
    stderr: str
    duration_ms: int
    payload: Any
    raw_stdout: str

    @property
    def via_fallback(self) -> bool:
        return self.source == "rest_fallback"

    @property
    def via_demo(self) -> bool:
        return self.source == "demo"

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


def _parse_payload(stdout: str) -> Any:
    if not stdout or not stdout.strip():
        return None
    try:
        return json.loads(stdout)
    except json.JSONDecodeError:
        return None


def _cli_failure_invites_fallback(payload: Any, exit_code: int) -> bool:
    """True when the CLI's failure looks like a CLI/binary problem rather than
    a real Google API error.

    The distinction matters: hai's design falls back on any non-2xx, which
    hides auth problems and other genuine API failures. We only fall back
    when the CLI itself is the suspect (argv mistake, missing subcommand,
    binary panic) because REST can give the user a real answer in those
    cases.
    """
    if exit_code == 0:
        return False
    # gws documents exit code 2 as auth/permission. The same OAuth token will
    # fail at REST too, so falling back would just hide the auth issue.
    if exit_code == 2:
        return False
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        err = payload["error"]
        # gws's own argv/path validation errors carry reason="validationError"
        # — fall back because REST handlers fill in defaults like userId="me"
        # that the LLM sometimes omits.
        if err.get("reason") == "validationError":
            return True
        # Any other structured `error` payload is a real Google API response
        # captured by the CLI — REST would return the same thing.
        return False
    return True


def execute_workspace_argv(
    argv: list[str],
    access_token: str | None,
) -> ExecutionOutcome:
    """Run a Workspace argv through the layered execution ladder.

    Layer 1 — gws CLI. Used whenever the binary is reachable.
    Layer 2 — raw REST fallback. Used when the binary is missing OR the CLI
              failed in a way that suggests the CLI itself is the problem
              (see `_cli_failure_invites_fallback`). Requires an access token
              and a handler registered in raw_workspace_client.
    Layer 3 — loud failure. We return the most informative outcome we have
              (CLI's stderr if we tried it, otherwise a clear "no path"
              message). Mock data is never substituted here.
    """
    started = time.perf_counter()
    cli_outcome: ExecutionOutcome | None = None

    # Layer 0: demo mode short-circuit. Only triggers when the operator has
    # explicitly opted in via WORKSPACE_DEMO_MODE=true AND a canned response
    # exists for this argv. The frontend renders a permanent banner whenever
    # demo mode is on, so the user never confuses this with real data.
    if get_settings().workspace_demo_mode:
        path, _ = raw_workspace_client.split_argv(argv)
        if demo_data.has_demo_response(path):
            return ExecutionOutcome(
                source="demo",
                exit_code=0,
                stderr="",
                duration_ms=int((time.perf_counter() - started) * 1000),
                payload=demo_data.get_demo_response(path),
                raw_stdout="",
            )

    if resolve_gws_binary() is not None:
        try:
            completed = run_gws(argv, access_token)
        except FileNotFoundError:
            completed = None

        if completed is not None:
            payload = _parse_payload(completed.stdout)
            cli_outcome = ExecutionOutcome(
                source="cli",
                exit_code=completed.returncode,
                stderr=completed.stderr,
                duration_ms=int((time.perf_counter() - started) * 1000),
                payload=payload,
                raw_stdout=completed.stdout,
            )
            if not _cli_failure_invites_fallback(payload, completed.returncode):
                return cli_outcome

    if access_token:
        sourced = raw_workspace_client.dispatch(argv, access_token)
        if sourced is not None and sourced.ok:
            return ExecutionOutcome(
                source="rest_fallback",
                exit_code=0,
                stderr="",
                duration_ms=int((time.perf_counter() - started) * 1000),
                payload=sourced.payload,
                raw_stdout="",
            )
        # If REST has a handler but failed, prefer the CLI's error if we have
        # one (it's usually more diagnostic), else surface the REST error.
        if cli_outcome is not None:
            return cli_outcome
        if sourced is not None:
            return ExecutionOutcome(
                source="rest_fallback",
                exit_code=sourced.http_status or 1,
                stderr=sourced.error or "REST fallback failed",
                duration_ms=int((time.perf_counter() - started) * 1000),
                payload=None,
                raw_stdout="",
            )

    if cli_outcome is not None:
        return cli_outcome

    # Nothing worked. Be honest about it.
    return ExecutionOutcome(
        source="cli",
        exit_code=127,
        stderr="gws CLI is not installed and no REST fallback is registered for this argv",
        duration_ms=int((time.perf_counter() - started) * 1000),
        payload=None,
        raw_stdout="",
    )
