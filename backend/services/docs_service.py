"""Document summariser — tries OpenAI, falls back to first-sentences excerpt.

Ported from partner's backend/services/docs_service.py. Import paths fixed:
- backend.models.models           → backend.models.agent_models
- backend.openai.openai_summarize → backend.llm.openai_summarize
"""

from __future__ import annotations

import re

from backend.models.agent_models import DocumentSummarySuggestion
from backend.llm.openai_summarize import OpenAIDocumentSummarizer


def summarize_document(
    document_query: str,
    fallback_text: str | None = None,
    source_message: str | None = None,
) -> DocumentSummarySuggestion:
    content = fallback_text or document_query

    llm = OpenAIDocumentSummarizer()
    llm_summary = llm.summarize(
        document_label=document_query.strip() or "Document",
        source_message=source_message,
        document_text=content,
    )
    if llm_summary is not None and llm_summary.summary:
        return llm_summary

    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", content) if part.strip()]
    summary = " ".join(sentences[:2]) if sentences else content
    key_points: list[str] = []
    for sentence in sentences[:3]:
        cleaned = sentence.strip()
        if cleaned:
            key_points.append(cleaned)

    return DocumentSummarySuggestion(
        title=document_query.strip() or "Document Summary",
        summary=summary,
        key_points=key_points,
    )
