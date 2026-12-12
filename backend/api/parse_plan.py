"""/parse, /plan, /documents/summarize endpoints.

Ported from partner's backend/main.py handlers for these three routes.
"""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from fastapi import Depends, APIRouter
from pydantic import BaseModel

from backend.core.planner import plan_from_intent
from backend.dependencies import charge_ai_request
from backend.core.telemetry import get_telemetry
from backend.services.docs_service import summarize_document
from backend.services.email_parser import parse_email
from backend.utils.mock_data import sample_availability


router = APIRouter(tags=["agent-planner"])


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return {key: _serialize(val) for key, val in asdict(value).items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    return value


class EmailRequest(BaseModel):
    text: str


class DocumentSummarizeRequest(BaseModel):
    document_query: str
    source_message: str = ""
    document_text: str = ""


@router.post("/parse", dependencies=[Depends(charge_ai_request)], response_model=None)
def parse(request: EmailRequest) -> dict[str, Any]:
    telemetry = get_telemetry()
    telemetry.log("parse_requested")
    parsed = parse_email(request.text)
    telemetry.log("parse_completed", intent_type=parsed.intent_type)
    return _serialize(parsed)


@router.post("/plan", dependencies=[Depends(charge_ai_request)], response_model=None)
def plan(request: EmailRequest) -> dict[str, Any]:
    telemetry = get_telemetry()
    telemetry.log("plan_requested")
    parsed = parse_email(request.text)
    plan_output = plan_from_intent(parsed, sample_availability(), source_message=request.text)
    telemetry.log("plan_completed", action_type=plan_output["action_type"])
    return _serialize(plan_output)


@router.post("/documents/summarize", dependencies=[Depends(charge_ai_request)], response_model=None)
def summarize_document_endpoint(request: DocumentSummarizeRequest) -> dict[str, Any]:
    telemetry = get_telemetry()
    telemetry.log("document_summarize_requested")
    fallback = request.document_text.strip() or None
    source = request.source_message.strip() or None
    result = summarize_document(request.document_query.strip(), fallback_text=fallback, source_message=source)
    telemetry.log("document_summarize_completed", title=result.title)
    return _serialize(result)
