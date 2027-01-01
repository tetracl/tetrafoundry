"""Parser for kit K1 task and exploration summaries."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

SCHEMA = "refinery.summary/1"
MAX_SECTION_CHARS = 600
AGENT_SESSION_FOOTER = "*Posted by an agent session.*"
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
_BLOCKQUOTE_PREFIX_RE = re.compile(r"^ {0,3}>[ \t]?")
_LIST_MARKER_PREFIX_RE = re.compile(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)


def _leading_indent(text: str) -> int:
    width = 0
    for ch in text:
        if ch == " ":
            width += 1
        elif ch == "\t":
            width += 4 - (width % 4)
        else:
            break
    return width


def _strip_container_prefixes(line: str) -> tuple[str, int, int]:
    """Strip leading CommonMark blockquote and list-marker prefixes."""
    rest = line
    blockquote_depth = 0
    list_indent = 0
    while True:
        bq = _BLOCKQUOTE_PREFIX_RE.match(rest)
        if bq is not None:
            rest = rest[bq.end() :]
            blockquote_depth += 1
            list_indent = 0
            continue
        lm = _LIST_MARKER_PREFIX_RE.match(rest)
        if lm is not None:
            list_indent += len(lm.group(0).expandtabs(4))
            rest = rest[lm.end() :]
            continue
        break
    return rest, blockquote_depth, list_indent


def _strip_blockquotes(line: str, max_depth: int) -> tuple[str, int]:
    """Strip up to max_depth leading blockquote markers from a line."""
    rest = line
    depth = 0
    while depth < max_depth:
        bq = _BLOCKQUOTE_PREFIX_RE.match(rest)
        if bq is None:
            break
        rest = rest[bq.end() :]
        depth += 1
    return rest, depth


def _match_opening_fence(line: str) -> tuple[str, int, int, int] | None:
    rest, blockquote_depth, list_indent = _strip_container_prefixes(line)
    match = _FENCE_OPEN_RE.match(rest)
    if match is None:
        return None
    fence, info = match.groups()
    if fence[0] == "`" and "`" in info:
        return None
    return fence[0], len(fence), blockquote_depth, list_indent


def _is_closing_fence(rest: str, fence_char: str, fence_len: int, *, max_indent: int) -> bool:
    stripped = rest.lstrip(" \t")
    if _leading_indent(rest) > max_indent:
        return False
    trimmed = stripped.rstrip(" \t")
    return len(trimmed) >= fence_len and set(trimmed) == {fence_char}


def _longest_in_order(indices: list[int]) -> set[int]:
    """Return canonical indices in the longest strictly increasing subsequence.

    Equal-length ties prefer the lexicographically smallest tuple of canonical indices.
    """
    best: tuple[int, ...] = ()
    dp: list[tuple[int, ...]] = []
    for i, idx in enumerate(indices):
        seq = (idx,)
        for j in range(i):
            if indices[j] < idx:
                cand = dp[j] + (idx,)
                if len(cand) > len(seq) or (len(cand) == len(seq) and cand < seq):
                    seq = cand
        dp.append(seq)
        if len(seq) > len(best) or (len(seq) == len(best) and seq < best):
            best = seq
    return set(best)


def _strip_html_comments(lines: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Strip HTML comments outside fenced code blocks, preserving fenced lines verbatim."""
    cleaned: list[tuple[str, bool]] = []
    plain_buf: list[str] = []

    def _flush_plain() -> None:
        if not plain_buf:
            return
        stripped_text = _HTML_COMMENT_RE.sub("", "\n".join(plain_buf))
        cleaned.extend((line, False) for line in stripped_text.split("\n"))
        plain_buf.clear()

    for line, in_fence in lines:
        if in_fence:
            _flush_plain()
            cleaned.append((line, True))
        else:
            plain_buf.append(line)
    _flush_plain()
    return cleaned


def _clean_section_body(lines: list[tuple[str, bool]]) -> str:
    """Strip non-fenced HTML comments, trim whitespace, and stop at any standalone agent footer."""
    cleaned = _strip_html_comments(lines)
    end = len(cleaned)
    for idx, (line, in_fence) in enumerate(cleaned):
        if not in_fence and line.strip() == AGENT_SESSION_FOOTER:
            end = idx
            break
    return "\n".join(line for line, _in_fence in cleaned[:end]).strip()


def iter_markdown_lines(text: str) -> Iterator[tuple[str, bool, bool]]:
    """Yield ``(line, in_fence, in_html_comment)`` with container-aware fence tracking.

    Container-fence tracking inspects blockquote and list-marker prefixes on the
    fence-opening line itself rather than full multi-line CommonMark list continuation
    parsing.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    fence_char: str | None = None
    fence_len = 0
    fence_bq_depth = 0
    fence_min_indent = 0
    in_html_comment = False

    for line in lines:
        if fence_char is not None:
            rest, depth = _strip_blockquotes(line, fence_bq_depth) if fence_bq_depth else (line, 0)
            if depth < fence_bq_depth:
                fence_char = None
            elif fence_min_indent > 0 and rest.strip() and _leading_indent(rest) < fence_min_indent:
                fence_char = None
            elif _is_closing_fence(rest, fence_char, fence_len, max_indent=fence_min_indent + 3):
                yield line, True, False
                fence_char = None
                continue
            else:
                yield line, True, False
                continue

        if in_html_comment:
            yield line, False, True
            if "-->" in line:
                in_html_comment = False
            continue

        stripped_left = line.lstrip(" \t")
        if stripped_left.startswith("<!--"):
            if "-->" not in stripped_left[4:]:
                in_html_comment = True
            yield line, False, True
            continue

        opened = _match_opening_fence(line)
        if opened is not None:
            fence_char, fence_len, fence_bq_depth, fence_min_indent = opened
            yield line, True, False
            continue

        yield line, False, False


def parse_summary(text: str) -> dict[str, Any]:
    """Parse a markdown summary into a refinery.summary/1 dictionary.

    Recognises exact literal ``## <title>`` headings outside fenced code blocks
    and HTML comments. Container-fence tracking inspects blockquote and
    list-marker prefixes on the fence-opening line itself rather than full
    multi-line CommonMark list continuation parsing.
    """
    captured: dict[str, list[tuple[str, bool]]] = {}
    seen_order: list[int] = []
    current_key: str | None = None

    for line, in_fence, in_comment in iter_markdown_lines(text):
        if in_fence or in_comment:
            if current_key is not None:
                captured[current_key].append((line, in_fence))
            continue

        matched = _HEADING_BY_LINE.get(line.rstrip(" \t"))
        if matched is not None:
            index, key = matched
            if key not in captured:
                captured[key] = []
                seen_order.append(index)
                current_key = key
            else:
                current_key = None
            continue

        if _ATX_HEADING_RE.match(line):
            current_key = None
            continue

        if current_key is not None:
            if line.strip() == AGENT_SESSION_FOOTER:
                current_key = None
                continue
            captured[current_key].append((line, False))

    valid_indices = _longest_in_order(seen_order)
    sections: dict[str, str | None] = {}
    problems: list[dict[str, str]] = []
    for index, (key, _title) in enumerate(SUMMARY_HEADINGS):
        if index not in valid_indices:
            sections[key] = None
            problems.append({"section": key, "kind": "missing"})
            continue

        body = _clean_section_body(captured[key])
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


_SUMMARY_SECTIONS = frozenset({"achieved", "approach", "tried", "issues"})


def is_valid_summary(obj: Any) -> bool:
    """Return ``True`` for a well-formed ``refinery.summary/1`` object."""
    if not isinstance(obj, dict) or obj.get("schema") != "refinery.summary/1":
        return False
    sec, probs = obj.get("sections"), obj.get("problems")
    return (
        isinstance(sec, dict)
        and set(sec) == _SUMMARY_SECTIONS
        and all(v is None or isinstance(v, str) for v in sec.values())
        and isinstance(probs, list)
        and all(
            isinstance(p, dict)
            and set(p) == {"section", "kind"}
            and isinstance(p["section"], str)
            and p["section"] in _SUMMARY_SECTIONS
            and isinstance(p["kind"], str)
            and p["kind"] in {"missing", "empty", "too_long"}
            for p in probs
        )
    )
