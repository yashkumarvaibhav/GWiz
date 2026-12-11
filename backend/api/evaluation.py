"""/evaluation — user-feedback + NASA-TLX workload ratings.

Ported from partner's backend/main.py evaluation handlers.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.core.evaluation import EvaluationFeedback, NasaTlxRating, get_evaluation_store
from backend.core.telemetry import get_telemetry
from backend.dependencies import CurrentUser, get_current_user, require_operator
from backend.persistence.db import utc_now


router = APIRouter(prefix="/evaluation", tags=["evaluation"])


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _serialize(val) for key, val in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    return value


class EvaluationRequest(BaseModel):
    task_id: str
    ease_of_use: int
    trust: int
    productivity_gain: int
    mental_demand: int
    effort: int
    frustration: int
    notes: str = ""


class NasaTlxRequest(BaseModel):
    task_id: str
    mental_demand: int = Field(..., ge=0, le=100)
    physical_demand: int = Field(0, ge=0, le=100)
    context_switching: int = Field(0, ge=0, le=100)
    temporal_demand: int = Field(..., ge=0, le=100)
    performance: int = Field(..., ge=0, le=100)
    effort: int = Field(..., ge=0, le=100)
    frustration: int = Field(..., ge=0, le=100)
    notes: str = ""


@router.post("/feedback", response_model=None)
def evaluation_feedback(request: EvaluationRequest, user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    feedback = EvaluationFeedback(
        task_id=request.task_id,
        ease_of_use=request.ease_of_use,
        trust=request.trust,
        productivity_gain=request.productivity_gain,
        mental_demand=request.mental_demand,
        effort=request.effort,
        frustration=request.frustration,
        notes=request.notes,
        user_id=user.id,
        session_id=user.session_id,
    )
    try:
        return _serialize(get_evaluation_store().add_feedback(feedback, require_session=True))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired") from exc


@router.get("/feedback", response_model=None, dependencies=[Depends(require_operator)])
def evaluation_feedback_list() -> list[dict[str, Any]]:
    return _serialize(get_evaluation_store().list_feedback())


@router.get("/summary", response_model=None, dependencies=[Depends(require_operator)])
def evaluation_summary() -> dict[str, Any]:
    return get_evaluation_store().summarize_feedback()


@router.get("/session-metrics", response_model=None, dependencies=[Depends(require_operator)])
def evaluation_session_metrics() -> list[dict[str, Any]]:
    """Per-task session metrics derived from telemetry (duration, review actions, corrections)."""
    return _serialize(get_telemetry().summarize_tasks())


@router.post("/nasa-tlx", response_model=None)
def evaluation_nasa_tlx(request: NasaTlxRequest, user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    rating = NasaTlxRating(
        task_id=request.task_id,
        user_id=user.id,
        session_id=user.session_id,
        timestamp=utc_now(),
        mental_demand=request.mental_demand,
        physical_demand=request.physical_demand,
        context_switching=request.context_switching,
        temporal_demand=request.temporal_demand,
        performance=request.performance,
        effort=request.effort,
        frustration=request.frustration,
        notes=request.notes,
    )
    try:
        return _serialize(get_evaluation_store().add_nasa_tlx(rating, require_session=True))
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired") from exc


@router.get("/nasa-tlx", response_model=None, dependencies=[Depends(require_operator)])
def evaluation_nasa_tlx_list() -> list[dict[str, Any]]:
    return _serialize(get_evaluation_store().list_nasa_tlx())


@router.get("/nasa-tlx/summary", response_model=None, dependencies=[Depends(require_operator)])
def evaluation_nasa_tlx_summary() -> dict[str, Any]:
    return get_evaluation_store().summarize_nasa_tlx()
