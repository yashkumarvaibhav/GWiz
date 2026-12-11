"""Gemini text model selection for the Developer API."""

from __future__ import annotations

import logging
import re

from pydantic import TypeAdapter, ValidationError

from backend.config.config import Settings
from backend.llm.gemini_quota import GeminiLimits, GeminiQuota

logger = logging.getLogger("uvicorn.error")

# Free standard text generation and model capabilities checked 2026-12-12.
# https://ai.google.dev/gemini-api/docs/models
# https://ai.google.dev/gemini-api/docs/pricing
DEFAULT_MODELS = (
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)

# Retired names still serve traffic via their replacements. Account for the
# destination once, even if an override lists an alias and its replacement.
# https://ai.google.dev/gemini-api/docs/deprecations (2026-12-12)
_ALIASES = {"gemini-3.7-flash": "gemini-3.8-flash", "gemini-3.5-flash": "gemini-3.6-flash"}
# https://aistudio.google.com/docs/whats-new-gemini-3.6#api-changes-and-parameter-updates
# https://aistudio.google.com/docs/whats-new-gemini-4-hydrogen#migrate-from-gemini-3-8-flash
MODELS_WITHOUT_SAMPLING = frozenset(
    {
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
    }
)
_LIMITS_ADAPTER = TypeAdapter(dict[str, GeminiLimits])
_MODEL_ID = re.compile(r"gemini-[a-z0-9][a-z0-9.-]*")

# Google's current rate-limit docs defer interactive text quotas to the
# project's signed-in dashboard. Add defaults here only with verified limits.
DEFAULT_LIMITS: dict[str, GeminiLimits] = {}


def _model_id(name: str) -> str:
    name = name.strip().removeprefix("models/")
    return _ALIASES.get(name, name)


def preferred_gemini_models(settings: Settings, *, model: str | None = None) -> tuple[str, ...]:
    if model:
        preferred = [model]
    elif settings.gemini_models.strip():
        preferred = settings.gemini_models.split(",")
    elif settings.gemini_model.strip():
        preferred = [settings.gemini_model]
    else:
        preferred = DEFAULT_MODELS

    selected = dict.fromkeys(_model_id(name) for name in preferred if name.strip())
    if any(not _MODEL_ID.fullmatch(name) for name in selected):
        raise ValueError("GEMINI_MODELS and GEMINI_MODEL must contain Gemini model IDs")
    return tuple(selected)


def configured_gemini_quota(settings: Settings, *, model: str | None = None) -> GeminiQuota:
    limits = dict(DEFAULT_LIMITS)
    if settings.gemini_model_limits.strip():
        try:
            configured = _LIMITS_ADAPTER.validate_json(settings.gemini_model_limits)
        except ValidationError:
            raise ValueError("GEMINI_MODEL_LIMITS must map model IDs to positive integer rpm, tpm and rpd") from None
        canonical_limits = {_model_id(name): limit for name, limit in configured.items()}
        if len(canonical_limits) != len(configured):
            raise ValueError("GEMINI_MODEL_LIMITS must define each model's quota only once, including aliases")
        limits.update(canonical_limits)

    selected = preferred_gemini_models(settings, model=model)
    return GeminiQuota({name: limits[name] for name in selected if name in limits})


def log_model_call(provider: str, model: str, outcome: str) -> None:
    # Use the existing server log sink and do not include exceptions, request
    # bodies, identities, or model results.
    logger.info("llm_call provider=%s model=%s outcome=%s", provider, model, outcome)
