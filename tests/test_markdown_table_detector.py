"""Unit tests for the markdown-table detector + R2 loop gates.

HALLUCINATION_MITIGATION_PLAN.md §5 R2, §14 PR-2 #15. Codex amendment #7
required a parser-based detector (not a literal `|---|---|` regex), with
explicit fixtures for alignment-row variants and fenced code blocks.
"""

from __future__ import annotations

import pytest

from backend.core.markdown_table_detector import contains_markdown_table


# -- Positive: real tables should be detected ----------------------------------


def test_detects_basic_pipe_table():
    text = """| Col A | Col B |
| --- | --- |
| 1 | 2 |"""
    assert contains_markdown_table(text) is True


def test_detects_alignment_row_left():
    text = """| Col A | Col B |
| :--- | :--- |
| 1 | 2 |"""
    assert contains_markdown_table(text) is True


def test_detects_alignment_row_right():
    text = """| Col A | Col B |
| ---: | ---: |
| 1 | 2 |"""
    assert contains_markdown_table(text) is True


def test_detects_alignment_row_center():
    text = """| Col A | Col B |
| :---: | :---: |
| 1 | 2 |"""
    assert contains_markdown_table(text) is True


def test_detects_table_with_surrounding_prose():
    text = """Here are your grades.

| Assignment | Grade |
| --- | --- |
| PA01 | 30 |
| PA02 | 31 |

Let me know if you need anything else."""
    assert contains_markdown_table(text) is True


def test_detects_table_without_leading_trailing_pipes():
    text = """Col A | Col B
--- | ---
1 | 2"""
    assert contains_markdown_table(text) is True


def test_detects_single_column_table():
    """Copilot review round 5: a one-column GFM table is valid and renders
    as a table. The detector previously missed it because the header-row
    check required an internal pipe while the separator check accepted a
    single-cell `|---|` — an inconsistency that let a one-column
    tool-grounded table slip past the R2 gate."""
    text = """| Grade |
|---|
| 30 |"""
    assert contains_markdown_table(text) is True


# -- Negative: things that look table-ish but aren't --------------------------


def test_does_not_trigger_on_single_pipe_line():
    """A single `|` in prose (e.g. a sentence about programming) is NOT a
    table — there's no separator row beneath it."""
    text = "Use ls | grep foo to filter the list."
    assert contains_markdown_table(text) is False


def test_does_not_trigger_inside_fenced_code_block():
    text = """Here's an example you might see in markdown:

```
| Col A | Col B |
| --- | --- |
| 1 | 2 |
```

(That's the GFM syntax.)"""
    assert contains_markdown_table(text) is False


def test_does_not_trigger_inside_tilde_fenced_code_block():
    text = """~~~
| Col A | Col B |
| --- | --- |
| 1 | 2 |
~~~"""
    assert contains_markdown_table(text) is False


def test_unclosed_fence_does_not_hide_a_real_table():
    """Review round 6 (Low): an UNCLOSED fence must not swallow a real
    table after it. A model could otherwise hide a grounded table behind
    an unterminated ``` and bypass the R2 markdown gate. The content
    after an unclosed opener stays eligible for detection."""
    text = """```
| Col A | Col B |
| --- | --- |
| 1 | 2 |
"""
    assert contains_markdown_table(text) is True


def test_closed_fence_still_strips_table_inside():
    """A properly CLOSED fence still hides its table (the common case —
    an example of GFM syntax inside a code block)."""
    text = """Here's the syntax:
```
| Col A | Col B |
| --- | --- |
| 1 | 2 |
```
That's it."""
    assert contains_markdown_table(text) is False


def test_does_not_trigger_on_lone_separator():
    text = """| --- | --- |"""
    # No header row above it → not a table.
    assert contains_markdown_table(text) is False


def test_does_not_trigger_on_empty_text():
    assert contains_markdown_table("") is False


def test_does_not_trigger_on_prose_with_pipes_no_separator():
    text = """Field one | Field two
This is also a sentence with a pipe in it | yes really"""
    # Two pipe-table-ish lines but no separator row → not a table.
    assert contains_markdown_table(text) is False


def test_handles_unicode_aligned_table():
    """Tables with extra whitespace for visual alignment should still
    detect."""
    text = """|   Col A   |   Col B   |
|   ---     |   ---     |
|    1      |    2      |"""
    assert contains_markdown_table(text) is True


# -- Integration: R2 markdown-table retry + refusal in _handle_llm_turn -------


def _final(text: str):
    from backend.llm.providers import LLMResponse
    return LLMResponse(text=text, function_calls=[])


def _gws_call(argv, call_id="fc1"):
    from backend.llm.providers import LLMFunctionCallRequest, LLMResponse
    return LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(id=call_id, name="gws_exec", args={"argv": argv})],
    )


class _FakeProvider:
    def __init__(self, responses):
        self._responses = list(responses)
        self.call_count = 0

    def generate_content(self, *, contents, system_instruction, function_declarations, sampling=None):
        if self.call_count >= len(self._responses):
            raise AssertionError(f"FakeProvider exhausted after {self.call_count} calls")
        r = self._responses[self.call_count]
        self.call_count += 1
        return r

    def generate_structured(self, **_):
        raise NotImplementedError


@pytest.fixture
def stub_chat_path(monkeypatch):
    """Wire FakeProvider + a stub gws_exec; return a setup helper."""
    import backend.chat_engine as ce

    def _setup(responses):
        fake = _FakeProvider(responses)
        monkeypatch.setattr(ce, "get_llm_provider", lambda: fake)

        def _fake_gws_exec(argv, user_id, context=None):
            from backend.chat_engine import ToolExecution
            return ToolExecution(
                tool="gws_exec",
                argv=argv,
                result_json={"courses": [{"id": "c1", "name": "GRS"}]},
                exit_code=0,
                duration_ms=1,
            )
        monkeypatch.setattr(ce, "gws_exec", _fake_gws_exec)
        return fake

    return _setup


def test_loop_blocks_markdown_table_and_retries(stub_chat_path):
    """A tool-grounded turn whose final text contains a Markdown table
    triggers the R2 retry path: the synthetic R2 message is appended and
    the loop continues."""
    from backend.chat_engine import _handle_llm_turn

    responses = [
        _gws_call(["classroom", "courses", "list"], "fc-list"),
        _final("Here are your grades:\n\n| PA | Grade |\n| --- | --- |\n| 01 | 30 |"),
        _final("Use the rendered table above for your grades."),
    ]
    fake = stub_chat_path(responses)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[],
        conversation_history=[{"role": "user", "content": "marks?"}],
    )
    # Three LLM calls: list + ungrounded table + the corrected response.
    assert fake.call_count == 3
    assert "rendered table" in result.assistant_content
    # The R2 retry prompt should have been appended to contents on retry.
    # (The corrected final text is what gets returned to the user.)


def test_loop_refuses_after_markdown_table_retry_exhausted(stub_chat_path):
    """If the model still ships a Markdown table after the one allowed
    retry, R2_REFUSAL_TEXT is returned with metadata flag."""
    from backend.chat_engine import R2_REFUSAL_TEXT, _handle_llm_turn

    bad_table = "Here are your grades:\n\n| PA | Grade |\n| --- | --- |\n| 01 | 30 |"
    responses = [
        _gws_call(["classroom", "courses", "list"], "fc-list"),
        _final(bad_table),
        _final(bad_table),  # retry pass also emits a Markdown table
    ]
    fake = stub_chat_path(responses)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[],
        conversation_history=[{"role": "user", "content": "marks?"}],
    )
    assert result.assistant_content == R2_REFUSAL_TEXT
    assert result.metadata.get("markdown_table_refusal") is True
    assert fake.call_count == 3


def test_loop_does_not_block_markdown_table_when_not_tool_grounded(stub_chat_path):
    """Illustrative tables in NON-tool-grounded turns must pass through —
    the gate is scoped to grounded turns only."""
    from backend.chat_engine import _handle_llm_turn

    responses = [
        _final("Example GFM syntax:\n\n| Col A | Col B |\n| --- | --- |\n| 1 | 2 |"),
    ]
    fake = stub_chat_path(responses)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[],
        conversation_history=[{"role": "user", "content": "show me table syntax"}],
    )
    # No retry — illustrative table allowed.
    assert fake.call_count == 1
    assert "Col A" in result.assistant_content


def test_loop_refuses_after_three_present_table_failures(stub_chat_path, monkeypatch):
    """The model attempts present_table 3 times, each cell value is
    fabricated; on the 3rd failure the loop returns R2_REFUSAL_TEXT
    with metadata.present_table_refusal=True."""
    from backend.chat_engine import R2_REFUSAL_TEXT, _handle_llm_turn
    from backend.llm.providers import LLMFunctionCallRequest, LLMResponse

    def _bad_present_call(call_id):
        return LLMResponse(
            text="",
            function_calls=[LLMFunctionCallRequest(
                id=call_id, name="present_table",
                args={
                    "title": "x",
                    "columns": [{"key": "g", "label": "G"}],
                    "rows": [{"cells": {"g": {"value": 999, "source": {"tool_call_id": "tc-fake", "json_path": "$.x"}}}}],
                },
            )],
        )

    # Step 1: gws_compose returns a small payload with id 'tc-fake'.
    compose_call = LLMResponse(
        text="",
        function_calls=[LLMFunctionCallRequest(
            id="fc-compose", name="gws_compose",
            args={"argv": ["classroom", "grade_summary", "--course", "c1"]},
        )],
    )
    # Three failed present_table attempts (value 999 doesn't match 30).
    responses = [
        compose_call,
        _bad_present_call("fc1"),
        _bad_present_call("fc2"),
        _bad_present_call("fc3"),
    ]
    fake = stub_chat_path(responses)

    import backend.chat_engine as ce

    def _fake_gws_compose(argv, user_id):
        from backend.chat_engine import ToolExecution
        return ToolExecution(
            tool="gws_compose", argv=argv,
            result_json={"x": 30},
            exit_code=0, duration_ms=1, id="tc-fake",
        )

    monkeypatch.setattr(ce, "gws_compose", _fake_gws_compose)

    result = _handle_llm_turn(
        user_id="u1", user_email="u@example.com",
        granted_scopes=[],
        conversation_history=[{"role": "user", "content": "marks"}],
    )
    assert result.assistant_content == R2_REFUSAL_TEXT
    assert result.metadata.get("present_table_refusal") is True
    # 4 LLM calls: 1 compose + 3 failed present_table attempts before refusal.
    assert fake.call_count == 4
