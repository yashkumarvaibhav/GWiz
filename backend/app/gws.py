from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from app.config import get_settings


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
        completed = subprocess.run(
            [binary, "--version"],
            check=False,
            capture_output=True,
            text=True,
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

    return subprocess.run(
        [binary, *argv, "--format", "json"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )
