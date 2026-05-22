from __future__ import annotations

from typing import Any

from backend.langchain.langchain_tools import LANGCHAIN_TOOL_REGISTRY, ToolHandler


class LangChainToolExecutor:
    def __init__(self, registry: dict[str, ToolHandler] | None = None) -> None:
        self.registry = registry or LANGCHAIN_TOOL_REGISTRY

    def execute(self, tool_plan: list[str], context: dict[str, Any]) -> list[dict[str, Any]]:
        trace: list[dict[str, Any]] = []
        for tool_name in tool_plan:
            handler = self.registry.get(tool_name)
            if handler is None:
                trace.append(
                    {
                        "tool": tool_name,
                        "status": "skipped",
                        "summary": "No registered tool handler is available for this step.",
                        "data": None,
                    }
                )
                continue

            result = handler(context)
            trace.append(
                {
                    "tool": tool_name,
                    "status": result.get("status", "ok"),
                    "summary": result.get("summary", ""),
                    "data": result.get("data"),
                }
            )
        return trace
