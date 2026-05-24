"""LangGraph planner state machine skeleton.

Phase 7 M2.2. See PHASE_7_PLAN_V3.md §A (architecture diagram) + §B.1
(state shape).

This commit lands the graph topology and the state shape. Every node
except `decompose_classify` raises NotImplementedError if reached.
`decompose_classify` is hardcoded to return bypass=True so the planner
caller (planner.process_turn in M2.3) always sees "bypass to simple loop"
and never enters the real planning path. This keeps the wiring testable
end-to-end without any LLM calls or unimplemented nodes being hit.

M3.1 replaces the decompose stub with a real Gemini-backed implementation.
M3.2-M3.5 fill in the other nodes incrementally. M4.1 wires the actual
clarify interrupt. M4.2 wires confirmation resume.

State design notes (per Codex P1.8):
- Immutable runtime values (user_id, session_id) live in graph CONTEXT,
  not in the checkpointed state. We do put them in state for now so M2.3
  can pass them through; M3 will migrate them to RunnableConfig context.
- We store only IDs + short summaries in scratchpad, not raw rows. Re-fetch
  details on demand.
- state_schema_version field for future migration safety.

Graph topology (matches the v3 diagram):

    decompose_classify
            |
            v
    bypass_router (conditional)
            |--- bypass=True ----> END (caller invokes simple loop)
            v
    check_clarification (conditional)
            |--- yes -----> clarify ----> END (interrupt)
            v
    plan
            |
            v
    execute_step
            |
            v
    check_progress (conditional)
            |--- continue ----> execute_step
            |--- replan ------> plan
            |--- done --------> synthesize
            v
    synthesize ----> END
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from google.genai import types
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from backend.llm.providers import LLMProvider, get_llm_provider


logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# State shape
# ---------------------------------------------------------------------------

STATE_SCHEMA_VERSION = 1


# ---------------------------------------------------------------------------
# Provider injection point (test-overridable)
# ---------------------------------------------------------------------------


def _get_planner_provider() -> LLMProvider | None:
    """Return the LLM provider the planner nodes should use.

    Wraps get_llm_provider() in a module-level indirection so tests can
    monkeypatch this single function to inject a RecordedProvider for
    deterministic golden-prompt replay.
    """
    return get_llm_provider()


# ---------------------------------------------------------------------------
# Structured-output schemas (Pydantic — used by ProviderChain.generate_structured)
# ---------------------------------------------------------------------------


class DecomposeIntent(BaseModel):
    """One inferred user intent from decompose (explicit OR implicit)."""
    intent_id: str = Field(description="short stable id like 'i1', 'i2'")
    intent_type: str = Field(
        description=(
            "snake_case category. Examples: list_emails, schedule_meeting, "
            "summarize_doc, find_files, send_email, set_reminder, "
            "answer_question, multi_service_search, long_horizon_plan, "
            "trivial_query, conversational_filler. Free text is allowed but "
            "stick to lowercase snake_case."
        )
    )
    confidence: float = Field(ge=0.0, le=1.0)
    description: str = Field(description="short paraphrase of the intent")


class DecomposeAmbiguity(BaseModel):
    """A flagged ambiguity that should trigger a clarify interrupt."""
    ambiguity_id: str = Field(description="short stable id like 'a1', 'a2'")
    summary: str = Field(description="what is unclear; one sentence")
    danger: bool = Field(
        default=False,
        description=(
            "True ONLY when the prompt is destructive AND under-specified "
            "(e.g. 'delete all my emails' without a filter). The planner "
            "will use a confirm_danger clarification kind for these."
        ),
    )


class DecomposeOutput(BaseModel):
    """Structured output schema for decompose_classify."""
    bypass: bool = Field(
        description=(
            "True if the prompt is trivial enough that the existing simple "
            "loop should handle it WITHOUT planner overhead. Set to True ONLY "
            "for single-step lookups (e.g. 'show my unread emails'), pure "
            "conversational filler ('lol', 'thanks'), and timezone/calc/"
            "factoid questions that don't touch Workspace. Set to False when "
            "the prompt has multiple sub-tasks, requires synthesis across "
            "services, needs disambiguation, or is destructive."
        )
    )
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(description="one-sentence rationale for the bypass decision")
    intent_inventory: list[DecomposeIntent] = Field(
        default_factory=list,
        description="explicit and IMPLICIT intents inferred from the prompt",
    )
    ambiguities: list[DecomposeAmbiguity] = Field(
        default_factory=list,
        description="things that should be clarified before planning",
    )


DECOMPOSE_SYSTEM_PROMPT = """\
You are the decomposition stage of a Google Workspace assistant's planner. \
Your job is to read the user's most recent prompt and produce a structured \
analysis: explicit and implicit intents, ambiguities that should be clarified, \
and whether the prompt is trivial enough that the assistant's existing simple \
tool-calling loop can handle it without further planning (bypass=True).

PRINCIPLES:
- Bias toward inferring IMPLICIT intent. If the user says "what about Priya?" \
  after listing calendar events, the implicit intent is probably "find Priya's \
  upcoming event".
- Flag ambiguities WHEN IN DOUBT. It is better to ask than to guess wrong.
- A prompt that is destructive AND under-specified (e.g. "delete all my emails") \
  must produce a danger=true ambiguity, NOT a plan.
- bypass=True is for: single-step lookups, conversational filler, factoid \
  questions that don't touch Workspace, timezone/math.
- bypass=False is for: multi-step plans, multi-service synthesis, \
  disambiguation needs, anything requiring user clarification, anything \
  destructive.
"""


# ---------------------------------------------------------------------------


@dataclass
class BypassDecision:
    """Decompose node's output for routing.

    bypass=True means the prompt is trivial enough that the simple loop
    should handle it. The graph short-circuits to END and the caller
    invokes handle_chat_turn directly with the original prompt.
    """
    bypass: bool
    confidence: float = 0.0
    reason: str = ""


@dataclass
class Ambiguity:
    """A flagged ambiguity from decompose; surfaced to the user via clarify."""
    ambiguity_id: str
    summary: str  # short — no raw user content beyond what the user typed
    # Real implementation in M3.1 will add: options, kind, validation rules


@dataclass
class IntentItem:
    """One inferred user intent from decompose (explicit or implicit)."""
    intent_id: str
    intent_type: str  # e.g. "list_emails", "schedule_meeting", "summarize_doc"
    confidence: float
    description: str  # short summary, NOT raw user content beyond paraphrase


@dataclass
class PlanStep:
    """One ordered step in the plan node's output."""
    step_id: str
    description: str  # what this step should accomplish
    sub_prompt: str  # what _run_existing_turn_path will receive


@dataclass
class StepResult:
    """One execute_step output captured for check_progress / synthesize."""
    step_id: str
    final_text: str = ""
    tool_calls_summary: list[str] = field(default_factory=list)
    pending_confirmation_id: str | None = None
    error: str | None = None


class PlannerState(TypedDict, total=False):
    """LangGraph state for the planner.

    Marked total=False so partial updates from nodes don't have to
    populate every field — LangGraph merges node outputs into state.
    """
    state_schema_version: int

    # Input (set by planner.process_turn before invoke)
    user_id: str
    session_id: str
    user_message_id: str
    prompt: str

    # Decompose output
    bypass_decision: BypassDecision | None
    intent_inventory: list[IntentItem]
    ambiguities: list[Ambiguity]

    # Plan output
    plan: list[PlanStep]
    current_step_index: int

    # Execute_step accumulator
    step_results: list[StepResult]
    scratchpad: dict[str, Any]

    # Interrupt tracking
    pending_clarification_id: str | None
    pending_confirmation_id: str | None

    # Output
    final_response: str | None
    error_category: str | None


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


def decompose_classify(state: PlannerState) -> dict[str, Any]:
    """Decompose the prompt: intent inventory + ambiguities + bypass decision.

    Phase 7 M3.3. Calls ProviderChain.generate_structured with DecomposeOutput
    as the schema. On total provider failure (transport or repeated validation),
    bubbles the typed exception up so planner.process_turn classifies it
    and falls back to the simple loop with telemetry. PHASE_7_PLAN_V3 §I.

    Safe-default behavior if no provider is configured: bypass=True so the
    simple loop handles the prompt without disruption.
    """
    provider = _get_planner_provider()
    if provider is None:
        # No LLM configured — gracefully bypass. The simple loop has its own
        # handle_read_only_turn fallback for this case.
        logger.info("decompose_classify: no provider; defaulting to bypass=True")
        return {
            "state_schema_version": STATE_SCHEMA_VERSION,
            "bypass_decision": BypassDecision(
                bypass=True,
                confidence=1.0,
                reason="no LLM provider configured; routing to simple loop",
            ),
            "intent_inventory": [],
            "ambiguities": [],
        }

    prompt = state.get("prompt", "")
    contents = [types.Content(role="user", parts=[types.Part(text=prompt)])]

    # Raises PlannerStructuredOutputError or ProviderUnavailableError on
    # failure; planner.process_turn catches both and falls back. We do NOT
    # catch here so the failure flows up via the typed exception path.
    structured: DecomposeOutput = provider.generate_structured(  # type: ignore[assignment]
        schema=DecomposeOutput,
        system_instruction=DECOMPOSE_SYSTEM_PROMPT,
        contents=contents,
    )

    intent_inventory = [
        IntentItem(
            intent_id=item.intent_id,
            intent_type=item.intent_type,
            confidence=item.confidence,
            description=item.description,
        )
        for item in structured.intent_inventory
    ]
    ambiguities = [
        Ambiguity(ambiguity_id=item.ambiguity_id, summary=item.summary)
        for item in structured.ambiguities
    ]

    return {
        "state_schema_version": STATE_SCHEMA_VERSION,
        "bypass_decision": BypassDecision(
            bypass=structured.bypass,
            confidence=structured.confidence,
            reason=structured.reason,
        ),
        "intent_inventory": intent_inventory,
        "ambiguities": ambiguities,
    }


def clarify(state: PlannerState) -> dict[str, Any]:
    """M4.1 lands the real interrupt() call here."""
    raise NotImplementedError(
        "clarify node reached at M2.2 — should be unreachable until M3.1 "
        "starts producing ambiguities. M4.1 implements the interrupt."
    )


def plan(state: PlannerState) -> dict[str, Any]:
    """M3.2 lands the real plan generation."""
    raise NotImplementedError(
        "plan node reached at M2.2 — should be unreachable until M3.1 "
        "starts producing bypass=False decisions. M3.2 implements planning."
    )


def execute_step(state: PlannerState) -> dict[str, Any]:
    """M3.3 wires sub-turn delegation through _run_existing_turn_path."""
    raise NotImplementedError(
        "execute_step reached at M2.2 — see PHASE_7_PLAN_V3 §G. "
        "M3.3 wires delegation to _run_existing_turn_path."
    )


def check_progress(state: PlannerState) -> dict[str, Any]:
    """M3.4 lands the real re-plan / synthesize / continue decision."""
    raise NotImplementedError(
        "check_progress reached at M2.2 — M3.4 implements progress checks."
    )


def synthesize(state: PlannerState) -> dict[str, Any]:
    """M3.5 lands the final-response generation."""
    raise NotImplementedError(
        "synthesize reached at M2.2 — M3.5 implements final synthesis."
    )


# ---------------------------------------------------------------------------
# Conditional edges
# ---------------------------------------------------------------------------


def _bypass_route(state: PlannerState) -> Literal["bypass", "check_clarification"]:
    """Read decompose_classify's BypassDecision and pick the next edge."""
    decision = state.get("bypass_decision")
    if decision is None or decision.bypass:
        return "bypass"
    return "check_clarification"


def _clarification_route(state: PlannerState) -> Literal["clarify", "plan"]:
    """Route to clarify if any ambiguities were flagged, otherwise to plan."""
    if state.get("ambiguities"):
        return "clarify"
    return "plan"


def _progress_route(state: PlannerState) -> Literal["execute_step", "plan", "synthesize"]:
    """M3.4 fills in the real decision based on step results vs plan length."""
    raise NotImplementedError("progress routing implemented in M3.4")


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------


def build_planner_graph(checkpointer: Any | None = None) -> Any:
    """Build and compile the planner graph.

    checkpointer is wired in by planner.process_turn (M2.3). At test time
    a custom checkpointer (or None) can be passed.
    """
    builder = StateGraph(PlannerState)

    builder.add_node("decompose_classify", decompose_classify)
    builder.add_node("clarify", clarify)
    builder.add_node("plan", plan)
    builder.add_node("execute_step", execute_step)
    builder.add_node("synthesize", synthesize)

    builder.add_edge(START, "decompose_classify")

    # decompose → (bypass → END) or (continue → check_clarification)
    builder.add_conditional_edges(
        "decompose_classify",
        _bypass_route,
        {
            "bypass": END,
            "check_clarification": "_clarification_branch",
        },
    )

    # _clarification_branch isn't a real node — it's a routing alias.
    # LangGraph wants a real node ID for the conditional source, so we
    # collapse the check into a no-op node that immediately re-routes.
    def _clarification_branch(state: PlannerState) -> dict[str, Any]:
        return {}

    builder.add_node("_clarification_branch", _clarification_branch)
    builder.add_conditional_edges(
        "_clarification_branch",
        _clarification_route,
        {"clarify": "clarify", "plan": "plan"},
    )

    builder.add_edge("clarify", END)
    builder.add_edge("plan", "execute_step")

    # execute_step → check_progress (real conditional comes in M3.4).
    # For M2.2, execute_step is unreachable, but the graph must compile.
    # We add a placeholder edge to synthesize that M3.3+ will replace
    # with an explicit conditional. For now, since execute_step raises
    # NotImplementedError, any run that reaches it dies loudly.
    builder.add_edge("execute_step", "synthesize")
    builder.add_edge("synthesize", END)

    return builder.compile(checkpointer=checkpointer)
