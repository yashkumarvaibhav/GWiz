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
from pydantic import BaseModel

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

    def generate_structured(
        self,
        *,
        schema: type[BaseModel],
        system_instruction: str,
        contents: list[types.Content],
    ) -> BaseModel:
        """Phase 7 M3.3: replay generate_structured calls from the tape.

        Tape entries for structured calls have:
          request: {kind: "structured", schema_name, system_instruction, contents}
          response: {kind: "structured", payload: <dict matching schema>}

        Replay returns schema.model_validate(payload). Record mode delegates
        to the wrapped provider and writes both request and response.
        """
        normalized = _normalize_structured_request(
            schema=schema,
            system_instruction=system_instruction,
            contents=contents,
        )
        request_hash = _hash_request(normalized)

        if self._mode == "replay":
            for entry in self._entries:
                if entry["request_hash"] == request_hash:
                    payload = entry["response"].get("payload", {})
                    return schema.model_validate(payload)
            prompt_preview = (
                contents[0].parts[0].text if contents and contents[0].parts else "<empty>"
            )
            raise TapeMissError(
                f"No recorded structured response for request_hash={request_hash} "
                f"in {self._tape_path.name}. schema={schema.__name__}, "
                f"prompt={prompt_preview!r}"
            )

        assert self._wrapped is not None
        response = self._wrapped.generate_structured(
            schema=schema,
            system_instruction=system_instruction,
            contents=contents,
        )
        if any(e["request_hash"] == request_hash for e in self._entries):
            return response
        self._entries.append({
            "request_hash": request_hash,
            "request": normalized,
            "response": {"kind": "structured", "payload": response.model_dump(mode="json")},
            "recorded_at": datetime.now(UTC).isoformat(),
        })
        self._save_tape()
        return response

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
            entries = json.loads(self._tape_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Tape file is not valid JSON: {self._tape_path}") from exc
        if not isinstance(entries, list):
            raise RuntimeError(f"Tape file must contain a JSON list: {self._tape_path}")
        return [_normalize_tape_entry(entry) for entry in entries]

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
        try:
            return types.Content.model_validate(content).model_dump(mode="json")
        except (TypeError, ValueError):
            pass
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
        "kind": "content",
        "system_instruction": system_instruction,
        "contents": [_normalize_content(c) for c in contents],
        "function_declarations": function_declarations,
    }


def _normalize_structured_request(
    *,
    schema: type[BaseModel],
    system_instruction: str,
    contents: list[types.Content],
) -> dict[str, Any]:
    return {
        "kind": "structured",
        "schema_name": schema.__name__,
        "schema_fields": sorted(schema.model_fields.keys()),
        "system_instruction": system_instruction,
        "contents": [_normalize_content(c) for c in contents],
    }


def _normalize_loaded_request(entry: dict[str, Any]) -> dict[str, Any]:
    request = dict(entry.get("request") or {})
    response = dict(entry.get("response") or {})
    kind = request.get("kind")
    if not kind:
        kind = "structured" if request.get("schema_name") or response.get("kind") == "structured" else "content"

    contents = [_normalize_content(c) for c in request.get("contents", [])]
    if kind == "structured":
        response_payload = response.get("payload") if isinstance(response.get("payload"), dict) else {}
        schema_fields = request.get("schema_fields")
        if schema_fields is None:
            schema_fields = sorted(response_payload.keys())
        return {
            "kind": "structured",
            "schema_name": str(request.get("schema_name") or ""),
            "schema_fields": sorted(schema_fields),
            "system_instruction": str(request.get("system_instruction") or ""),
            "contents": contents,
        }

    return {
        "kind": "content",
        "system_instruction": str(request.get("system_instruction") or ""),
        "contents": contents,
        "function_declarations": request.get("function_declarations") or [],
    }


def _normalize_tape_entry(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise RuntimeError("Tape entries must be JSON objects")

    normalized = dict(entry)
    normalized_request = _normalize_loaded_request(normalized)
    normalized["request"] = normalized_request

    request_hash = str(normalized.get("request_hash") or "")
    expected_hash = _hash_request(normalized_request)
    if not request_hash or request_hash.startswith("PLACEHOLDER") or request_hash != expected_hash:
        normalized["request_hash"] = expected_hash

    return normalized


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
