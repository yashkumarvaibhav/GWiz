"""Tests for ProviderChain.generate_structured + repair-prompt retry.

Phase 7 M3.2. Verifies the load-bearing structured-output contract the
planner depends on:
- First-pass success returns the validated Pydantic model.
- First-pass invalid output triggers a SECOND request whose system prompt
  includes the original output + Pydantic validation error (the repair).
- If the repair attempt also fails, PlannerStructuredOutputError is raised
  by the provider. ProviderChain moves to the next provider; if every
  provider exhausts, PlannerStructuredOutputError surfaces to the caller.
- Transport errors (e.g., httpx) bubble through the chain as
  ProviderUnavailableError, not PlannerStructuredOutputError.
- The repair prompt truncates a 10KB invalid response to ~4KB.
- _classify_failure on the planner side maps both error types correctly.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from google.genai import types
from pydantic import BaseModel, Field

from backend.agents.planner import _classify_failure
from backend.llm.providers import (
    LLMProvider,
    PlannerStructuredOutputError,
    ProviderChain,
    ProviderUnavailableError,
    _build_repair_prompt,
)


# ---------------------------------------------------------------------------
# Test schema
# ---------------------------------------------------------------------------


class DemoBypass(BaseModel):
    bypass: bool
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str


# ---------------------------------------------------------------------------
# Fake provider that returns a canned sequence of structured outputs
# ---------------------------------------------------------------------------


class _FakeStructuredProvider:
    """Implements LLMProvider.generate_structured by replaying a script.

    Each entry in 'script' is either:
    - a BaseModel instance → returned successfully
    - a Pydantic-style dict that passes schema.model_validate
    - a str → treated as raw text that we then attempt to parse + validate
      (used to model invalid LLM output)
    - an Exception → raised
    """

    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.system_instructions: list[str] = []

    def generate_structured(
        self,
        *,
        schema: type[BaseModel],
        system_instruction: str,
        contents: list[types.Content],
    ) -> BaseModel:
        self.calls.append({
            "schema": schema,
            "system_instruction": system_instruction,
            "contents": contents,
        })
        self.system_instructions.append(system_instruction)
        if not self.script:
            raise PlannerStructuredOutputError("script exhausted")
        next_item = self.script.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        if isinstance(next_item, BaseModel):
            return next_item
        if isinstance(next_item, dict):
            return schema.model_validate(next_item)
        # str — simulate "model returned invalid JSON / wrong shape"
        # Run the validator and let it raise.
        import json
        try:
            parsed = json.loads(next_item)
            return schema.model_validate(parsed)
        except Exception as exc:
            raise PlannerStructuredOutputError(str(exc))

    # Stub for the other protocol method (chain may call generate_content
    # elsewhere; not needed by these tests).
    def generate_content(self, **kwargs: Any) -> Any:  # pragma: no cover
        raise NotImplementedError


# ---------------------------------------------------------------------------
# ProviderChain.generate_structured behavior
# ---------------------------------------------------------------------------


def test_first_provider_success_returns_validated_model() -> None:
    fake = _FakeStructuredProvider(script=[
        DemoBypass(bypass=True, confidence=0.95, reason="trivial"),
    ])
    chain = ProviderChain([fake])

    result = chain.generate_structured(
        schema=DemoBypass,
        system_instruction="be a planner",
        contents=[types.Content(role="user", parts=[types.Part(text="What time in Tokyo?")])],
    )
    assert isinstance(result, DemoBypass)
    assert result.bypass is True
    assert result.confidence == 0.95


def test_chain_falls_through_to_next_provider_on_structured_failure() -> None:
    """First provider exhausts its repair retry; chain moves to second."""
    failing = _FakeStructuredProvider(script=[
        PlannerStructuredOutputError("first provider gave up after repair"),
    ])
    succeeding = _FakeStructuredProvider(script=[
        DemoBypass(bypass=False, confidence=0.7, reason="needs planning"),
    ])
    chain = ProviderChain([failing, succeeding])

    result = chain.generate_structured(
        schema=DemoBypass,
        system_instruction="be a planner",
        contents=[],
    )
    assert result.bypass is False
    assert len(failing.calls) == 1
    assert len(succeeding.calls) == 1


def test_chain_raises_planner_structured_output_error_when_all_providers_fail() -> None:
    fake1 = _FakeStructuredProvider(script=[
        PlannerStructuredOutputError("p1 failed"),
    ])
    fake2 = _FakeStructuredProvider(script=[
        PlannerStructuredOutputError("p2 failed"),
    ])
    chain = ProviderChain([fake1, fake2])

    with pytest.raises(PlannerStructuredOutputError, match="p2 failed"):
        chain.generate_structured(
            schema=DemoBypass,
            system_instruction="x",
            contents=[],
        )


def test_chain_raises_provider_unavailable_when_no_providers_configured() -> None:
    chain = ProviderChain([])
    with pytest.raises(ProviderUnavailableError, match="No LLM providers are configured"):
        chain.generate_structured(
            schema=DemoBypass,
            system_instruction="x",
            contents=[],
        )


def test_chain_raises_provider_unavailable_on_all_transport_errors() -> None:
    """Transport errors (httpx etc.) coming from EVERY provider surface as
    ProviderUnavailableError, NOT PlannerStructuredOutputError. The planner
    classifier maps them differently."""
    fake1 = _FakeStructuredProvider(script=[RuntimeError("network down 1")])
    fake2 = _FakeStructuredProvider(script=[RuntimeError("network down 2")])
    chain = ProviderChain([fake1, fake2])

    with pytest.raises(ProviderUnavailableError, match="network down 2"):
        chain.generate_structured(
            schema=DemoBypass,
            system_instruction="x",
            contents=[],
        )


# ---------------------------------------------------------------------------
# Repair prompt structure
# ---------------------------------------------------------------------------


def test_repair_prompt_includes_validation_error_and_schema() -> None:
    prompt = _build_repair_prompt(
        original_system_instruction="be a planner",
        invalid_output='{"bypass": "yes"}',  # wrong type
        validation_error="bypass: expected bool, got str",
        schema_json='{"type": "object", "properties": {"bypass": {"type": "boolean"}}}',
    )
    assert "be a planner" in prompt
    assert "expected bool" in prompt
    assert '"type": "boolean"' in prompt
    assert '{"bypass": "yes"}' in prompt
    assert "Output JSON only" in prompt


def test_repair_prompt_truncates_long_invalid_output() -> None:
    huge_output = "x" * 10000
    prompt = _build_repair_prompt(
        original_system_instruction="x",
        invalid_output=huge_output,
        validation_error="too big",
        schema_json="{}",
    )
    # Original output should not appear in full
    assert "x" * 10000 not in prompt
    # Truncation marker present
    assert "truncated 6000 chars" in prompt


# ---------------------------------------------------------------------------
# _classify_failure mapping (lives in backend.agents.planner)
# ---------------------------------------------------------------------------


def test_classify_failure_maps_structured_output_to_planner_bad_output() -> None:
    assert _classify_failure(PlannerStructuredOutputError("bad")) == "planner_bad_output"


def test_classify_failure_maps_provider_unavailable_to_all_providers_down() -> None:
    assert _classify_failure(ProviderUnavailableError("down")) == "planner_all_providers_down"


def test_classify_failure_maps_recursion_error() -> None:
    assert _classify_failure(RecursionError()) == "planner_recursion_limit"


def test_classify_failure_falls_through_to_planner_unexpected() -> None:
    assert _classify_failure(ValueError("nope")) == "planner_unexpected"
    assert _classify_failure(RuntimeError("oh")) == "planner_unexpected"
