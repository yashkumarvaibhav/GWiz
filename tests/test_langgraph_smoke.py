"""LangGraph API smoke test.

Phase 7 M0.2. Imports the public API surface the planner will depend on
and verifies a trivial graph can be built, invoked, interrupted, and
resumed with Command(resume=...). If a future LangGraph version breaks
any of this, CI fails here before the planner code even loads.

These are pure-import + smallest-graph tests; no LLM calls, no real
side effects.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated

import pytest


def test_imports_resolve() -> None:
    """Every LangGraph symbol the planner spec references must import."""
    from langgraph.graph import StateGraph, MessagesState, START, END  # noqa: F401
    from langgraph.types import interrupt, Command  # noqa: F401
    from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: F401
    from langchain_core.messages import HumanMessage, AIMessage  # noqa: F401
    import langsmith  # noqa: F401


def test_trivial_graph_invokes() -> None:
    """Build a 1-node graph that adds a hardcoded reply; invoke and read it."""
    from langgraph.graph import StateGraph, MessagesState, START, END
    from langchain_core.messages import AIMessage

    def add_reply(state: MessagesState) -> dict:
        return {"messages": [AIMessage(content="ok")]}

    builder = StateGraph(MessagesState)
    builder.add_node("reply", add_reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)
    graph = builder.compile()

    result = graph.invoke({"messages": []})
    assert result["messages"][-1].content == "ok"


def test_interrupt_and_resume_roundtrip() -> None:
    """Verify the interrupt → save → resume(Command) cycle works end-to-end.

    This is the exact pattern the planner uses for clarification and
    confirmation interrupts (PHASE_7_PLAN_V3 sections D and E). If this
    breaks, the entire planner UX breaks.
    """
    from langgraph.graph import StateGraph, MessagesState, START, END
    from langgraph.types import interrupt, Command
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langchain_core.messages import AIMessage

    def ask_and_resume(state: MessagesState) -> dict:
        # Pause the graph, await an external answer.
        answer = interrupt({"question": "echo what?"})
        return {"messages": [AIMessage(content=f"echo: {answer}")]}

    builder = StateGraph(MessagesState)
    builder.add_node("ask", ask_and_resume)
    builder.add_edge(START, "ask")
    builder.add_edge("ask", END)

    conn = sqlite3.connect(":memory:", check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()

    graph = builder.compile(checkpointer=saver)
    config = {"configurable": {"thread_id": "smoke-1"}}

    # First invoke: hits the interrupt; result includes the interrupt payload.
    first = graph.invoke({"messages": []}, config=config)
    assert "__interrupt__" in first or first.get("messages", []) == []

    # Resume with the answer using Command(resume=...). This is the exact call
    # shape PHASE_7_PLAN_V3 §D pseudocode requires.
    resumed = graph.invoke(Command(resume="hello"), config=config)
    assert resumed["messages"][-1].content == "echo: hello"


def test_sqlite_saver_persists_across_instances() -> None:
    """A new SqliteSaver pointed at the same DB must see prior checkpoints.

    This verifies our M2.1 design where the saver is opened at app
    lifespan start and held open; if the connection survives, checkpoints
    persist. Uses an on-disk temp file because :memory: connections are
    per-handle.
    """
    import tempfile
    from pathlib import Path

    from langgraph.graph import StateGraph, MessagesState, START, END
    from langgraph.checkpoint.sqlite import SqliteSaver
    from langchain_core.messages import AIMessage

    def reply(state: MessagesState) -> dict:
        return {"messages": [AIMessage(content="persisted")]}

    builder = StateGraph(MessagesState)
    builder.add_node("reply", reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "smoke.db"
        config = {"configurable": {"thread_id": "smoke-2"}}

        # Run once with one connection.
        conn1 = sqlite3.connect(str(db_path), check_same_thread=False)
        saver1 = SqliteSaver(conn1)
        saver1.setup()
        graph1 = builder.compile(checkpointer=saver1)
        graph1.invoke({"messages": []}, config=config)
        conn1.close()

        # Reopen with a fresh connection and confirm the checkpoint is there.
        conn2 = sqlite3.connect(str(db_path), check_same_thread=False)
        saver2 = SqliteSaver(conn2)
        snapshot = saver2.get_tuple(config)
        assert snapshot is not None
        conn2.close()


def test_recursion_limit_on_invoke_not_compile() -> None:
    """Per PHASE_7_PLAN_V3 P1.4: recursion_limit is set on invoke, not compile.

    Verifies the API shape we'll use in planner.process_turn.
    """
    from langgraph.graph import StateGraph, MessagesState, START, END
    from langchain_core.messages import AIMessage

    def one_step(state: MessagesState) -> dict:
        return {"messages": [AIMessage(content="x")]}

    builder = StateGraph(MessagesState)
    builder.add_node("step", one_step)
    builder.add_edge(START, "step")
    builder.add_edge("step", END)
    graph = builder.compile()

    # recursion_limit accepted on invoke config without raising
    result = graph.invoke(
        {"messages": []},
        config={"recursion_limit": 25},
    )
    assert result["messages"][-1].content == "x"
