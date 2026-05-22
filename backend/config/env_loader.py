"""Load project-root `.env` into the process environment before other backend code runs.

Ported from partner's backend/config/env_loader.py. Side-effect import: any module
that wants .env loaded before it reads os.getenv should `import backend.config.env_loader`.
"""

from __future__ import annotations

from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - python-dotenv may not be installed
    load_dotenv = None  # type: ignore[assignment]


# parent.parent = backend/config -> backend -> project root
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

if load_dotenv is not None:
    load_dotenv(_PROJECT_ROOT / ".env")
