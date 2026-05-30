"""Problem-1 fix: MCQ rendering for clarifications discovered mid-plan.

User report: when the planner ran a contact-search and found multiple
"Vaibhav" matches, the question was rendered as free-text (the
synthesize node wrote the question in prose) instead of a typed
single_choice card. The fix lets check_progress emit a
'needs_clarification' decision with structured options; the planner
graph routes that to clarify with kind='single_choice'.
"""

from __future__ import annotations

import pytest

import backend.agents.planner_graph as planner_graph_module
from backend.agents.planner_graph import (
    Ambiguity,
    AmbiguityOption,
    PlanOutput,
    PlanStep,
    PlanStepOutput,
    ProgressClarificationOption,
    ProgressDecisionOutput,
    StepResult,
    _format_clarification_answers,
    _progress_route,
    check_progress,
    clarify,
    execute_step,
    plan,
)


class _InterruptSentinel(Exception):
    def __init__(self, payload: dict) -> None:
        self.payload = payload


@pytest.fixture
def fake_interrupt(monkeypatch: pytest.MonkeyPatch):
    import langgraph.types
    def _interrupt(payload):
        raise _InterruptSentinel(payload)
    monkeypatch.setattr(langgraph.types, "interrupt", _interrupt)
    return _interrupt


def _run_clarify(state):
    try:
        return clarify(state)  # type: ignore[arg-type]
    except _InterruptSentinel as exc:
        return exc.payload


# ---------------------------------------------------------------------------
# clarify node renders single_choice when options are present
# ---------------------------------------------------------------------------


def test_clarify_uses_single_choice_when_options_present(fake_interrupt) -> None:
    state = {
        "user_message_id": "msg_v",
        "ambiguities": [Ambiguity(
            ambiguity_id="a_progress_1",
            summary="Which Vaibhav do you mean?",
            options=[
                AmbiguityOption(
                    id="vaibhav25006@iiitd.ac.in",
                    label="Vaibhav Tripathi",
                    secondary="vaibhav25006@iiitd.ac.in",
                ),
                AmbiguityOption(
                    id="vaibhav23572@iiitd.ac.in",
                    label="Vaibhav Kumar",
                    secondary="vaibhav23572@iiitd.ac.in",
                ),
            ],
        )],
    }
    payload = _run_clarify(state)
    assert payload["kind"] == "single_choice"
    assert payload["free_text_allowed"] is True  # default for option-bearing
    assert len(payload["options"]) == 2
    assert payload["options"][0]["id"] == "vaibhav25006@iiitd.ac.in"
    assert payload["options"][0]["label"] == "Vaibhav Tripathi"
    assert payload["options"][1]["secondary"] == "vaibhav23572@iiitd.ac.in"


def test_clarify_falls_back_to_free_text_without_options(fake_interrupt) -> None:
    """Regression guard: ambiguities without options keep the free_text
    fallback (decompose's default behavior before this fix)."""
    state = {
        "user_message_id": "msg_v",
        "ambiguities": [Ambiguity(
            ambiguity_id="a1",
            summary="Tell me more about what you mean.",
        )],
    }
    payload = _run_clarify(state)
    assert payload["kind"] == "free_text"
    assert payload["options"] == []
    assert payload["free_text_allowed"] is True


def test_clarify_uses_confirm_danger_for_dangerous_ambiguity(fake_interrupt) -> None:
    """Destructive under-specified prompts must not degrade to free-text
    clarification. They need an explicit danger acknowledgement."""
    state = {
        "user_message_id": "msg_danger",
        "ambiguities": [Ambiguity(
            ambiguity_id="a1",
            summary="Confirm whether to delete all email.",
            danger=True,
        )],
    }
    payload = _run_clarify(state)
    assert payload["kind"] == "confirm_danger"
    assert payload["free_text_allowed"] is False
    assert payload["options"] == [
        {
            "id": "confirm",
            "label": "Yes, continue with this broad action",
            "secondary": "No Workspace change will run until the normal mutation confirmation step.",
        }
    ]


# ---------------------------------------------------------------------------
# check_progress routes to clarify on needs_clarification
# ---------------------------------------------------------------------------


class _ScriptedProvider:
    def __init__(self, item) -> None:
        self.item = item
        self.calls = 0
    def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
        self.calls += 1
        assert isinstance(self.item, schema)
        return self.item
    def generate_content(self, **kwargs):
        raise NotImplementedError


def test_check_progress_with_needs_clarification_populates_ambiguities(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When check_progress decides needs_clarification with options, it
    appends a fresh Ambiguity to state.ambiguities so the clarify node
    has something to render."""
    provider = _ScriptedProvider(ProgressDecisionOutput(
        next_action="needs_clarification",
        reason="found 3 contacts named Vaibhav",
        clarification_question="Which Vaibhav do you mean?",
        clarification_options=[
            ProgressClarificationOption(
                id="vaibhav25006@iiitd.ac.in",
                label="Vaibhav Tripathi",
                secondary="vaibhav25006@iiitd.ac.in",
            ),
            ProgressClarificationOption(
                id="vaibhav23572@iiitd.ac.in",
                label="Vaibhav Kumar",
            ),
        ],
    ))
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    state = {
        "prompt": "email vaibhav about the demo",
        "plan": [
            PlanStep(step_id="s1", description="find vaibhav", sub_prompt=""),
            PlanStep(step_id="s2", description="send email", sub_prompt=""),
        ],
        "current_step_index": 1,
        "step_results": [],
        "ambiguities": [],
    }
    update = check_progress(state)  # type: ignore[arg-type]
    assert update["_progress_decision"] == "needs_clarification"
    assert "ambiguities" in update
    assert len(update["ambiguities"]) == 1
    new_ambig = update["ambiguities"][0]
    assert new_ambig.summary == "Which Vaibhav do you mean?"
    assert len(new_ambig.options) == 2
    assert new_ambig.options[0].id == "vaibhav25006@iiitd.ac.in"


def test_check_progress_recovers_contact_options_missing_from_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: the progress prompt used to truncate the contact list, so
    the LLM returned only the first two Vaibhav options even though the
    resolver found Tripathi and others. The planner should recover all
    resolve_attendee candidates from the step result before rendering a card.
    """
    provider = _ScriptedProvider(ProgressDecisionOutput(
        next_action="needs_clarification",
        reason="multiple contacts named Vaibhav",
        clarification_question="Which Vaibhav would you like to email?",
        clarification_options=[
            ProgressClarificationOption(
                id="vaibhav23572@iiitd.ac.in",
                label="Vaibhav Kumar - vaibhav23572@iiitd.ac.in",
            ),
            ProgressClarificationOption(
                id="vaibhav23573@iiitd.ac.in",
                label="Vaibhav Sorot - vaibhav23573@iiitd.ac.in",
            ),
        ],
    ))
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    state = {
        "prompt": "email vaibhav about langgraph",
        "plan": [
            PlanStep(step_id="s1", description="find Vaibhav", sub_prompt=""),
            PlanStep(step_id="s2", description="send email", sub_prompt=""),
        ],
        "current_step_index": 1,
        "step_results": [StepResult(
            step_id="s1",
            final_text=(
                'I found several contacts for "Vaibhav." Please specify which one '
                "you'd like to email: "
                "1. Vaibhav Kumar - vaibhav23572@iiitd.ac.in "
                "2. Vaibhav Sorot - vaibhav23573@iiitd.ac.in "
                "3. Vaibhav Tripathi - vaibhav25006@iiitd.ac.in "
                "4. Vaibhav Lakhera - vaibhav25049@iiitd.ac.in "
                "5. Vaibhavi Bali - vaibhavi25188@iiitd.ac.in"
            ),
            tool_calls_summary=["resolve_attendee"],
        )],
        "ambiguities": [],
    }
    update = check_progress(state)  # type: ignore[arg-type]

    options = update["ambiguities"][0].options
    assert [option.id for option in options] == [
        "vaibhav23572@iiitd.ac.in",
        "vaibhav23573@iiitd.ac.in",
        "vaibhav25006@iiitd.ac.in",
        "vaibhav25049@iiitd.ac.in",
        "vaibhavi25188@iiitd.ac.in",
    ]
    assert options[2].label == "Vaibhav Tripathi"


def test_check_progress_replaces_partial_llm_contact_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for a live checkpoint where the model copied
    ``vaibhav25006@iiit`` into the card even though resolve_attendee returned
    the complete address and one more Vaibhav candidate.
    """
    provider = _ScriptedProvider(ProgressDecisionOutput(
        next_action="needs_clarification",
        reason="multiple contacts named Vaibhav",
        clarification_question="Which Vaibhav should I email?",
        clarification_options=[
            ProgressClarificationOption(
                id="vaibhav23572@iiitd.ac.in",
                label="Vaibhav Kumar - vaibhav23572@iiitd.ac.in",
            ),
            ProgressClarificationOption(
                id="vaibhav23573@iiitd.ac.in",
                label="Vaibhav Sorot - vaibhav23573@iiitd.ac.in",
            ),
            ProgressClarificationOption(
                id="vaibhav25006@iiit",
                label="Vaibhav Tripathi - vaibhav25006@iiit",
            ),
        ],
    ))
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    update = check_progress({  # type: ignore[arg-type]
        "prompt": "email vaibhav",
        "plan": [
            PlanStep(step_id="s1", description="find Vaibhav", sub_prompt=""),
            PlanStep(step_id="s2", description="send email", sub_prompt=""),
        ],
        "current_step_index": 1,
        "step_results": [StepResult(
            step_id="s1",
            final_text=(
                'I found multiple contacts for "Vaibhav." Here are the available choices: '
                "1. Vaibhav Kumar - vaibhav23572@iiitd.ac.in "
                "2. Vaibhav Sorot - vaibhav23573@iiitd.ac.in "
                "3. Vaibhav Tripathi - vaibhav25006@iiitd.ac.in "
                "4. Vaibhav Lakhera - vaibhav25049@iiitd.ac.in "
                "Please let me know which one you'd like to email."
            ),
            tool_calls_summary=["resolve_attendee"],
        )],
        "ambiguities": [],
    })

    options = update["ambiguities"][0].options
    assert [option.id for option in options] == [
        "vaibhav23572@iiitd.ac.in",
        "vaibhav23573@iiitd.ac.in",
        "vaibhav25006@iiitd.ac.in",
        "vaibhav25049@iiitd.ac.in",
    ]
    assert all(option.id != "vaibhav25006@iiit" for option in options)


def test_check_progress_prompt_keeps_full_contact_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class _CapturingProvider:
        def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
            captured["text"] = contents[0].parts[0].text
            return ProgressDecisionOutput(
                next_action="continue",
                reason="keep going",
            )

        def generate_content(self, **kwargs):
            raise NotImplementedError

    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: _CapturingProvider())

    prefix = "x" * 250
    state = {
        "prompt": "email vaibhav",
        "plan": [
            PlanStep(step_id="s1", description="find Vaibhav", sub_prompt=""),
            PlanStep(step_id="s2", description="send email", sub_prompt=""),
        ],
        "current_step_index": 1,
        "step_results": [StepResult(
            step_id="s1",
            final_text=(
                f"{prefix} "
                "1. Vaibhav Tripathi - vaibhav25006@iiitd.ac.in "
                "2. Vaibhav Kumar - vaibhav23572@iiitd.ac.in"
            ),
            tool_calls_summary=["resolve_attendee"],
        )],
        "ambiguities": [],
    }
    check_progress(state)  # type: ignore[arg-type]

    assert "vaibhav25006@iiitd.ac.in" in captured["text"]


def test_check_progress_downgrades_needs_clarification_without_question() -> None:
    """Defensive: if the LLM picks needs_clarification but doesn't fill
    in question/options, downgrade to synthesize so we don't end up at
    a clarify node with nothing to ask."""
    from unittest.mock import patch
    provider = _ScriptedProvider(ProgressDecisionOutput(
        next_action="needs_clarification",
        reason="trying to ask but forgot the details",
        clarification_question="",
        clarification_options=[],
    ))
    with patch.object(planner_graph_module, "_get_planner_provider", return_value=provider):
        state = {
            "prompt": "x",
            "plan": [PlanStep(step_id="s1", description="", sub_prompt="")],
            "current_step_index": 0,
            "step_results": [],
            "ambiguities": [],
        }
        update = check_progress(state)  # type: ignore[arg-type]
    assert update["_progress_decision"] == "synthesize"
    assert "downgraded" in update["_progress_reason"]


# ---------------------------------------------------------------------------
# _progress_route maps needs_clarification → clarify
# ---------------------------------------------------------------------------


def test_progress_route_needs_clarification_goes_to_clarify() -> None:
    state = {"_progress_decision": "needs_clarification"}
    assert _progress_route(state) == "clarify"  # type: ignore[arg-type]


def test_progress_route_continue_unchanged() -> None:
    """Regression guard for existing behavior."""
    assert _progress_route({"_progress_decision": "continue"}) == "execute_step"  # type: ignore[arg-type]
    assert _progress_route({"_progress_decision": "replan"}) == "plan"  # type: ignore[arg-type]
    assert _progress_route({"_progress_decision": "synthesize"}) == "synthesize"  # type: ignore[arg-type]
    assert _progress_route({}) == "synthesize"  # safe default unchanged  # type: ignore[arg-type]


def test_clarify_resume_records_selected_option_label(monkeypatch: pytest.MonkeyPatch) -> None:
    """After the user clicks an option, scratchpad should preserve both
    the id and the human label so planning/execution can use the answer
    and the transcript can show what the user selected."""
    import langgraph.types

    monkeypatch.setattr(langgraph.types, "interrupt", lambda payload: {
        "selected_option_ids": ["vaibhav25006@iiitd.ac.in"],
        "free_text": None,
    })
    result = clarify({  # type: ignore[arg-type]
        "user_message_id": "msg_v",
        "scratchpad": {},
        "ambiguities": [Ambiguity(
            ambiguity_id="a_progress_1",
            summary="Which Vaibhav do you mean?",
            options=[
                AmbiguityOption(
                    id="vaibhav25006@iiitd.ac.in",
                    label="Vaibhav Tripathi",
                    secondary="vaibhav25006@iiitd.ac.in",
                ),
                AmbiguityOption(
                    id="vaibhav23572@iiitd.ac.in",
                    label="Vaibhav Kumar",
                    secondary="vaibhav23572@iiitd.ac.in",
                ),
            ],
        )],
    })

    answers = result["scratchpad"]["clarification_answers"]
    assert answers[0]["selected_option_ids"] == ["vaibhav25006@iiitd.ac.in"]
    assert answers[0]["selected_options"] == [{
        "id": "vaibhav25006@iiitd.ac.in",
        "label": "Vaibhav Tripathi",
        "secondary": "vaibhav25006@iiitd.ac.in",
    }]
    rendered = _format_clarification_answers({"scratchpad": result["scratchpad"]})  # type: ignore[arg-type]
    assert "Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>" in rendered


def test_plan_prompt_includes_prior_clarification_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured = {}

    class _PlanProvider:
        def generate_structured(self, *, schema, system_instruction, contents, sampling=None):
            captured["contents"] = contents
            return PlanOutput(steps=[
                PlanStepOutput(
                    step_id="s1",
                    description="send email",
                    sub_prompt="email Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>",
                )
            ])

        def generate_content(self, **kwargs):
            raise NotImplementedError

    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: _PlanProvider())
    scratchpad = {
        "clarification_answers": [{
            "clarification_id": "clar_v",
            "question": "Which Vaibhav do you mean?",
            "answer": "Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>",
            "selected_option_ids": ["vaibhav25006@iiitd.ac.in"],
            "selected_options": [{
                "id": "vaibhav25006@iiitd.ac.in",
                "label": "Vaibhav Tripathi",
                "secondary": "vaibhav25006@iiitd.ac.in",
            }],
        }]
    }
    result = plan({  # type: ignore[arg-type]
        "prompt": "email vaibhav about LangGraph",
        "intent_inventory": [],
        "conversation_history": [],
        "scratchpad": scratchpad,
    })

    prompt_text = captured["contents"][0].parts[0].text
    assert "USER CLARIFICATION ANSWERS ALREADY PROVIDED" in prompt_text
    assert "Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>" in prompt_text
    assert result["scratchpad"] == scratchpad


def test_check_progress_does_not_reask_already_selected_option(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = _ScriptedProvider(ProgressDecisionOutput(
        next_action="needs_clarification",
        reason="found the same contacts again",
        clarification_question="Which Vaibhav do you mean?",
        clarification_options=[
            ProgressClarificationOption(
                id="vaibhav25006@iiitd.ac.in",
                label="Vaibhav Tripathi",
                secondary="vaibhav25006@iiitd.ac.in",
            ),
            ProgressClarificationOption(
                id="vaibhav23572@iiitd.ac.in",
                label="Vaibhav Kumar",
            ),
        ],
    ))
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    update = check_progress({  # type: ignore[arg-type]
        "prompt": "email vaibhav",
        "plan": [
            PlanStep(step_id="s1", description="resolve Vaibhav", sub_prompt="find Vaibhav"),
            PlanStep(step_id="s2", description="send email", sub_prompt="send email"),
        ],
        "current_step_index": 1,
        "step_results": [],
        "ambiguities": [],
        "scratchpad": {
            "clarification_answers": [{
                "selected_option_ids": ["vaibhav25006@iiitd.ac.in"],
                "selected_options": [{
                    "id": "vaibhav25006@iiitd.ac.in",
                    "label": "Vaibhav Tripathi",
                    "secondary": "vaibhav25006@iiitd.ac.in",
                }],
            }]
        },
    })
    assert update["_progress_decision"] == "continue"
    assert "ambiguities" not in update


def test_execute_step_passes_clarification_answer_to_subturn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import backend.chat_engine as chat_engine_module
    from backend.chat_engine import TurnResult

    captured = {}

    def fake_subturn(**kwargs):
        captured.update(kwargs)
        return TurnResult(assistant_content="ok", tool_calls=[])

    monkeypatch.setattr(chat_engine_module, "_run_existing_turn_path", fake_subturn)
    execute_step({  # type: ignore[arg-type]
        "user_id": "u",
        "user_email": "u@example.com",
        "granted_scopes": [],
        "session_id": "s",
        "user_message_id": "m",
        "plan": [PlanStep(
            step_id="s1",
            description="send email",
            sub_prompt="email Vaibhav about LangGraph",
        )],
        "current_step_index": 0,
        "conversation_history": [],
        "scratchpad": {
            "clarification_answers": [{
                "question": "Which Vaibhav do you mean?",
                "selected_option_ids": ["vaibhav25006@iiitd.ac.in"],
                "selected_options": [{
                    "id": "vaibhav25006@iiitd.ac.in",
                    "label": "Vaibhav Tripathi",
                    "secondary": "vaibhav25006@iiitd.ac.in",
                }],
            }]
        },
    })
    assert "Vaibhav Tripathi <vaibhav25006@iiitd.ac.in>" in captured["user_message"]


# ---------------------------------------------------------------------------
# Decompose-side options pre-enumeration
# ---------------------------------------------------------------------------


def test_decompose_options_flow_through_to_ambiguity(monkeypatch: pytest.MonkeyPatch) -> None:
    """When decompose's LLM CAN pre-enumerate options (e.g. user prompt
    mentions both addresses explicitly), those should reach clarify."""
    from backend.agents.planner_graph import (
        DecomposeAmbiguity,
        DecomposeAmbiguityOption,
        DecomposeIntent,
        DecomposeOutput,
        decompose_classify,
    )

    provider = _ScriptedProvider(DecomposeOutput(
        bypass=False, confidence=0.9, reason="explicit pair in prompt",
        intent_inventory=[DecomposeIntent(intent_id="i1", intent_type="send_email",
                                          confidence=0.9, description="")],
        ambiguities=[DecomposeAmbiguity(
            ambiguity_id="a1",
            summary="Which Alice do you mean?",
            options=[
                DecomposeAmbiguityOption(id="alice@x.x", label="Alice from prompt"),
                DecomposeAmbiguityOption(id="alice@y.y", label="Alice from earlier email"),
            ],
        )],
    ))
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: provider)

    state = {"prompt": "email alice — alice@x.x or alice@y.y?"}
    result = decompose_classify(state)  # type: ignore[arg-type]
    ambigs = result["ambiguities"]
    assert len(ambigs) == 1
    assert len(ambigs[0].options) == 2
    assert ambigs[0].options[0].id == "alice@x.x"
    assert ambigs[0].options[1].label == "Alice from earlier email"
