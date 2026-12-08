"""Parser for kit K1 task and exploration summaries."""

from __future__ import annotations

import re
from typing import Any

SCHEMA = "refinery.summary/1"
MAX_SECTION_CHARS = 600
SUMMARY_HEADINGS: tuple[tuple[str, str], ...] = (
    ("achieved", "What was achieved"),
    ("approach", "Approach and why"),
    ("tried", "Tried and dropped"),
    ("issues", "Known issues and risks"),
)

_HEADING_BY_LINE: dict[str, tuple[int, str]] = {
    f"## {title}": (index, key) for index, (key, title) in enumerate(SUMMARY_HEADINGS)
}
_ATX_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]+.*|[ \t]*)$")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def _match_opening_fence(line: str) -> tuple[str, int] | None:
    match = _FENCE_OPEN_RE.match(line)
    if match is None:
        return None
    fence, info = match.groups()
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence)


def _is_closing_fence(line: str, fence_char: str, fence_len: int) -> bool:
    stripped = line.lstrip(" ")
    if len(line) - len(stripped) > 3:
        return False
    trimmed = stripped.rstrip(" \t")
    return len(trimmed) >= fence_len and set(trimmed) == {fence_char}


def parse_summary(text: str) -> dict[str, Any]:
    """Parse a markdown summary into a refinery.summary/1 dictionary."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    captured: dict[str, list[str]] = {}
    current_key: str | None = None
    next_expected_index = 0
    fence_char: str | None = None
    fence_len = 0

    for line in lines:
        if fence_char is not None:
            if current_key is not None:
                captured[current_key].append(line)
            if _is_closing_fence(line, fence_char, fence_len):
                fence_char = None
                fence_len = 0
            continue

        opened = _match_opening_fence(line)
        if opened is not None:
            fence_char, fence_len = opened
            if current_key is not None:
                captured[current_key].append(line)
            continue

        matched = _HEADING_BY_LINE.get(line.rstrip(" \t"))
        if matched is not None:
            index, key = matched
            if index >= next_expected_index:
                captured[key] = []
                current_key = key
                next_expected_index = index + 1
            else:
                current_key = None
            continue

        if _ATX_HEADING_RE.match(line):
            current_key = None
            continue

        if current_key is not None:
            captured[current_key].append(line)

    sections: dict[str, str | None] = {}
    problems: list[dict[str, str]] = []
    for key, _title in SUMMARY_HEADINGS:
        if key not in captured:
            sections[key] = None
            problems.append({"section": key, "kind": "missing"})
            continue

        body = "\n".join(captured[key]).strip()
        sections[key] = body
        if not body:
            problems.append({"section": key, "kind": "empty"})
        elif len(body) > MAX_SECTION_CHARS:
            problems.append({"section": key, "kind": "too_long"})

    return {
        "schema": SCHEMA,
        "sections": sections,
        "problems": problems,
    }
