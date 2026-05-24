"""RecordedProvider — tape-backed LLM provider for deterministic tests.

Phase 7 M0.4. See PHASE_7_PLAN_V3.md §L.

Two modes:
- 'replay' (default for tests): look up request_hash in the tape JSON; return
  the recorded response. Raise on tape miss so missing fixtures are loud.
- 'record': pass through to a real LLMProvider; write request/response pairs
  to the tape file. Used to refresh fixtures during dev.

Stability rules for hashing:
- contents and function_declarations are normalized (json.dumps with
  sort_keys=True, ensure_ascii=True) before hashing.
- types.Content objects are coerced to plain dicts via model_dump(mode='json').
- system_instruction is a string already.

The tape file is plain JSON list-of-dicts; one entry per recorded call. Each
entry has: request_hash, request (normalized), response (LLMResponse dict),
recorded_at (ISO timestamp). The harness is *append-only* in record mode —
existing entries are never overwritten, so a re-record requires deleting the
tape first.

In M3 we'll extend this to cover generate_structured(...) once that protocol
method exists. For now, RecordedProvider implements generate_content only.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from google.genai import types

from backend.llm.providers import (
    LLMFunctionCallRequest,
    LLMProvider,
    LLMResponse,
)


Mode = Literal["record", "replay"]


class TapeMissError(KeyError):
    """Raised when replaying and the requested call is not in the tape."""


class RecordedProvider:
    """Tape-backed LLMProvider implementation.

    Args:
        tape_path: JSON file storing recorded (request, response) pairs.
        mode: 'record' to pass through + write; 'replay' to lookup + raise on miss.
        wrapped: required when mode='record'; the upstream provider to call.
    """

    def __init__(
        self,
        tape_path: Path,
        *,
        mode: Mode = "replay",
        wrapped: LLMProvider | None = None,
    ) -> None:
        if mode == "record" and wrapped is None:
            raise ValueError("RecordedProvider(mode='record') requires a wrapped provider")
        self._tape_path = Path(tape_path)
        self._mode = mode
        self._wrapped = wrapped
        self._entries: list[dict[str, Any]] = self._load_tape()

    # ----- public LLMProvider surface -----

    def generate_content(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str,
        function_declarations: list[dict[str, Any]],
    ) -> LLMResponse:
        normalized = _normalize_request(
            contents=contents,
            system_instruction=system_instruction,
            function_declarations=function_declarations,
        )
        request_hash = _hash_request(normalized)

        if self._mode == "replay":
            for entry in self._entries:
                if entry["request_hash"] == request_hash:
                    return _llm_response_from_dict(entry["response"])
            raise TapeMissError(
                f"No recorded response for request_hash={request_hash} in {self._tape_path.name}. "
                f"Re-record with mode='record' (and a wrapped provider) or fix the test input."
            )

        # mode == 'record'
        assert self._wrapped is not None  # for type-checker; constructor enforces
        response = self._wrapped.generate_content(
            contents=contents,
            system_instruction=system_instruction,
            function_declarations=function_declarations,
        )
        # Append-only — don't overwrite if hash already present (could be a
        # collision or test re-run; either way, surfacing is the right move).
        if any(e["request_hash"] == request_hash for e in self._entries):
            return response  # already recorded; pass through
        self._entries.append({
            "request_hash": request_hash,
            "request": normalized,
            "response": _llm_response_to_dict(response),
            "recorded_at": datetime.now(UTC).isoformat(),
        })
        self._save_tape()
        return response

    # ----- tape file I/O -----

    def _load_tape(self) -> list[dict[str, Any]]:
        if not self._tape_path.exists():
            return []
        try:
            return json.loads(self._tape_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Tape file is not valid JSON: {self._tape_path}") from exc

    def _save_tape(self) -> None:
        self._tape_path.parent.mkdir(parents=True, exist_ok=True)
        self._tape_path.write_text(
            json.dumps(self._entries, indent=2, sort_keys=False, ensure_ascii=True) + "\n",
            encoding="utf-8",
        )


# ---------------------------------------------------------------------------
# Request normalization + hashing
# ---------------------------------------------------------------------------

def _normalize_content(content: Any) -> dict[str, Any]:
    """Coerce a google.genai types.Content (or already-dict shape) to plain dict."""
    if isinstance(content, dict):
        return content
    if hasattr(content, "model_dump"):
        return content.model_dump(mode="json")
    raise TypeError(f"Cannot normalize content of type {type(content).__name__}")


def _normalize_request(
    *,
    contents: list[types.Content],
    system_instruction: str,
    function_declarations: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "system_instruction": system_instruction,
        "contents": [_normalize_content(c) for c in contents],
        "function_declarations": function_declarations,
    }


def _hash_request(normalized: dict[str, Any]) -> str:
    serialized = json.dumps(normalized, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Response (de)serialization
# ---------------------------------------------------------------------------

def _llm_response_to_dict(response: LLMResponse) -> dict[str, Any]:
    return {
        "text": response.text,
        "function_calls": [asdict(fc) for fc in response.function_calls],
    }


def _llm_response_from_dict(payload: dict[str, Any]) -> LLMResponse:
    fcs = [
        LLMFunctionCallRequest(
            id=str(fc["id"]),
            name=str(fc["name"]),
            args=dict(fc.get("args") or {}),
        )
        for fc in payload.get("function_calls", [])
    ]
    return LLMResponse(text=str(payload.get("text", "")), function_calls=fcs)
