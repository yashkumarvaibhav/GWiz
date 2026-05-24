"""Shared fixtures for tests/agents/.

The most important fixture here defaults `_get_planner_provider` to None
across all planner tests. With a real GEMINI_API_KEY in .env, planner
nodes would otherwise hit the live Gemini API during unit tests, making
them slow and non-deterministic. Tests that want a real (or recorded)
provider override the function via monkeypatch in their own fixture.

Phase 7 M3.3.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _default_no_planner_provider(monkeypatch: pytest.MonkeyPatch):
    """Default planner provider is None for every test under tests/agents/.

    Tests that need a real or recorded provider should call
    `monkeypatch.setattr(planner_graph_module, "_get_planner_provider", ...)`
    in their own body — the autouse monkeypatch composes with that
    later override.
    """
    import backend.agents.planner_graph as planner_graph_module
    monkeypatch.setattr(planner_graph_module, "_get_planner_provider", lambda: None)
    yield
