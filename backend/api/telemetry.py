"""/telemetry — event log inspection.

Ported from partner's backend/main.py @app.get("/telemetry"), /telemetry/summary,
and /telemetry/tasks handlers.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from fastapi import APIRouter, Depends

from backend.core.telemetry import get_telemetry
from backend.dependencies import require_operator


router = APIRouter(prefix="/telemetry", tags=["telemetry"], dependencies=[Depends(require_operator)])


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _serialize(val) for key, val in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    return value


@router.get("", response_model=None)
def list_telemetry() -> list[dict[str, Any]]:
    return _serialize(get_telemetry().list_events())


@router.get("/summary", response_model=None)
def telemetry_summary() -> dict[str, int]:
    return get_telemetry().summarize_by_name()


@router.get("/tasks", response_model=None)
def telemetry_tasks() -> list[dict[str, Any]]:
    return get_telemetry().summarize_tasks()
