"""Partner-side Gemini client (stub).

Phase 5e stub: partner's `backend/services/gemini_client.py` is 238 lines of
Gemini-specific transport + intent + planning code. For the current
phase we only need `GeminiIntentExtractor.extract()` to return None so
that `email_parser.parse_email` falls through to the OpenAI extractor or
the regex fallback.

Phase 5g should replace this stub with a fuller port if Gemini-driven
intent extraction is desired.
"""

from __future__ import annotations

import os
from typing import Any

from backend.models.agent_models import ParsedIntent


def gemini_api_key() -> str | None:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key or not str(key).strip():
        return None
    return str(key).strip()


def gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash"


class GeminiIntentExtractor:
    """Stub Gemini-based intent extractor. Always returns None until phase 5g."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.api_key = gemini_api_key()

    def is_configured(self) -> bool:
        return False  # phase 5g will flip this

    def extract(self, text: str) -> ParsedIntent | None:
        return None


def gemini_plan_email(*args: Any, **kwargs: Any) -> dict[str, Any] | None:
    """Stub used by partner's langchain_agent. Returns None until phase 5g."""
    return None
