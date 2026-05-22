"""Small text utilities used across chat-engine / llm / services."""

from __future__ import annotations

import html
import re


_INVISIBLE_CHARS_RE = re.compile(r"[​-‏﻿͏]+")
_WHITESPACE_RE = re.compile(r"\s+")


def clean_text(value: str | None) -> str:
    if not value:
        return ""

    cleaned = html.unescape(value)
    cleaned = _INVISIBLE_CHARS_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned)
    return cleaned.strip()


def shorten_for_prompt(value: str, limit: int = 180) -> str:
    cleaned = clean_text(value)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."
