from __future__ import annotations

import os
from typing import Any
from collections.abc import Callable

from backend.llm.gemini_partner import gemini_api_key, gemini_plan_email


LangChainRunner = Callable[[dict[str, Any]], dict[str, Any] | None]


LANGCHAIN_AVAILABLE = True
LANGCHAIN_IMPORT_ERROR = ""

try:
    from langchain_core.prompts import ChatPromptTemplate
    from langchain_openai import ChatOpenAI
except Exception as exc:  # pragma: no cover - exercised via availability checks
    LANGCHAIN_AVAILABLE = False
    LANGCHAIN_IMPORT_ERROR = str(exc)
    ChatPromptTemplate = None  # type: ignore[assignment]
    ChatOpenAI = None  # type: ignore[assignment]


LANGCHAIN_PLAN_SCHEMA = {
    "name": "workspace_agent_plan",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "intent_type": {
                "type": "string",
                "enum": ["schedule_meeting", "set_deadline_reminder", "summarize_document", "list_documents", "unknown"],
            },
            "action_type": {
                "type": "string",
                "enum": [
                    "review_meeting_suggestions",
                    "review_reminder",
                    "review_document_summary",
                    "review_document_list",
                    "clarify_request",
                ],
            },
            "participants": {"type": "array", "items": {"type": "string"}},
            "requested_time": {"type": "string"},
            "deadline_date": {"type": "string"},
            "task_name": {"type": "string"},
            "confidence": {"type": "number"},
            "assistant_message": {"type": "string"},
            "explanation": {"type": "string"},
            "tool_plan": {"type": "array", "items": {"type": "string"}},
        },
        "required": [
            "intent_type",
            "action_type",
            "participants",
            "requested_time",
            "deadline_date",
            "task_name",
            "confidence",
            "assistant_message",
            "explanation",
            "tool_plan",
        ],
        "additionalProperties": False,
    },
}


def get_langchain_capabilities() -> dict[str, Any]:
    return {
        "available": LANGCHAIN_AVAILABLE,
        "import_error": LANGCHAIN_IMPORT_ERROR,
        "requires_env": ["OPENAI_API_KEY or GEMINI_API_KEY or GOOGLE_API_KEY"],
        "optional_env": [
            "OPENAI_INTENT_MODEL",
            "USE_LANGCHAIN_AGENT",
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "GEMINI_MODEL",
            "LANGCHAIN_TRACING_V2",
            "LANGCHAIN_API_KEY",
            "LANGCHAIN_PROJECT",
        ],
        "langsmith_tracing": os.getenv("LANGCHAIN_TRACING_V2", "").lower() == "true",
        "gemini_api_key_configured": bool(gemini_api_key()),
    }


class LangChainWorkspaceAgent:
    def __init__(
        self,
        model: str | None = None,
        runner: LangChainRunner | None = None,
    ) -> None:
        self.model = model or os.getenv("OPENAI_INTENT_MODEL") or "gpt-4o-mini"
        self._runner = runner

    def is_available(self) -> bool:
        if self._runner is not None:
            return True
        if bool(gemini_api_key()):
            return True
        return LANGCHAIN_AVAILABLE and bool(os.getenv("OPENAI_API_KEY"))

    def plan_email(self, text: str, availability_context: str) -> dict[str, Any] | None:
        if not self.is_available():
            return None

        payload = {
            "email_text": text,
            "availability_context": availability_context,
        }

        if self._runner is not None:
            return self._runner(payload)

        if (
            LANGCHAIN_AVAILABLE
            and ChatPromptTemplate is not None
            and ChatOpenAI is not None
            and bool(os.getenv("OPENAI_API_KEY"))
        ):
            from datetime import datetime
            current_date_str = datetime.now().strftime("%A, %B %d, %Y")
            prompt = ChatPromptTemplate.from_messages(
                [
                    (
                        "system",
                        (
                            "You are a workspace planning agent. "
                            f"Current date/time context: {current_date_str}. "
                            "Read the email, infer the user's intent, choose the next action type, "
                            "resolve relative dates/times to absolute formats if applicable, "
                            "and produce a tool plan that explains which assistant tools should run next. "
                            "Keep the user in control; never assume direct execution."
                        ),
                    ),
                    (
                        "human",
                        (
                            "Email text:\n{email_text}\n\n"
                            "Availability context:\n{availability_context}\n\n"
                            "Return a structured plan."
                        ),
                    ),
                ]
            )

            llm = ChatOpenAI(model=self.model, temperature=0)
            structured_llm = llm.with_structured_output(
                LANGCHAIN_PLAN_SCHEMA,
                method="json_schema",
                strict=True,
            )
            chain = prompt | structured_llm
            result = chain.invoke(payload)
            if isinstance(result, dict):
                return result

        if bool(gemini_api_key()):
            return gemini_plan_email(text, availability_context)

        return None
