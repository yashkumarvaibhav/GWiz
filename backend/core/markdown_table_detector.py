"""Parser-based markdown-table detector for tool-grounded prose (R2).

HALLUCINATION_MITIGATION_PLAN.md §5 R2 + §14 PR-2 #15. After R2's
present_table tool lands, the model must not also ship Markdown tables
for tool-grounded data in its final prose — that path bypasses the
validator and reopens H3. This module spots GFM-style tables in arbitrary
text, while being deliberately conservative about non-tables (alignment-
row variants, fenced code blocks, single `|` lines that happen for other
reasons).

The detector is normalized line-by-line scanning rather than a regex
single-shot. The plan called this out explicitly (Codex amendment #7):
alignment-row variants and code blocks break a literal `|---|---|`
regex.
"""

from __future__ import annotations

import re

# A GFM separator-row cell looks like one of: ---, :---, ---:, :---:.
# Optional leading/trailing whitespace inside the cell. At least three
# dashes is the GFM minimum.
_SEPARATOR_CELL_RE = re.compile(r"^\s*:?-{3,}:?\s*$")


def _strip_fences(text: str) -> str:
    """Remove *closed* fenced code blocks from `text` so their contents
    cannot trigger the detector.

    Handles both ``` and ~~~ fences. Review round 6 (Low): an UNCLOSED
    fence opener must NOT swallow the remainder of the text — otherwise a
    model could hide a real grounded table behind an unterminated ```
    and slip it past the R2 markdown gate. We buffer lines after an
    opener and only discard them once a matching closer is seen; if EOF
    arrives with the fence still open, the buffered lines are restored
    (the opener line itself stays dropped, which is harmless).
    """
    out: list[str] = []
    fenced_buffer: list[str] = []
    in_fence = False
    fence_char: str | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if not in_fence:
            if stripped.startswith("```"):
                in_fence, fence_char, fenced_buffer = True, "```", []
                continue
            if stripped.startswith("~~~"):
                in_fence, fence_char, fenced_buffer = True, "~~~", []
                continue
            out.append(line)
        else:
            if fence_char and stripped.startswith(fence_char):
                # Closed fence → discard the buffered fenced content.
                in_fence, fence_char, fenced_buffer = False, None, []
            else:
                fenced_buffer.append(line)
    if in_fence:
        # Unclosed fence at EOF → the content was never really a code
        # block; keep it eligible for table detection.
        out.extend(fenced_buffer)
    return "\n".join(out)


def _looks_like_pipe_table_row(line: str) -> bool:
    """True if `line` looks like a GFM table row (header or body).

    A row is recognised when it has at least one pipe-delimited cell with
    content. This must accept BOTH the multi-column `| a | b |` form AND
    the single-column `| Grade |` form: GFM allows one-column tables, and
    `_is_separator_row` already accepts a single-cell `|---|` separator —
    if the row check were stricter than the separator check, a
    one-column tool-grounded table would slip past the R2 markdown gate.

    A bare line with no pipes at all is not a table row. The
    separator-row pairing in `contains_markdown_table` is what ultimately
    distinguishes a real table from a stray pipe in prose.
    """
    stripped = line.strip()
    if not stripped or "|" not in stripped:
        return False
    had_edge_pipe = stripped.startswith("|") or stripped.endswith("|")
    body = stripped
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    cells = [cell.strip() for cell in body.split("|")]
    # Need at least one non-empty cell. A row with an internal pipe has
    # ≥2 cells; a single-column `| Grade |` has one cell but a leading/
    # trailing edge pipe — both are valid GFM rows.
    if not any(cells):
        return False
    return len(cells) >= 2 or had_edge_pipe


def _is_separator_row(line: str) -> bool:
    """A GFM separator row consists ONLY of `|`, dashes, colons, and
    whitespace, with each cell matching the `_SEPARATOR_CELL_RE` pattern."""
    stripped = line.strip()
    if not stripped:
        return False
    body = stripped
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    cells = body.split("|")
    if not cells:
        return False
    # Each cell must match the separator-row cell shape, and we need at
    # least one cell (a bare `|---|` with one cell still counts).
    return all(_SEPARATOR_CELL_RE.match(cell) for cell in cells)


def contains_markdown_table(text: str) -> bool:
    """True iff `text` contains a GFM-style pipe table after stripping
    fenced code blocks.

    A "table" is one or more pipe-table rows immediately preceded by
    a header row + separator row pair. We look for an adjacent
    (header, separator) couplet — that pattern is unique to tables and
    cannot be confused with a stray `|` line.

    Used by R2's loop machinery to block tool-grounded prose that
    re-emits a Markdown table instead of using present_table.
    """
    cleaned = _strip_fences(text)
    lines = cleaned.splitlines()
    for i in range(len(lines) - 1):
        if _looks_like_pipe_table_row(lines[i]) and _is_separator_row(lines[i + 1]):
            return True
    return False
