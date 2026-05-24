"""/agent — partner-ported endpoints driven by the AgentController.

Includes /agent/transcribe (phase 5d), /agent/respond, /agent/execute,
/agent/review (phase 5g), and /agent/langchain (phase 5g).

LEGACY GATING (Phase 7 M0.7, DECISIONS_LOG PHASE-07.21):
- /agent/respond, /agent/execute, /agent/review, /agent/langchain are
  gated behind WORKSPACE_AGENT_LEGACY_ENABLED. When the flag is false
  (default), they return HTTP 410 Gone. The flag exists so the partner's
  AgentController surface can still be enabled if needed, while keeping
  Phase 7 planner work isolated from the synthetic AGENT_DEFAULT_USER.
- /agent/transcribe (Whisper) is NEVER gated. It is a standalone feature
  with no AgentController dependency and no AGENT_DEFAULT_USER touch.

AGENT_DEFAULT_USER status: this synthetic user (declared in
backend/core/memory.py and backend/core/preferences.py) is used ONLY by
the four gated routes when the legacy flag is enabled. The Phase 7
planner will read and write per the authenticated user. Removal of
AGENT_DEFAULT_USER from the planner path happens in M4.4.

If the legacy routes are enabled in production, install the optional
extra: `pip install workspace-chat-backend[partner-agent]` — provides
langchain-openai which the AgentController flow depends on.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel

from backend.config.config import get_settings
from backend.core.agent_controller import AgentController
from backend.core.memory import SharedMemoryStore
from backend.core.preferences import PreferencesStore
from backend.core.telemetry import get_telemetry
from backend.langchain.langchain_agent import get_langchain_capabilities
from backend.models.agent_models import UserPreferences
from backend.services.whisper import transcribe_audio


router = APIRouter(prefix="/agent", tags=["agent"])


def _require_legacy_agent_enabled() -> None:
    """Dependency for the four AgentController-backed routes.

    Returns HTTP 410 Gone when WORKSPACE_AGENT_LEGACY_ENABLED is false
    (the default). Does NOT apply to /agent/transcribe.
    """
    if not get_settings().workspace_agent_legacy_enabled:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=(
                "This endpoint is part of the legacy partner AgentController surface, "
                "which is disabled by default in Phase 7. Set "
                "WORKSPACE_AGENT_LEGACY_ENABLED=true to re-enable; you'll also need "
                "the partner-agent install extra (langchain-openai)."
            ),
        )


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _serialize(val) for key, val in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    return value


# -- Singletons (mirrors partner's module-level pattern in main.py) ------------

_agent_controller: AgentController | None = None


def _controller() -> AgentController:
    global _agent_controller
    if _agent_controller is None:
        _agent_controller = AgentController(
            telemetry=get_telemetry(),
            memory=SharedMemoryStore(),
            preferences_store=PreferencesStore(),
        )
    return _agent_controller


# -- Request schemas (ported from partner's main.py) ---------------------------


class AgentRespondRequest(BaseModel):
    text: str
    thread_id: str = ""
    email_id: str = ""
    sender: str = ""
    email_text: str = ""
    history: list[str] = []


class ExecuteRequest(BaseModel):
    action_type: str
    payload: dict[str, str]


class ReviewRequest(BaseModel):
    task_id: str
    action_type: str
    decision: str


# -- Routes --------------------------------------------------------------------


@router.post("/transcribe")
async def transcribe_audio_endpoint(file: UploadFile = File(...)) -> dict[str, str]:
    try:
        text = await transcribe_audio(file)
        return {"text": text}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/langchain", response_model=None, dependencies=[Depends(_require_legacy_agent_enabled)])
def langchain_capabilities() -> dict[str, Any]:
    return get_langchain_capabilities()


@router.post("/respond", response_model=None, dependencies=[Depends(_require_legacy_agent_enabled)])
def agent_respond(request: AgentRespondRequest) -> dict[str, Any]:
    """Run partner's email-respond flow: parse intent → plan → draft reply."""
    core_text = request.text
    email_text = request.email_text
    history_str = "\n".join(request.history) if request.history else ""

    parts = []
    if email_text and core_text != email_text:
        parts.append(f"Email Context:\n{email_text}\n")
    if history_str:
        parts.append(f"Conversation History:\n{history_str}\n")
    parts.append(f"User Request:\n{core_text}")

    combined_text = "\n".join(parts)

    return _serialize(
        _controller().respond_to_email(
            combined_text,
            inbox_context={
                "thread_id": request.thread_id,
                "email_id": request.email_id,
                "sender": request.sender,
                "email_text": email_text,
            },
        )
    )


@router.post("/execute", response_model=None, dependencies=[Depends(_require_legacy_agent_enabled)])
def agent_execute(request: ExecuteRequest) -> dict[str, Any]:
    return _serialize(_controller().execute_suggestion(request.action_type, request.payload))


@router.post("/review", response_model=None, dependencies=[Depends(_require_legacy_agent_enabled)])
def agent_review(request: ReviewRequest) -> dict[str, Any]:
    return _serialize(
        _controller().log_review_action(
            task_id=request.task_id,
            action_type=request.action_type,
            decision=request.decision,
        )
    )
