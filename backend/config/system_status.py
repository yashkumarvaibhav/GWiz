"""Aggregate system-status reporter for the /system/status endpoint.

Ported from partner's backend/config/config.py. Renamed to avoid clashing
with our existing backend/config/config.py (the canonical settings module).

Adapted for this branch:
- OAuth check uses our own backend.services.google_oauth (per-user OAuth)
  instead of partner's single-user-on-disk implementation.
- Gemini-key check reads GEMINI_API_KEY / GOOGLE_API_KEY env vars directly
  rather than going through partner's gemini_client (which lives behind
  phase 5g).
- LangChain capabilities lookup is stubbed when partner's langchain_agent
  module is not yet ported.
"""

from __future__ import annotations

import backend.config.env_loader  # noqa: F401 — loads .env first

import os
from dataclasses import asdict, dataclass
from typing import Any

from backend.utils.api_wrapper import WorkspaceCLIWrapper


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _gemini_api_key_configured() -> bool:
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def _our_oauth_configured() -> bool:
    """Use our per-user OAuth's settings instead of partner's single-user check."""
    try:
        from backend.config.config import get_settings

        settings = get_settings()
        return bool(settings.google_client_id and settings.google_client_secret)
    except Exception:
        return False


def _get_langchain_capabilities() -> dict[str, Any]:
    """Return langchain capability report. Imports lazily so we don't hard-require the partner module."""
    try:
        from backend.langchain.langchain_agent import get_langchain_capabilities

        return get_langchain_capabilities()
    except ImportError:
        return {
            "available": False,
            "import_error": "backend.langchain.langchain_agent not yet ported",
            "requires_env": [],
            "optional_env": [],
            "langsmith_tracing": False,
            "gemini_api_key_configured": _gemini_api_key_configured(),
        }


@dataclass(slots=True)
class AppConfig:
    openai_api_key_configured: bool
    gemini_api_key_configured: bool
    openai_intent_model: str
    raw_api_token_configured: bool
    google_oauth_client_configured: bool
    use_langchain_agent: bool
    gws_available: bool
    gws_binary_path: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_config() -> AppConfig:
    resolved_gws = WorkspaceCLIWrapper._resolve_gws_binary()
    return AppConfig(
        openai_api_key_configured=bool(os.getenv("OPENAI_API_KEY")),
        gemini_api_key_configured=_gemini_api_key_configured(),
        openai_intent_model=os.getenv("OPENAI_INTENT_MODEL", "gpt-4o-mini"),
        raw_api_token_configured=bool(
            os.getenv("GOOGLE_WORKSPACE_ACCESS_TOKEN") or os.getenv("WORKSPACE_ACCESS_TOKEN")
        ),
        google_oauth_client_configured=_our_oauth_configured(),
        use_langchain_agent=_env_flag("USE_LANGCHAIN_AGENT", True),
        gws_available=resolved_gws is not None,
        gws_binary_path=resolved_gws or os.getenv("GWS_BINARY_PATH", "gws"),
    )


def system_status() -> dict[str, Any]:
    config = load_config()
    langchain = _get_langchain_capabilities()
    return {
        "config": config.to_dict(),
        "langchain": langchain,
        "workspace": {
            "cli_available": config.gws_available,
            "raw_api_fallback_configured": config.raw_api_token_configured,
            "execution_priority": ["cli", "api", "mock"],
        },
    }
