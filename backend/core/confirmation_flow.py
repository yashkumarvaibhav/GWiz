"""Verb classification and risk assessment for Workspace CLI invocations.

`argv` from the chat engine ends up either passing straight through (read-only),
flagged for user confirmation (mutation), or treated as destructive (extra
guard-rails). The verb sets and `argv_risk_class` helpers below are how the
chat engine makes that call.
"""

from __future__ import annotations

import re
from collections.abc import Sequence


READ_ONLY_VERBS = {
    "aggregate",
    "describe",
    "download",
    "get",
    "list",
    "preview",
    "query",
    "search",
    "show",
    "stat",
    "watch",
}

MUTATION_VERBS = {
    "add",
    "append",
    "copy",
    "create",
    "disable",
    "draft",
    "enable",
    "insert",
    "label",
    "modify",
    "move",
    "patch",
    "post",
    "reply",
    "schedule",
    "send",
    "share",
    "update",
}

DESTRUCTIVE_VERBS = {
    "cancel",
    "delete",
    "destroy",
    "expunge",
    "purge",
    "remove",
    "revoke",
    "suspend",
    "trash",
}


_FRAGMENT_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+")


def argv_operation(argv: Sequence[str]) -> str | None:
    """Return the workspace verb in `argv`, or None if none matches.

    Walks tokens until it hits a flag (token starting with `-`). For each
    token, checks the full token then any CamelCase fragments. Tokens may be
    prefixed with `+` (a partner-specific syntax) which is stripped.
    """
    known_verbs = READ_ONLY_VERBS | MUTATION_VERBS | DESTRUCTIVE_VERBS
    for token in argv:
        if token.startswith("-"):
            break

        normalized = token.lower().lstrip("+")
        if normalized in known_verbs:
            return normalized

        for fragment in _FRAGMENT_RE.findall(token.lstrip("+")):
            fragment_normalized = fragment.lower()
            if fragment_normalized in known_verbs:
                return fragment_normalized

    return None


def read_only_argv(argv: list[str]) -> bool:
    verb = argv_operation(argv)
    return verb in READ_ONLY_VERBS if verb is not None else False


def argv_risk_class(argv: list[str]) -> str:
    """Return one of: 'read_only', 'mutation', 'destructive'.

    Unknown verbs default to 'mutation' (safe side — requires confirmation).
    """
    verb = argv_operation(argv)
    if verb is None:
        return "mutation"

    if verb in READ_ONLY_VERBS:
        return "read_only"
    if verb in DESTRUCTIVE_VERBS:
        return "destructive"
    if verb in MUTATION_VERBS:
        return "mutation"
    return "mutation"
