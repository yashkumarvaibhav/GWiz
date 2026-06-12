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
import re
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from google.genai import types
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from backend.core.markdown_table_detector import contains_markdown_table
from backend.llm.providers import LLMProvider, SamplingParams, get_llm_provider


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


class DecomposeAmbiguityOption(BaseModel):
    """One candidate option if the LLM can pre-enumerate them (e.g.
    'did you mean Monday or Tuesday?'). For most ambiguities — like
    'which Vaibhav?' — candidates aren't known until a tool call later;
    those get filled in by check_progress instead."""
    id: str = Field(description="stable opaque id; the value passed back to the planner")
    label: str = Field(description="human-readable choice text")
    secondary: str = Field(default="", description="optional helper text")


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
    options: list[DecomposeAmbiguityOption] = Field(
        default_factory=list,
        description=(
            "Pre-enumerated candidates if the LLM can list them from the "
            "prompt alone (e.g. 'send to alice@x.x or alice@y.y?' — both "
            "addresses are in the prompt). Leave empty if candidates "
            "require a tool call to discover; check_progress will surface "
            "them after the relevant step runs."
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
- USE THE CONVERSATION HISTORY. If the most recent assistant turn asked a \
  question (e.g. "Which Vaibhav?") and the user's new prompt is a short \
  answer to that question (e.g. "Vaibhav Tripathi"), the resolved intent is \
  to ACT on the original request using the answer — do NOT flag a fresh \
  ambiguity for the same thing the user just answered, and do NOT bypass \
  with the short answer as if it were a standalone prompt. Combine them: \
  the inferred intent is the original request, now with the disambiguated \
  entity in scope. Mention this in the description so the plan node has \
  the full context.
- Flag ambiguities WHEN IN DOUBT — but only for things NOT yet resolved by \
  prior turns. If the user already answered "which Priya?" earlier, don't \
  ask again on the next turn.
- A prompt that is destructive AND under-specified (e.g. "delete all my emails") \
  must produce a danger=true ambiguity, NOT a plan.
- bypass=True is for: single-step lookups, conversational filler, factoid \
  questions that don't touch Workspace, timezone/math. NOT for short \
  answers to a prior assistant question — those should produce a real plan.
- bypass=True also for single-action requests about a staged attachment \
  (see any [attachments] note in the conversation): "upload this to drive", \
  "what's in the attached file", "summarize the attachment". The simple loop \
  has read_staged_attachment + drive_upload_staged and handles these in one \
  pass; planning adds minutes of overhead for no benefit.
- bypass=False is for: multi-step plans, multi-service synthesis, \
  disambiguation needs, anything requiring user clarification, anything \
  destructive, and answers to prior assistant questions that resume an \
  earlier multi-step request.
"""


# ---------------------------------------------------------------------------
# Plan schema + system prompt
# ---------------------------------------------------------------------------


class PlanStepOutput(BaseModel):
    """One step in the planner's ordered plan."""
    step_id: str = Field(description="short stable id like 's1', 's2'")
    description: str = Field(description="what this step accomplishes; one sentence")
    sub_prompt: str = Field(
        description=(
            "the natural-language prompt that will be sent to the simple loop "
            "(handle_chat_turn) to execute this step. Should read like a "
            "self-contained user request — e.g. 'list my unread Gmail messages "
            "from the last 7 days'."
        )
    )


class PlanOutput(BaseModel):
    steps: list[PlanStepOutput] = Field(
        description=(
            "ordered list of plan steps. Each step is executed by delegating "
            "to the existing simple tool-calling loop with sub_prompt as the "
            "user message. Aim for 2-8 steps; rarely more than 10."
        )
    )


PLAN_SYSTEM_PROMPT = """\
You are the planning stage of a Google Workspace assistant. You are given the \
user's prompt and a list of inferred intents. Produce an ORDERED list of plan \
steps that, when executed in sequence by a downstream tool-calling loop, will \
accomplish the user's goal.

EACH STEP MUST:
- Have a clear, atomic action (one service + one verb when possible).
- Have a self-contained sub_prompt that the downstream loop can act on \
  without seeing the original user prompt.
- Be ordered so later steps can use earlier results.

KEEP THE PLAN SHORT. 2-5 steps is typical. 6-8 acceptable. >10 is wrong — \
the user wants progress, not exhaustive coverage.

If a step would be destructive (gmail.send, calendar.delete, drive.delete), \
the downstream loop will gate it through the confirmations table — you don't \
need to worry about that here.
"""


# ---------------------------------------------------------------------------
# check_progress schema + system prompt
# ---------------------------------------------------------------------------


class ProgressClarificationOption(BaseModel):
    """One candidate the user must pick from. Used when check_progress
    surfaces options discovered mid-plan (e.g. 'which Vaibhav?' after a
    contact lookup)."""
    id: str = Field(description="stable opaque id passed back to the planner")
    label: str = Field(description="human-readable choice text")
    secondary: str = Field(default="")


class ProgressDecisionOutput(BaseModel):
    """Routing decision after one execute_step iteration."""
    next_action: Literal["continue", "replan", "synthesize", "needs_clarification"] = Field(
        description=(
            "'continue' if there are more plan steps to run, "
            "'synthesize' if enough info has been gathered to answer the user, "
            "'replan' if the plan is stuck or wrong and needs revision, "
            "'needs_clarification' if the step result revealed multiple "
            "candidates the user must pick from before further action — "
            "prefer this over 'synthesize' with a question in prose so the "
            "user gets a typed clarification card instead of free text."
        )
    )
    reason: str = Field(description="one-sentence rationale")
    clarification_question: str = Field(
        default="",
        description=(
            "One-sentence question to ask the user. Required only when "
            "next_action='needs_clarification'."
        ),
    )
    clarification_options: list[ProgressClarificationOption] = Field(
        default_factory=list,
        description=(
            "Candidate options for needs_clarification. Each option's id is "
            "what the planner will receive back; use the underlying value "
            "(email, doc id, etc.) as the id and a readable description as "
            "the label. Required (non-empty) when next_action="
            "'needs_clarification'."
        ),
    )


PROGRESS_SYSTEM_PROMPT = """\
You are the progress-check stage of a Google Workspace assistant's planner. \
Given the original user prompt, the conversation history, the plan, and \
the results so far, decide what to do next.

- 'continue' if there are more plan steps to run AND the results so far don't \
  yet answer the user's question.
- 'synthesize' if the user's question can already be answered with the \
  information collected so far, OR if all plan steps have been executed.
- 'replan' if a step failed badly OR the results revealed the plan was \
  wrong, AND a revised plan would help.
- 'needs_clarification' if a step result reveals multiple candidates the \
  user must pick from (e.g. searching contacts for 'Priya' returned 3 \
  matches, or fetching events for 'demo meeting' returned 2). Prefer this \
  STRONGLY over 'synthesize' with a question in prose: the user will get \
  a selectable card with proper option ids instead of typing the answer \
  back as text.

CRITICAL: If the conversation history shows you already asked the same \
clarification recently AND the user answered it (look for short user replies \
right after an assistant question), DO NOT pick 'needs_clarification' again. \
Use the answer to filter results and pick 'continue' or 'synthesize'. \
Re-asking the same question loops the user.

When you choose 'needs_clarification' you MUST populate clarification_question \
(one sentence) and clarification_options (a list of {id, label} for each \
candidate). The id is what the planner will receive back — use the underlying \
unique value (email, document id, calendar event id) so downstream steps can \
act on it without ambiguity. NEVER pick 'synthesize' with a question like \
"Which X?" in the response text — that's what 'needs_clarification' is for.

Avoid 'replan' unless really stuck — it doubles cost. Default to 'continue' \
when in doubt and there are more steps to run; default to 'synthesize' when \
there are no more steps AND no choice the user needs to make.
"""


# ---------------------------------------------------------------------------
# Synthesize schema + system prompt
# ---------------------------------------------------------------------------


class StructuredBlockRef(BaseModel):
    """A reference to a structured block produced by an earlier execute_step.
    Used by synthesize to declare placement order without paraphrasing cells."""
    step_id: str = Field(description="The step_id whose StepResult contains this block")
    index: int = Field(description="Zero-based index into that step's structured_blocks list")


class SynthesizeOutput(BaseModel):
    """Final-response output from synthesize (R4 / PR-2 #17).

    The synthesize node never paraphrases numeric cells. It writes prose and
    declares the order in which structured blocks (already validated by R2's
    present_table dispatcher in the per-step sub-turn) should be spliced in.
    Code does the splice; the LLM does not see cell values as editable prose.
    """
    response_prose: str = Field(
        description=(
            "natural-language prose around the structured blocks. MUST NOT "
            "transcribe numeric cell values from any step's structured_blocks "
            "into the prose — the blocks are rendered separately by code "
            "below the prose. May reference blocks using placeholders of the "
            "form {{block_<step_id>_<index>}} which code substitutes with the "
            "block's title. Do NOT emit Markdown tables for tool-grounded "
            "data — the structured blocks ARE the tables."
        )
    )
    structured_block_order: list[StructuredBlockRef] = Field(
        default_factory=list,
        description=(
            "Order in which structured blocks should be rendered. "
            "Blocks not listed here are appended at the end in the order "
            "they were produced. Duplicates are dropped."
        ),
    )


SYNTHESIZE_SYSTEM_PROMPT = """\
You are the final-response stage of a Google Workspace assistant's planner. \
Given the user's original prompt, the inferred intents, the executed plan, \
each step's prose result, and the validated STRUCTURED BLOCKS some steps \
produced, write a single coherent natural-language response.

CRITICAL — STRUCTURED BLOCKS RULE:
- Each step may have produced one or more validated structured tables. \
  They appear in the "STRUCTURED BLOCKS" section below as (step_id, index, \
  title) entries. They are already provenance-checked by the backend.
- You MUST NOT transcribe their numeric cell values into your prose. \
  Code splices them into the rendered output below the prose.
- Reference them inline using `{{block_<step_id>_<index>}}` placeholders \
  (e.g. "Your grades are summarised in {{block_s1_0}}."). Code substitutes \
  each placeholder with the block's title.
- Declare placement order in structured_block_order. Any block you don't \
  reference is appended at the end in produced order. Duplicates ignored.
- Do NOT emit Markdown tables anywhere in response_prose. The structured \
  blocks ARE the tables.

PRINCIPLES:
- Synthesize across step results. Do not just dump them.
- Format response_prose as rich, well-structured markdown (it renders in a \
  chat UI). NO TABLES — but use everything else liberally where it helps:
  - `### Subheadings` when the answer has distinct sections.
  - **Bold** the key facts the user asked for: names, dates, deadlines, \
    counts, decisions.
  - `-` bullet lists for enumerations of 3+ items; numbered lists for \
    ordered steps.
  - `inline code` for IDs, file names, paths, and argv tokens.
  - > blockquotes when quoting email or document content verbatim.
  - `[short label](url)` for every link — never paste a raw URL as \
    visible text.
  - Short paragraphs: one idea each, blank line between them.
- Do NOT fabricate. If a step failed or returned nothing useful, say so \
  honestly instead of inventing content.
- Do NOT repeat the user's prompt back to them.
- Be concise. The user wants the answer, not a recap of the journey.
- If some plan steps couldn't be completed, name the gap clearly and \
  offer the partial answer you do have.

CRITICAL — DO NOT ASK CLARIFYING QUESTIONS HERE: If the step results show \
multiple candidates the user must choose between (e.g. "found 3 Vaibhavs"), \
that means check_progress missed a 'needs_clarification' decision. Surface \
the situation factually ("Found 3 matching contacts — none selected.") \
instead of asking the user "Which one?" in prose. Questions in prose break \
the typed clarification flow and lead to the user retyping answers that \
the planner can't reliably parse.
"""


# Max EXECUTE_STEP iterations per turn. Hard cap; check_progress should
# normally drive completion before this fires. If hit, the planner forces
# synthesize with partial results.
MAX_PLANNER_STEPS = 8
# Max times check_progress may route back to plan within one turn. Each
# replan costs a full plan + execute cycle; past this the planner must
# synthesize whatever it has.
MAX_REPLANS = 2
PROGRESS_RESULT_MAX_CHARS = 2000
_EMAIL_RE = r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}"
_CONTACT_CANDIDATE_RE = re.compile(
    r"(?:^|[\s\n])(?:\d{1,2}[.)]\s+|[-*]\s+)"
    r"(?P<label>[^@\n<>]{1,120}?)"
    r"(?:\s*[-\u2013\u2014]\s*|\s*<|\s*\()\s*"
    rf"(?P<email>{_EMAIL_RE})",
    re.IGNORECASE,
)


def _clarification_answers(state: PlannerState) -> list[dict[str, Any]]:
    scratchpad = state.get("scratchpad") or {}
    answers = scratchpad.get("clarification_answers") or []
    return [answer for answer in answers if isinstance(answer, dict)]


def _selected_clarification_ids(state: PlannerState) -> set[str]:
    selected: set[str] = set()
    for answer in _clarification_answers(state):
        for item in answer.get("selected_option_ids") or []:
            selected.add(str(item))
    return selected


def _progress_result_excerpt(text: str) -> str:
    text = str(text or "")
    if len(text) <= PROGRESS_RESULT_MAX_CHARS:
        return text
    return text[:PROGRESS_RESULT_MAX_CHARS] + " ...[truncated]"


def _clean_candidate_label(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip(" -:;,.()[]")


def _recover_contact_options_from_step_results(
    step_results: list[StepResult],
) -> list[ProgressClarificationOption]:
    """Recover all attendee candidates from resolve_attendee prose.

    The progress LLM decides whether to ask a clarification, but the option
    list should not depend on it copying a long contact list perfectly.
    """
    recovered: list[ProgressClarificationOption] = []
    seen: set[str] = set()
    for result in step_results:
        summary = " ".join(str(item) for item in (result.tool_calls_summary or []))
        text = str(result.final_text or "")
        haystack = f"{summary} {text}".lower()
        if "@" not in text:
            continue
        if "resolve_attendee" not in haystack and not any(
            marker in haystack
            for marker in (
                "contacts for",
                "contact for",
                "multiple contacts",
                "multiple matches",
                "candidates for",
            )
        ):
            continue

        for match in _CONTACT_CANDIDATE_RE.finditer(text):
            email = match.group("email").strip()
            key = email.lower()
            if not email or key in seen:
                continue
            label = _clean_candidate_label(match.group("label")) or email
            recovered.append(
                ProgressClarificationOption(
                    id=email,
                    label=label,
                    secondary=email if label != email else "",
                )
            )
            seen.add(key)
    return recovered


def _merge_progress_options(
    primary: list[ProgressClarificationOption],
    recovered: list[ProgressClarificationOption],
) -> list[ProgressClarificationOption]:
    merged: list[ProgressClarificationOption] = []
    seen: set[str] = set()
    for option in [*primary, *recovered]:
        option_id = str(option.id or "").strip()
        if not option_id:
            continue
        key = option_id.lower()
        if key in seen:
            continue
        label = str(option.label or "").strip() or option_id
        secondary = str(option.secondary or "").strip()
        merged.append(
            ProgressClarificationOption(
                id=option_id,
                label=label,
                secondary=secondary,
            )
        )
        seen.add(key)
    return merged


def _format_clarification_answers(state: PlannerState) -> str:
    """Render answered clarification cards for planner prompts.

    The text is intentionally direct and repetitive because this block is
    load-bearing: downstream planning and execution must not ask the user
    to pick the same person/event/file again.
    """
    lines: list[str] = []
    for index, answer in enumerate(_clarification_answers(state), start=1):
        question = str(answer.get("question") or "").strip()
        answer_text = str(answer.get("answer") or "").strip()
        selected_options = answer.get("selected_options") or []
        option_labels: list[str] = []
        if isinstance(selected_options, list):
            for option in selected_options:
                if not isinstance(option, dict):
                    continue
                label = str(option.get("label") or "").strip()
                option_id = str(option.get("id") or "").strip()
                secondary = str(option.get("secondary") or "").strip()
                if label and option_id and option_id != label:
                    rendered = f"{label} <{option_id}>"
                else:
                    rendered = label or option_id
                if secondary and secondary not in rendered:
                    rendered = f"{rendered} ({secondary})"
                if rendered:
                    option_labels.append(rendered)
        if option_labels:
            answer_text = ", ".join(option_labels)
        elif not answer_text:
            selected_ids = [str(item) for item in (answer.get("selected_option_ids") or [])]
            answer_text = ", ".join(selected_ids)
        if not answer_text:
            continue
        prefix = f"{index}. "
        if question:
            lines.append(f"{prefix}Question: {question}\n   User selected: {answer_text}")
        else:
            lines.append(f"{prefix}User selected: {answer_text}")
    return "\n".join(lines)


def _format_history_excerpt(history: list[dict], *, max_turns: int = 6, max_chars: int = 4000) -> str:
    """Format the last few transcript turns for inclusion in planner prompts.

    Codex #4 / Bug 1: the planner nodes only saw the current turn's
    `prompt`; multi-turn references ("him", "that one") lost their
    antecedent. We now stitch in the last few turns so decompose +
    plan + synthesize can resolve them.
    """
    if not history:
        return ""
    relevant = [
        m for m in history
        if str(m.get("role", "")) in ("user", "assistant")
        and str(m.get("content", "")).strip()
    ]
    if not relevant:
        return ""
    tail = relevant[-max_turns:]
    lines: list[str] = []
    total_chars = 0
    for m in tail:
        role = str(m.get("role", ""))
        content = str(m.get("content", "")).strip()
        if not content:
            continue
        if len(content) > 800:
            content = content[:800] + " ...[truncated]"
        line = f"[{role}] {content}"
        if total_chars + len(line) > max_chars:
            break
        lines.append(line)
        total_chars += len(line)
    excerpt = "\n".join(lines)

    # Staged attachments ride user messages' view_context; surface them so
    # decompose/plan know a file hand-off is available. The sub-turn loop
    # re-validates ids against the uploads store before announcing them.
    from backend.chat_engine import _extract_turn_attachments

    attachments = _extract_turn_attachments(history)
    if attachments:
        names = ", ".join(f"{item['filename']} ({item['mime_type']})" for item in attachments[:5])
        note = (
            f"[attachments] The user has staged file(s): {names}. "
            "Execute steps can READ their content with the read_staged_attachment "
            "tool and UPLOAD them to Drive with drive_upload_staged — plan an "
            "upload ONLY if the user asked for one; a question about a file's "
            "content needs reading, not uploading. Emailing attachments and "
            "Classroom submissions are NOT supported yet: if asked, plan a single "
            "step that says so and offers the Drive-link or Gmail-panel-compose "
            "alternative."
        )
        excerpt = f"{excerpt}\n{note}" if excerpt else note
    return excerpt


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
class AmbiguityOption:
    """One candidate the user can pick from when answering a clarification."""
    id: str   # stable opaque id (often the email/url/etc.)
    label: str
    secondary: str = ""  # optional helper text


@dataclass
class Ambiguity:
    """A flagged ambiguity from decompose; surfaced to the user via clarify."""
    ambiguity_id: str
    summary: str  # short — no raw user content beyond what the user typed
    danger: bool = False
    # When present, clarify renders single_choice (or multi if validation
    # says so) with these specific options. When empty, falls back to
    # free_text. Populated by decompose if it can pre-enumerate, OR by
    # check_progress after a tool call discovers candidates mid-plan.
    options: list[AmbiguityOption] = field(default_factory=list)
    allow_free_text: bool = True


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
    # HALLUCINATION_MITIGATION_PLAN.md §5 R4 + §14 PR-2 #16. Validated
    # `present_table` blocks produced inside this step's sub-turn. PR-2 #17
    # consumes these in synthesize: the final response is assembled by code
    # via placeholder substitution, so cells are never paraphrased by the
    # synthesize LLM.
    structured_blocks: list[dict[str, Any]] = field(default_factory=list)
    # Review fix Block #1: full ToolExecutions from the sub-turn. Without
    # this, planner.py's process_turn returns tool_calls=[] and sessions.py
    # both (a) marks the turn as not tool-grounded (R1 won't arm next
    # turn) and (b) never persists the present_table tool_call_ids the
    # frontend needs for provenance click-through.
    tool_calls: list[Any] = field(default_factory=list)


class PlannerState(TypedDict, total=False):
    """LangGraph state for the planner.

    Marked total=False so partial updates from nodes don't have to
    populate every field — LangGraph merges node outputs into state.
    """
    state_schema_version: int

    # Input (set by planner.process_turn before invoke)
    user_id: str
    user_email: str          # Codex #4: required by calendar_agent + OAuth-aware sub-turns
    granted_scopes: list[str] # Codex #4: required by sub-turns that check scope before acting
    session_id: str
    user_message_id: str
    prompt: str
    conversation_history: list[dict]  # Codex #4 / Bug 1: prior turns so multi-turn context survives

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

    # check_progress routing decision (read by _progress_route)
    _progress_decision: str | None
    _progress_reason: str | None

    # Output
    final_response: str | None
    # R4 / PR-2 #17: validated structured blocks spliced into the final
    # response by code (NOT paraphrased by synthesize). Surfaced on
    # TurnResult.metadata.structured_blocks by planner.process_turn.
    final_structured_blocks: list[dict[str, Any]]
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
    history_excerpt = _format_history_excerpt(state.get("conversation_history") or [])
    if history_excerpt:
        user_text = (
            "RECENT CONVERSATION (for context — resolve pronouns like "
            "'him'/'that'/'them' against these prior turns):\n"
            f"{history_excerpt}\n\n"
            f"CURRENT USER PROMPT:\n{prompt}"
        )
    else:
        user_text = prompt
    contents = [types.Content(role="user", parts=[types.Part(text=user_text)])]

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
        Ambiguity(
            ambiguity_id=item.ambiguity_id,
            summary=item.summary,
            danger=item.danger,
            options=[
                AmbiguityOption(id=opt.id, label=opt.label, secondary=opt.secondary)
                for opt in (item.options or [])
            ],
            allow_free_text=not item.danger,
        )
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
    """Surface the first ambiguity to the user via a LangGraph interrupt.

    Phase 7 M4.1. PHASE_7_PLAN_V3 §E. Wraps the typed Clarification
    payload in interrupt() so the graph pauses, state checkpoints to the
    SqliteSaver, and process_turn re-raises GraphInterrupt to the API
    layer. The frontend (M4.3) renders a <ClarificationCard>; the user's
    answer arrives at POST /sessions/{sid}/clarifications/{id}/answer
    (defined in backend/api/clarifications.py).

    On resume, Command(resume=ClarificationAnswer) flows back here and
    is returned in the answer variable. M4.1 stores it on state for
    plan/decompose to read on the next iteration.
    """
    from langgraph.types import interrupt
    import hashlib

    ambiguities: list[Ambiguity] = state.get("ambiguities") or []
    if not ambiguities:
        # Defensive: bypass_route shouldn't have brought us here. Skip.
        return {"pending_clarification_id": None}

    # Take the first ambiguity. Multi-ambiguity flow (chain of clarifications)
    # is a future enhancement; M4 ships single-question UX.
    first = ambiguities[0]
    # Codex #5: clarification_id must be DETERMINISTIC. LangGraph re-runs
    # the node from the top on resume; uuid4() would generate a fresh id
    # each replay, leading to scratchpad recording the wrong id (different
    # from what the user actually answered against). Derive from inputs
    # that are stable across replays.
    planner_run_id = state.get("user_message_id", "")
    ambiguity_count = len(state.get("scratchpad", {}).get("clarification_answers", []))
    id_seed = f"{planner_run_id}|{first.ambiguity_id}|{ambiguity_count}".encode("utf-8")
    clarification_id = f"clar_{hashlib.sha256(id_seed).hexdigest()[:16]}"

    # Build the typed payload the frontend will render.
    # Kind: single_choice when we have concrete options (from decompose
    # pre-enumeration OR check_progress mid-plan discovery); free_text
    # otherwise. allow_free_text lets the user override the option list
    # via a custom answer when the choices are imperfect.
    if first.danger:
        kind = "confirm_danger"
        free_text_allowed = False
        options_payload = [
            {
                "id": "confirm",
                "label": "Yes, continue with this broad action",
                "secondary": "No Workspace change will run until the normal mutation confirmation step.",
            }
        ]
    else:
        options_payload = [
            {"id": opt.id, "label": opt.label, "secondary": opt.secondary}
            for opt in (first.options or [])
        ]
    if not first.danger and options_payload:
        kind = "single_choice"
        free_text_allowed = bool(first.allow_free_text)
    elif not first.danger:
        kind = "free_text"
        free_text_allowed = True
    payload = {
        "kind": kind,
        "clarification_id": clarification_id,
        "question": first.summary,
        "free_text_allowed": free_text_allowed,
        "options": options_payload,
    }

    # interrupt() raises GraphInterrupt internally; langgraph surfaces it
    # in the result dict via __interrupt__. process_turn detects and
    # re-raises. Resume happens via Command(resume=<ClarificationAnswer>).
    answer = interrupt(payload)

    # On resume: persist the user's answer onto state. Subsequent runs of
    # plan/decompose will see it. The ambiguity is consumed; pop it from
    # the list.
    remaining = ambiguities[1:]
    selected_ids: list[str] = []
    selected_options: list[dict[str, str]] = []
    answer_text = ""
    if isinstance(answer, dict):
        answer_text = str(answer.get("free_text") or "").strip()
        selected = answer.get("selected_option_ids") or []
        if isinstance(selected, list):
            selected_ids = [str(s) for s in selected if str(s)]

    option_by_id = {str(opt.id): opt for opt in (first.options or [])}
    for selected_id in selected_ids:
        option = option_by_id.get(selected_id)
        if option is None:
            continue
        selected_options.append({
            "id": selected_id,
            "label": option.label,
            "secondary": option.secondary,
        })

    if not answer_text:
        if selected_options:
            rendered: list[str] = []
            for option in selected_options:
                label = option.get("label") or option.get("id") or ""
                option_id = option.get("id") or ""
                rendered.append(f"{label} <{option_id}>" if option_id and option_id != label else label)
            answer_text = ", ".join(item for item in rendered if item)
        elif selected_ids:
            answer_text = ", ".join(selected_ids)

    scratchpad = dict(state.get("scratchpad") or {})
    scratchpad.setdefault("clarification_answers", []).append({
        "clarification_id": clarification_id,
        "question": first.summary,
        "answer": answer_text,
        "selected_option_ids": selected_ids,
        "selected_options": selected_options,
        "free_text": str(answer.get("free_text") or "").strip() if isinstance(answer, dict) else "",
    })
    return {
        "ambiguities": remaining,
        "pending_clarification_id": None,
        "scratchpad": scratchpad,
    }


def plan(state: PlannerState) -> dict[str, Any]:
    """Generate the ordered plan steps via structured output.

    Phase 7 M3.4. Consumes the intent_inventory from decompose; produces
    a list of PlanSteps. On structured-output failure, raises so
    process_turn falls back to the simple loop.
    """
    provider = _get_planner_provider()
    if provider is None:
        # No provider — should not happen because decompose would have set
        # bypass=True. But guard anyway: empty plan signals check_progress
        # to synthesize immediately with whatever (nothing) is there.
        return {
            "plan": [],
            "current_step_index": 0,
            "step_results": list(state.get("step_results") or []),
            "scratchpad": dict(state.get("scratchpad") or {}),
        }

    prompt = state.get("prompt", "")
    intent_summary = "\n".join(
        f"- [{item.intent_id}] {item.intent_type} (conf={item.confidence:.2f}): {item.description}"
        for item in (state.get("intent_inventory") or [])
    ) or "(no inventory)"
    history_excerpt = _format_history_excerpt(state.get("conversation_history") or [])
    history_block = (
        f"RECENT CONVERSATION:\n{history_excerpt}\n\n" if history_excerpt else ""
    )
    clarification_block = _format_clarification_answers(state)
    clarification_text = (
        "USER CLARIFICATION ANSWERS ALREADY PROVIDED "
        "(do not ask these again; use them in every relevant step):\n"
        f"{clarification_block}\n\n"
        if clarification_block else ""
    )
    executed_steps: list[StepResult] = state.get("step_results") or []
    executed_text = ""
    if executed_steps:
        executed_lines = "\n".join(
            f"- {sr.step_id}: {_progress_result_excerpt(sr.final_text)[:300]}"
            for sr in executed_steps
        )
        executed_text = (
            "STEPS ALREADY EXECUTED THIS TURN (their effects are real — "
            "NEVER plan a step that repeats one of these actions, e.g. "
            "re-uploading a file that already uploaded; build on the "
            "results instead):\n"
            f"{executed_lines}\n\n"
        )
    plan_user_text = (
        f"{history_block}"
        f"USER PROMPT:\n{prompt}\n\n"
        f"INFERRED INTENTS:\n{intent_summary}\n\n"
        f"{clarification_text}"
        f"{executed_text}"
        "Produce the ordered plan."
    )
    contents = [types.Content(role="user", parts=[types.Part(text=plan_user_text)])]
    structured: PlanOutput = provider.generate_structured(  # type: ignore[assignment]
        schema=PlanOutput,
        system_instruction=PLAN_SYSTEM_PROMPT,
        contents=contents,
    )

    plan_steps = [
        PlanStep(
            step_id=step.step_id,
            description=step.description,
            sub_prompt=step.sub_prompt,
        )
        for step in structured.steps
    ]
    return {
        "plan": plan_steps,
        "current_step_index": 0,
        # Replan must NOT erase what already ran: step_results carry the
        # evidence of executed (possibly irreversible) actions, and the
        # MAX_PLANNER_STEPS budget in check_progress counts them. Wiping
        # them here let a replan loop re-run mutations and spin until the
        # graph recursion limit.
        "step_results": list(state.get("step_results") or []),
        "scratchpad": dict(state.get("scratchpad") or {}),
    }


def execute_step(state: PlannerState) -> dict[str, Any]:
    """Execute one plan step by delegating to the simple loop.

    Phase 7 M3.4. PHASE_7_PLAN_V3 §G + §C.

    If the sub-turn produces a pending_confirmation, we:
      1. Compute a stable nonce = sha256(planner_run_id, step_id, preview).
      2. Idempotently get-or-create a confirmation row tagged with planner
         metadata. The DB-level partial unique index makes this safe even
         under LangGraph node replay.
      3. Update the planner_run row to interrupted_confirm.
      4. interrupt() with a ConfirmationRequest payload. M4.2 wires the
         resume endpoint.

    Otherwise: capture the StepResult and increment current_step_index.
    """
    from langgraph.types import interrupt
    from backend.chat_engine import _run_existing_turn_path
    from backend.persistence.db import (
        compute_confirmation_nonce,
        get_or_create_confirmation_for_planner_step,
    )
    from backend.persistence.planner_runs import update_status as _update_planner_run_status

    plan_steps: list[PlanStep] = state.get("plan") or []
    index = state.get("current_step_index", 0)
    if index >= len(plan_steps):
        # Defensive: check_progress should not have routed here. Return no-op.
        return {}
    step = plan_steps[index]
    user_id = state["user_id"]
    session_id = state["session_id"]
    parent_user_message_id = state["user_message_id"]
    planner_run_id = parent_user_message_id  # PHASE-07.15: run_id == user_message_id

    # Codex #4 + Bug 1: thread the real user_email, granted_scopes, and
    # conversation_history through to the sub-turn. Without these the
    # downstream calendar/Gmail agent loses authenticated-user identity,
    # scope checks, and transcript context — multi-turn references like
    # "email him" (after the user picked "Vaibhav Tripathi" in the prior
    # turn) silently lose the antecedent.
    sub_prompt = step.sub_prompt
    clarification_block = _format_clarification_answers(state)
    if clarification_block:
        sub_prompt = (
            f"{sub_prompt}\n\n"
            "Use these user clarification answers. Do not ask for them again:\n"
            f"{clarification_block}"
        )

    turn_result = _run_existing_turn_path(
        user_id=user_id,
        user_email=state.get("user_email", ""),
        granted_scopes=list(state.get("granted_scopes") or []),
        user_message=sub_prompt,
        conversation_history=list(state.get("conversation_history") or []),
        parent_user_message_id=parent_user_message_id,
    )

    if turn_result.pending_confirmation is not None:
        pending = turn_result.pending_confirmation
        argv = list(pending.get("argv") or [])
        preview = dict(pending.get("preview") or {})
        risk_class = str(pending.get("risk_class") or "mutation")
        nonce = compute_confirmation_nonce(
            planner_run_id=planner_run_id,
            step_id=step.step_id,
            preview=preview,
        )
        thread_id = f"{session_id}:{parent_user_message_id}"
        confirmation = get_or_create_confirmation_for_planner_step(
            nonce=nonce,
            planner_run_id=planner_run_id,
            thread_id=thread_id,
            step_id=step.step_id,
            chat_session_id=session_id,
            user_id=user_id,
            argv=argv,
            preview=preview,
            risk_class=risk_class,
            created_from_node="execute_step",
        )
        try:
            _update_planner_run_status(
                run_id=planner_run_id,
                next_status="interrupted_confirm",
                pending_kind="confirm",
                pending_confirmation_id=confirmation["id"],
            )
        except (ValueError, LookupError, RuntimeError):
            # Status transition may already have happened on replay; ignore.
            pass
        # interrupt() pauses the graph and saves state. On resume, the
        # API confirmation endpoint passes the ExecutionResult payload
        # via Command(resume=...); execution_result here holds that dict.
        execution_result = interrupt({
            "kind": "confirmation_request",
            "confirmation_id": confirmation["id"],
            "preview": preview,
            "argv": argv,
            "risk_class": risk_class,
            "step_id": step.step_id,
        })

        # Phase 7 M4.2: build the step result from the actual executed
        # argv + execution payload. Synthesize will reason from this —
        # NOT from the originally-planned argv. Edited confirmations
        # change executed_argv; the planner must reflect what actually
        # happened, not what was originally planned (PHASE-07.19).
        decision = "approved"
        executed_argv = list(argv)
        execution_payload: dict = {}
        if isinstance(execution_result, dict):
            decision = str(execution_result.get("decision") or "approved")
            executed_argv = (
                list(execution_result["executed_argv"])
                if execution_result.get("executed_argv") is not None
                else list(execution_result.get("original_argv") or argv)
            )
            execution_payload = dict(execution_result.get("execution") or {})

        if decision == "denied":
            final_text = f"User denied: {step.description}"
            tool_summary = [f"denied:{step.step_id}"]
        else:
            result_summary = execution_payload.get("result_summary") or {}
            tool_call_id = execution_payload.get("tool_call_id") or ""
            final_text = (
                f"Executed {step.description}. "
                f"Result: {str(result_summary)[:300]}"
                if result_summary
                else f"Executed {step.description}."
            )
            tool_summary = [f"executed:{' '.join(executed_argv[:3])}"]
            if tool_call_id:
                tool_summary.append(f"tool_call_id:{tool_call_id}")
        step_result = StepResult(
            step_id=step.step_id,
            final_text=final_text,
            tool_calls_summary=tool_summary,
            pending_confirmation_id=confirmation["id"],
        )
        return {
            "step_results": [*(state.get("step_results") or []), step_result],
            "current_step_index": index + 1,
        }

    # R4 / PR-2 #16: propagate validated structured blocks from the
    # sub-turn's TurnResult.metadata onto this StepResult so synthesize
    # (PR-2 #17) can splice them by code without re-paraphrasing.
    sub_turn_metadata = turn_result.metadata or {}
    sub_turn_blocks = sub_turn_metadata.get("structured_blocks") or []
    step_result = StepResult(
        step_id=step.step_id,
        final_text=turn_result.assistant_content,
        tool_calls_summary=[c.tool for c in turn_result.tool_calls],
        structured_blocks=list(sub_turn_blocks) if isinstance(sub_turn_blocks, list) else [],
        tool_calls=list(turn_result.tool_calls),
    )
    return {
        "step_results": [*(state.get("step_results") or []), step_result],
        "current_step_index": index + 1,
    }


def check_progress(state: PlannerState) -> dict[str, Any]:
    """Decide next action: continue, replan, or synthesize.

    Phase 7 M3.4. Uses structured output for the routing decision. If
    we've already hit MAX_PLANNER_STEPS, force synthesize regardless.
    """
    plan_steps: list[PlanStep] = state.get("plan") or []
    index = state.get("current_step_index", 0)
    step_results: list[StepResult] = state.get("step_results") or []

    # Hard caps: prevent infinite re-plan loops or runaway step counts.
    # len(step_results) is the TOTAL executed-step count for the turn —
    # unlike current_step_index it survives replans (plan resets the index
    # for its new step list; results are append-only).
    if len(step_results) >= MAX_PLANNER_STEPS or index >= MAX_PLANNER_STEPS:
        return {"_progress_decision": "synthesize", "_progress_reason": "max steps reached"}
    # Trivial case: no more steps in the plan → synthesize.
    if index >= len(plan_steps):
        return {"_progress_decision": "synthesize", "_progress_reason": "all plan steps complete"}

    provider = _get_planner_provider()
    if provider is None:
        # Safe default: continue executing what's planned.
        return {"_progress_decision": "continue", "_progress_reason": "no provider; default continue"}

    prompt = state.get("prompt", "")
    steps_summary = "\n".join(
        f"- [{i}/{len(plan_steps)}] {step.step_id}: {step.description}"
        for i, step in enumerate(plan_steps, start=1)
    )
    results_summary = "\n".join(
        f"- {sr.step_id}: {_progress_result_excerpt(sr.final_text)}"
        for sr in step_results
    ) or "(none yet)"
    history_excerpt = _format_history_excerpt(state.get("conversation_history") or [])
    history_block = (
        f"RECENT CONVERSATION (look for prior assistant questions the user "
        f"already answered):\n{history_excerpt}\n\n" if history_excerpt else ""
    )
    clarification_block = _format_clarification_answers(state)
    clarification_text = (
        "USER CLARIFICATION ANSWERS ALREADY PROVIDED "
        "(do not ask these again):\n"
        f"{clarification_block}\n\n"
        if clarification_block else ""
    )
    user_text = (
        f"{history_block}"
        f"CURRENT USER PROMPT:\n{prompt}\n\n"
        f"{clarification_text}"
        f"PLAN:\n{steps_summary}\n\n"
        f"RESULTS SO FAR ({len(step_results)}/{len(plan_steps)} steps done):\n{results_summary}\n\n"
        "Decide next action."
    )
    contents = [types.Content(role="user", parts=[types.Part(text=user_text)])]
    decision: ProgressDecisionOutput = provider.generate_structured(  # type: ignore[assignment]
        schema=ProgressDecisionOutput,
        system_instruction=PROGRESS_SYSTEM_PROMPT,
        contents=contents,
    )
    update: dict[str, Any] = {
        "_progress_decision": decision.next_action,
        "_progress_reason": decision.reason,
    }
    if decision.next_action == "replan":
        scratchpad = dict(state.get("scratchpad") or {})
        replans_used = int(scratchpad.get("replan_count") or 0)
        if replans_used >= MAX_REPLANS:
            update["_progress_decision"] = "synthesize"
            update["_progress_reason"] = (
                f"replan budget exhausted ({replans_used}); synthesizing partial results"
            )
        else:
            scratchpad["replan_count"] = replans_used + 1
            update["scratchpad"] = scratchpad
    # When the LLM picks needs_clarification, splice the candidate options
    # into a fresh Ambiguity that the clarify node will surface as a typed
    # single_choice card (instead of asking the user the question in prose
    # via synthesize). PHASE-07 Fix B: addresses user report that
    # "which Vaibhav?" rendered as free-text instead of MCQ.
    if decision.next_action == "needs_clarification":
        recovered_options = _recover_contact_options_from_step_results(step_results)
        clarification_options = (
            recovered_options
            if recovered_options
            else _merge_progress_options(list(decision.clarification_options or []), [])
        )
        selected_ids = _selected_clarification_ids(state)
        option_ids = {str(opt.id) for opt in clarification_options}
        if selected_ids and option_ids and selected_ids.intersection(option_ids):
            update["_progress_decision"] = "continue"
            update["_progress_reason"] = (
                "clarification already answered with one of the proposed option ids"
            )
            return update
        if not decision.clarification_question or not clarification_options:
            # Provider returned an incomplete needs_clarification payload;
            # downgrade to synthesize so we don't end up in a clarify with
            # nothing to ask.
            logger.warning(
                "check_progress returned needs_clarification without "
                "question/options; downgrading to synthesize"
            )
            update["_progress_decision"] = "synthesize"
            update["_progress_reason"] = (
                "downgraded: needs_clarification missing required fields"
            )
        else:
            existing = list(state.get("ambiguities") or [])
            new_ambiguity = Ambiguity(
                ambiguity_id=f"a_progress_{len(existing) + 1}",
                summary=decision.clarification_question,
                options=[
                    AmbiguityOption(id=opt.id, label=opt.label, secondary=opt.secondary)
                    for opt in clarification_options
                ],
                allow_free_text=True,
            )
            update["ambiguities"] = existing + [new_ambiguity]
    return update


_PLACEHOLDER_RE = re.compile(r"\{\{block_([A-Za-z0-9_-]+)_(\d+)\}\}")


def _index_blocks_by_step(step_results: list[StepResult]) -> dict[str, list[dict[str, Any]]]:
    """Return {step_id: [structured_block, ...]} keyed for placeholder lookup."""
    out: dict[str, list[dict[str, Any]]] = {}
    for sr in step_results:
        if sr.structured_blocks:
            out[sr.step_id] = list(sr.structured_blocks)
    return out


def assemble_synthesized_response(
    response_prose: str,
    structured_block_order: list[StructuredBlockRef],
    blocks_by_step: dict[str, list[dict[str, Any]]],
) -> tuple[str, list[dict[str, Any]]]:
    """Splice validated structured blocks into the final response by code.

    HALLUCINATION_MITIGATION_PLAN.md §5 R4 + §14 PR-2 #17. The synthesize
    LLM proposes prose and a placement order; this function — pure Python —
    does the splice. Synthesize never sees cell values, so it cannot drift
    numbers; we assemble the final response deterministically.

    Strategy:
    - Walk through `structured_block_order` first, dropping duplicates
      and unknown references. Build an ordered list of (step_id, index,
      block) triples.
    - For any block in blocks_by_step that is NOT in the ordered list,
      append at the end in produced-order. Codex amendment: "if a
      structured block is in structured_block_order but not referenced
      in prose, append at the end in order; if a placeholder references
      a non-existent block, drop the placeholder."
    - Substitute every `{{block_<step>_<index>}}` placeholder in prose
      with the block's title in italics. Placeholders pointing at
      unknown blocks are dropped (replaced with empty string).
    - Return (assembled_prose, ordered_blocks).
    """
    # 1. Build the ordered block list (deduped by (step_id, index)).
    seen: set[tuple[str, int]] = set()
    ordered_blocks: list[dict[str, Any]] = []
    for ref in structured_block_order:
        key = (ref.step_id, ref.index)
        if key in seen:
            continue
        blocks_for_step = blocks_by_step.get(ref.step_id) or []
        if 0 <= ref.index < len(blocks_for_step):
            ordered_blocks.append(blocks_for_step[ref.index])
            seen.add(key)
        # Unknown references silently dropped — Codex's "do not crash on
        # malformed placeholder" contract.

    # 2. Append any unreferenced blocks at the end in produced order.
    for step_id, blocks in blocks_by_step.items():
        for index, block in enumerate(blocks):
            if (step_id, index) not in seen:
                ordered_blocks.append(block)
                seen.add((step_id, index))

    # 3. Substitute placeholders in prose.
    def _substitute(match: re.Match[str]) -> str:
        step_id = match.group(1)
        try:
            index = int(match.group(2))
        except ValueError:
            return ""
        blocks_for_step = blocks_by_step.get(step_id) or []
        if 0 <= index < len(blocks_for_step):
            title = str(blocks_for_step[index].get("title") or "table").strip()
            return f"*{title}*" if title else ""
        return ""

    assembled = _PLACEHOLDER_RE.sub(_substitute, response_prose)
    return assembled, ordered_blocks


_SYNTHESIZE_TABLE_FALLBACK_PROSE = (
    "Here are the results — see the structured tables below for the "
    "validated values."
)


_SYNTHESIZE_UNGROUNDED_NUMBER_RETRY_INSTRUCTION = (
    "Your previous response_prose contained a numeric token that is NOT "
    "present in any of the validated structured blocks. Do not invent or "
    "guess numbers. The blocks below carry the only numeric values you "
    "may reference; everything else must be qualitative prose or the "
    "block placeholder. Re-issue the response with no ungrounded numbers."
)


_SYNTHESIZE_RETRY_INSTRUCTION = (
    "Your previous response_prose contained a Markdown table. For ANY "
    "tool-grounded tabular data you MUST reference the structured blocks "
    "by their `{{block_<step_id>_<index>}}` placeholder; the backend "
    "renders them deterministically below the prose. Re-issue the "
    "response without any Markdown tables in response_prose."
)


def _flatten_blocks(blocks_by_step: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Flatten blocks_by_step preserving produced order."""
    out: list[dict[str, Any]] = []
    for blocks in blocks_by_step.values():
        out.extend(blocks)
    return out


def _synthesize_fallback(step_results: list["StepResult"]) -> dict[str, Any]:
    """Deterministic last-resort response — used when no LLM provider is
    available and when the synthesize call raises.

    Review fix round 5 (Copilot Low #3): only concatenate prose from steps
    that produced NO structured blocks. A step WITH blocks contributes the
    blocks alone; its `final_text` is redacted exactly as in the normal
    synthesize input (see the results_summary build). Otherwise the
    fallback would re-expose sub-turn prose numbers that the main path
    deliberately keeps out of the model's hands — an inconsistency the
    reviewer flagged.
    """
    fragments = [
        sr.final_text.strip()
        for sr in step_results
        if sr.final_text and not sr.structured_blocks
    ]
    all_blocks: list[dict[str, Any]] = []
    for sr in step_results:
        all_blocks.extend(sr.structured_blocks)

    if fragments:
        final = "\n\n".join(fragments)
    elif all_blocks:
        # No non-block prose, but we have validated tables to show.
        final = _SYNTHESIZE_TABLE_FALLBACK_PROSE
    else:
        final = "Plan completed without textual output."
    return {"final_response": final, "final_structured_blocks": all_blocks}


def _extract_block_numeric_tokens(blocks_by_step: dict[str, list[dict[str, Any]]]) -> set[str]:
    """Union of numeric tokens drawn from validated structured-block CELL
    VALUES only — `rows[*].cells[*].value`.

    Reuses the R6 telemetry extractor so the "grounded number" set is
    defined in one place. Per the Round 4 fix, ONLY cell values count:
    titles, notes, column keys, and provenance metadata (json_path
    indices like `[0]`, tool_call_id digits) are deliberately excluded,
    because a fabricated prose number must not be whitelisted just
    because it collides with metadata. See
    backend.observability.grounding.extract_structured_block_numbers.
    """
    from backend.observability.grounding import extract_structured_block_numbers
    return extract_structured_block_numbers(_flatten_blocks(blocks_by_step))


def _ungrounded_prose_numbers(
    response_prose: str,
    blocks_by_step: dict[str, list[dict[str, Any]]],
) -> set[str]:
    """Return the set of numeric tokens that appear in `response_prose`
    but are NOT present in any structured block from this turn.

    Review fix Round 3 Blocker B: synthesize's prior gate only checked
    `contains_markdown_table`. A response like
    "Your grade appears to be 999 in {{block_s1_0}}." passes the
    markdown check yet contains a fabricated number (the block says
    30). This helper catches that: prose 999 not in block tokens →
    fabricated.

    Placeholders are stripped before the numeric scan so the digits in
    `{{block_s1_0}}` (the `1` and `0`) don't count as prose numbers.
    """
    from backend.observability.grounding import extract_numeric_tokens
    stripped = _PLACEHOLDER_RE.sub("", response_prose)
    prose_numbers = extract_numeric_tokens(stripped)
    if not prose_numbers:
        return set()
    block_numbers = _extract_block_numeric_tokens(blocks_by_step)
    return prose_numbers - block_numbers


def _synthesize_with_markdown_gate(
    *,
    provider: LLMProvider,
    contents: list[types.Content],
    sampling: SamplingParams | None,
    blocks_by_step: dict[str, list[dict[str, Any]]],
) -> "SynthesizeOutput":
    """Call synthesize; if response_prose violates EITHER the
    no-Markdown-tables rule OR the numbers-must-be-grounded rule,
    retry ONCE with an explicit override. Caller still verifies the
    final output and falls back if the retry also fails.

    Review fix Round 3 Blocker B: extends Block #2's markdown-table
    gate with a numeric-grounding check. Without this a synthesize
    response like "Your grade appears to be 999 in {{block_s1_0}}."
    slips through — the markdown detector ignores prose digits, and
    the assembled output displays "999" while the validated block
    still says 30. The fix scans response_prose for numeric tokens
    not present in any structured-block cell and refuses such prose.
    """
    structured: SynthesizeOutput = provider.generate_structured(  # type: ignore[assignment]
        schema=SynthesizeOutput,
        system_instruction=SYNTHESIZE_SYSTEM_PROMPT,
        contents=contents,
        sampling=sampling,
    )
    if not blocks_by_step:
        return structured

    has_table = contains_markdown_table(structured.response_prose)
    ungrounded = _ungrounded_prose_numbers(structured.response_prose, blocks_by_step)
    if not has_table and not ungrounded:
        return structured

    # Build a retry instruction naming whichever rule(s) was violated.
    retry_pieces: list[str] = []
    if has_table:
        retry_pieces.append(_SYNTHESIZE_RETRY_INSTRUCTION)
    if ungrounded:
        retry_pieces.append(
            _SYNTHESIZE_UNGROUNDED_NUMBER_RETRY_INSTRUCTION
            + " Specifically, these numeric tokens do not appear in any "
            + "structured block: " + ", ".join(sorted(ungrounded)) + "."
        )
    retry_instruction = SYNTHESIZE_SYSTEM_PROMPT + "\n\n" + "\n\n".join(retry_pieces)
    structured = provider.generate_structured(  # type: ignore[assignment]
        schema=SynthesizeOutput,
        system_instruction=retry_instruction,
        contents=contents,
        sampling=sampling,
    )
    return structured


def synthesize(state: PlannerState) -> dict[str, Any]:
    """Generate the final natural-language response and assemble the
    structured blocks BY CODE.

    HALLUCINATION_MITIGATION_PLAN.md §5 R4 + §14 PR-2 #17. The synthesize
    LLM only writes prose and proposes block placement order — code
    splices the blocks. Cells are never paraphrased.
    """
    step_results: list[StepResult] = state.get("step_results") or []
    if not step_results:
        return {"final_response": "I wasn't able to complete any planning steps.", "final_structured_blocks": []}

    blocks_by_step = _index_blocks_by_step(step_results)

    provider = _get_planner_provider()
    if provider is None:
        # No LLM to propose ordering → deterministic fallback.
        return _synthesize_fallback(step_results)

    prompt = state.get("prompt", "")
    plan_steps: list[PlanStep] = state.get("plan") or []
    intent_inventory: list[IntentItem] = state.get("intent_inventory") or []

    intents_summary = "\n".join(
        f"- {item.intent_type}: {item.description}"
        for item in intent_inventory
    ) or "(none inferred)"
    plan_summary = "\n".join(
        f"- [{step.step_id}] {step.description}"
        for step in plan_steps
    ) or "(no plan)"
    # Review fix Block #2: when a step produced structured_blocks, redact
    # its final_text from the synthesis input. The sub-turn's prose can
    # contain the same numeric cell values that the blocks already carry,
    # and synthesize would otherwise be able to copy those numbers into
    # response_prose. The placeholders + block-titles summary below give
    # synthesize everything it needs to reference the block without seeing
    # editable numeric content.
    results_fragments: list[str] = []
    for sr in step_results:
        if not sr.final_text and not sr.structured_blocks:
            continue
        if sr.structured_blocks:
            block_refs = ", ".join(
                f"{{{{block_{sr.step_id}_{idx}}}}}"
                for idx in range(len(sr.structured_blocks))
            )
            results_fragments.append(
                f"### Step {sr.step_id}\n"
                f"[Step output is rendered via structured blocks: {block_refs}. "
                f"Reference the blocks; do not transcribe cell values.]"
            )
        elif sr.final_text:
            results_fragments.append(f"### Step {sr.step_id}\n{sr.final_text}")
    results_summary = "\n\n".join(results_fragments) or "(no step output)"

    # R4 / PR-2 #17: list the available structured blocks by (step_id, index,
    # title) WITHOUT showing their cell values. The LLM uses these to write
    # placeholder references; code splices the real blocks.
    if blocks_by_step:
        block_lines: list[str] = []
        for step_id, blocks in blocks_by_step.items():
            for index, block in enumerate(blocks):
                title = str(block.get("title") or "untitled").strip() or "untitled"
                block_lines.append(
                    f"- step_id={step_id}, index={index}, title={title!r} "
                    f"→ placeholder `{{{{block_{step_id}_{index}}}}}`"
                )
        blocks_summary = "\n".join(block_lines)
    else:
        blocks_summary = "(none — no validated structured blocks from any step)"

    synthesis_input = (
        f"USER PROMPT:\n{prompt}\n\n"
        f"INFERRED INTENTS:\n{intents_summary}\n\n"
        f"EXECUTED PLAN:\n{plan_summary}\n\n"
        f"STEP RESULTS:\n{results_summary}\n\n"
        f"STRUCTURED BLOCKS available to reference (do NOT transcribe cells):\n"
        f"{blocks_summary}\n\n"
        "Write your response_prose and declare placement in structured_block_order."
    )
    contents = [types.Content(role="user", parts=[types.Part(text=synthesis_input)])]

    # R7 / PR-3 #22: when this synthesize call has structured blocks to
    # splice, pin temperature=0 so the placement-order proposal and prose
    # phrasing are as deterministic as possible. AC6 expects byte-stable
    # numeric cells across reruns — code already guarantees the cells, this
    # makes the prose around them stable too.
    sampling: SamplingParams | None = None
    if blocks_by_step:
        sampling = SamplingParams(temperature=0.0)

    # Review fix Block #2: markdown-table detector + one retry. The
    # synthesize LLM may emit a Markdown table in response_prose despite
    # the system prompt forbidding it. The detector catches it; we
    # re-prompt with an explicit "no tables" override; on second
    # offense, fall back to structured-blocks-only with safe prose.
    try:
        structured = _synthesize_with_markdown_gate(
            provider=provider,
            contents=contents,
            sampling=sampling,
            blocks_by_step=blocks_by_step,
        )
        assembled, ordered_blocks = assemble_synthesized_response(
            response_prose=structured.response_prose,
            structured_block_order=structured.structured_block_order,
            blocks_by_step=blocks_by_step,
        )
        # Belt-and-suspenders: even after the gate, verify the ASSEMBLED
        # prose against BOTH rules. Placeholder substitution can't
        # introduce a Markdown table, but the LLM could still slip
        # fabricated numbers past the retry — fall back to safe prose +
        # blocks-only when that happens.
        if blocks_by_step and (
            contains_markdown_table(assembled)
            or _ungrounded_prose_numbers(assembled, blocks_by_step)
        ):
            logger.warning(
                "synthesize emitted forbidden content after gate "
                "(markdown table or ungrounded numbers); "
                "falling back to structured-blocks-only response"
            )
            return {
                "final_response": _SYNTHESIZE_TABLE_FALLBACK_PROSE,
                "final_structured_blocks": list(_flatten_blocks(blocks_by_step)),
            }
        return {"final_response": assembled, "final_structured_blocks": ordered_blocks}
    except Exception:
        # Final-stage failure: surface what was gathered as a last resort.
        logger.warning("synthesize provider call failed; falling back to concatenation", exc_info=True)
        return _synthesize_fallback(step_results)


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


def _progress_route(
    state: PlannerState,
) -> Literal["execute_step", "plan", "synthesize", "clarify"]:
    """Phase 7 M3.4 + Fix B: route to the next node based on check_progress's
    decision. needs_clarification goes to clarify (the typed card surfaces
    options the user can pick from); the helper already appended a new
    Ambiguity with those options to state.ambiguities."""
    decision = state.get("_progress_decision")
    if decision == "continue":
        return "execute_step"
    if decision == "replan":
        return "plan"
    if decision == "needs_clarification":
        return "clarify"
    return "synthesize"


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

    # M4.1: clarify loops back to the clarification branch so a chain of
    # ambiguities can be resolved in sequence. Each clarify pops one
    # ambiguity (in the node body); the branch re-checks the list and
    # routes to plan when the list is empty.
    builder.add_edge("clarify", "_clarification_branch")
    builder.add_edge("plan", "execute_step")

    # M3.4: execute_step → check_progress, then conditional on the decision.
    # Phase 7 Fix B: clarify is now a valid target from check_progress so
    # mid-plan candidate discoveries surface as typed clarification cards.
    builder.add_node("check_progress", check_progress)
    builder.add_edge("execute_step", "check_progress")
    builder.add_conditional_edges(
        "check_progress",
        _progress_route,
        {
            "execute_step": "execute_step",
            "plan": "plan",
            "synthesize": "synthesize",
            "clarify": "clarify",
        },
    )
    builder.add_edge("synthesize", END)

    return builder.compile(checkpointer=checkpointer)
