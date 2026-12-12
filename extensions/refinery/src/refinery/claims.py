"""Fact sheet loader and draft claim checker."""

from __future__ import annotations

import bisect
import json
import math
import re
import shutil
import subprocess
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Context, Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any

FACTS_SCHEMA = "refinery.facts/1"
RECORDS_SCHEMA = "refinery.records/1"
CLAIMS_SCHEMA = "refinery.claims/1"
Facts = Sequence[dict[str, Any]]
Records = dict[str, Any] | None
FactDirs = Sequence[tuple[dict[str, Any], Path]]

_FACTS_KEYS = frozenset(
    {"schema", "id", "project", "created", "source", "facts", "noise", "figures"}
)
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]00:00)$")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CONTAINER_PREFIX_RE = re.compile(r"^(?: {0,3}>[ \t]?| {0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+)")
_URL_RE = re.compile(r"https?://[^\s<>()\[\]{}\"']+")
_HANDLE_RE = re.compile(
    r"(?<![A-Za-z0-9:/.-])(?<![A-Za-z0-9]_)"
    r"(?P<handle>"
    r"pr:\d{1,9}(?![A-Za-z0-9])"
    r"|issue:\d{1,9}(?![A-Za-z0-9])"
    r"|adr:\d{1,9}(?![A-Za-z0-9])"
    r"|commit:[0-9a-fA-F]{4,40}(?![A-Za-z0-9])"
    r"|fact:[A-Za-z0-9._/-]+"
    r"|fig:[^\s()\[\]{}<>\"'`*]+"
    r"|file:[^\s()\[\]{}<>\"'`*]+"
    r"|run:[A-Za-z0-9._:/-]+"
    r")"
)
_HANDLE_TRAILING_PUNCT = ".,;:!?"
_COMPARISON_RE = re.compile(
    r"(?<![A-Za-z0-9])(?<![A-Za-z0-9]_)"
    r"(?:faster|slower|larger|smaller|improves|regresses)"
    r"(?![A-Za-z0-9])(?!_[A-Za-z0-9])",
    re.IGNORECASE,
)
_LIST_ORDINAL_LINE_RE = re.compile(r"^([ \t]*(?:>[ \t]*)*)(\d{1,9})[.)][ \t]+")
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_MONTH_CAP = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DATE_RES = (
    re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b"),
    re.compile(r"\b(?:\d{4}/\d{1,2}/\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4})\b"),
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}\s+\d{{4}}\b", re.IGNORECASE),
    re.compile(rf"\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,\s*|\s+)\d{{4}}\b", re.IGNORECASE),
    re.compile(rf"\b{_MONTH}\s+\d{{4}}\b", re.IGNORECASE),
    re.compile(rf"\b{_MONTH_CAP}\s+(?:[12]\d|3[01]|0?[1-9])(?:st|nd|rd|th)?\b"),
    re.compile(rf"\b(?:[12]\d|3[01]|0?[1-9])(?:st|nd|rd|th)?\s+{_MONTH_CAP}\b"),
    re.compile(r"\b(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?:\s*(?:UTC|GMT|Z))?\b"),
    re.compile(r"\b(?:in|since|from|until|by)\s+(?:19|20)\d{2}\b", re.IGNORECASE),
)
_TOOL_NAMES = (
    r"python|rust|rustc|cargo|julia|fortran|gcc|clang|llvm|cuda|rocm|openmp|mpi|"
    r"cmake|macos|linux|ubuntu|debian|d2|gitleaks|pytest|ruff|numpy|scipy|"
    r"pytorch|torch|jax|git|gh|node|go|kit|release"
)
_VERSION_RES = (
    re.compile(r"\bv\d+(?:\.\d+)*(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?\b"),
    re.compile(r"\b\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?\b"),
    re.compile(r"\b(?:version|ver\.?)\s+\d+(?:\.\d+)+(?:-[0-9A-Za-z.-]+)?\b", re.IGNORECASE),
    re.compile(rf"\b(?:{_TOOL_NAMES})\s+\d+\.\d+(?:\.\d+)*(?:-[0-9A-Za-z.-]+)?\b", re.IGNORECASE),
    re.compile(r"\brefinery\.[a-z][a-z0-9_.-]*/\d+\b"),
)
_KNOWN_UNIT_SUFFIXES = frozenset(
    {
        "",
        "%",
        "×",
        "x",
        "X",
        "s",
        "ms",
        "us",
        "µs",
        "ns",
        "B",
        "KB",
        "MB",
        "GB",
        "TB",
        "KiB",
        "MiB",
        "GiB",
        "TiB",
        "Hz",
        "kHz",
        "MHz",
        "GHz",
    }
)
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9.])(?<![A-Za-z0-9]_)"
    r"(?:(?P<mult>[xX×])(?=\d|\.\d))?"
    r"(?P<sign>[+\-\u2212])?"
    r"(?P<core>(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"(?P<suffix>(?:[x×]\d+(?:[x×]\d+)*|%|×|[A-Za-zµ]+(?:/[A-Za-zµ]+)*))?"
    r"(?!\.\d)(?![A-Za-z0-9])(?!_[A-Za-z0-9])"
)
_SIGN_PRECEDERS = frozenset(" \t\n([{:;,=~≈<>*_")
_COMMIT_SHA_RE = re.compile(r"^[0-9a-fA-F]{4,40}$")
_FILE_LINE_RE = re.compile(r"^(?P<path>.+):(?P<line>\d+)$")
_ALWAYS_ABBREV_RE = re.compile(r"(?:^|\s)(?:e\.g|i\.e|vs|fig|eq|no|dr|cf|ver)$", re.IGNORECASE)
_ENDABLE_ABBREV_RE = re.compile(r"(?:^|\s)(?:etc|al)$", re.IGNORECASE)
_HEADING_RE = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_LIST_ITEM_RE = re.compile(r"^[ \t]*(?:>[ \t]*)*(?:[-*+]|\d{1,9}[.)])[ \t]+")
_HR_RE = re.compile(r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
_TABLE_ROW_RE = re.compile(r"^[ \t]*\|")


class ClaimsInputError(ValueError):
    """Raised when a fact sheet, task records file, or claim-checker input is invalid."""


class ClaimsToolError(RuntimeError):
    """Raised when a required external tool (such as ``git``) is missing or fails."""


@dataclass(frozen=True)
class _ClaimSpan:
    start: int
    end: int
    line: int
    text: str
    kind: str
    resolved: bool
    source: str | None


def _is_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise ClaimsInputError(f"duplicate JSON key: {key!r}")
        out[key] = val
    return out


def _reject_non_finite(token: str) -> Any:
    raise ClaimsInputError(f"non-finite JSON constant: {token!r}")


def _load_json_object(path: Path, *, label: str) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ClaimsInputError(f"cannot read {label}: {exc}") from exc
    try:
        doc = json.loads(
            raw, object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_non_finite
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ClaimsInputError(f"invalid JSON in {label}: {exc}") from exc
    if not isinstance(doc, dict):
        raise ClaimsInputError(f"{label}: expected a JSON object")
    return doc


def _require_str(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ClaimsInputError(f"{field}: expected a non-empty string")
    return value


def _validate_iso_ts(value: Any, *, field: str) -> None:
    raw = _require_str(value, field=field).strip()
    if not _ISO_UTC_RE.fullmatch(raw):
        raise ClaimsInputError(f"{field}: invalid ISO-8601 UTC timestamp {value!r}")
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ClaimsInputError(f"{field}: invalid ISO-8601 UTC timestamp {value!r}") from exc


def validate_fact_sheet(doc: Any, *, label: str = "fact sheet") -> dict[str, Any]:
    """Validate an in-memory ``refinery.facts/1`` document."""
    if not isinstance(doc, dict):
        raise ClaimsInputError(f"{label}: expected a JSON object")
    missing = sorted(_FACTS_KEYS - set(doc))
    if missing:
        raise ClaimsInputError(f"{label}: missing required key(s): {', '.join(missing)}")
    unknown = sorted(set(doc) - _FACTS_KEYS)
    if unknown:
        raise ClaimsInputError(f"{label}: unknown key(s): {', '.join(unknown)}")
    if doc["schema"] != FACTS_SCHEMA:
        raise ClaimsInputError(f"{label}: expected schema {FACTS_SCHEMA!r}, got {doc['schema']!r}")
    for key in ("id", "project", "source"):
        _require_str(doc[key], field=f"{label}.{key}")
    _validate_iso_ts(doc["created"], field=f"{label}.created")

    facts = doc["facts"]
    if not isinstance(facts, dict):
        raise ClaimsInputError(f"{label}.facts: expected a mapping")
    for k, v in facts.items():
        if not isinstance(k, str) or not k or any(ch.isspace() for ch in k):
            raise ClaimsInputError(f"{label}.facts: invalid fact key {k!r}")
        if not (isinstance(v, (bool, str)) or _is_number(v)):
            raise ClaimsInputError(f"{label}.facts[{k!r}]: expected finite number, string, or bool")

    noise = doc["noise"]
    if not isinstance(noise, dict):
        raise ClaimsInputError(f"{label}.noise: expected a mapping")
    for k, v in noise.items():
        if not isinstance(k, str) or k not in facts:
            raise ClaimsInputError(f"{label}.noise: key {k!r} is not present in facts")
        if not _is_number(facts[k]):
            raise ClaimsInputError(f"{label}.noise[{k!r}]: noise requires a numeric fact")
        if v is not None and (not _is_number(v) or v < 0):
            raise ClaimsInputError(
                f"{label}.noise[{k!r}]: expected non-negative finite number or null"
            )

    figures = doc["figures"]
    if not isinstance(figures, list) or any(
        not isinstance(item, str) or not item.strip() for item in figures
    ):
        raise ClaimsInputError(f"{label}.figures: expected a list of non-empty strings")
    return doc


def load_fact_sheet(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.facts/1`` JSON document."""
    doc = _load_json_object(path, label=path.name)
    return validate_fact_sheet(doc, label=path.name)


def validate_records(doc: Any, *, label: str = "records") -> dict[str, Any]:
    """Validate an in-memory ``refinery.records/1`` document."""
    if not isinstance(doc, dict):
        raise ClaimsInputError(f"{label}: expected a JSON object")
    if doc.get("schema") != RECORDS_SCHEMA:
        raise ClaimsInputError(
            f"{label}: expected schema {RECORDS_SCHEMA!r}, got {doc.get('schema')!r}"
        )
    _require_str(doc.get("project"), field=f"{label}.project")
    for section in ("milestones", "tasks", "explorations", "decisions"):
        items = doc.get(section)
        if not isinstance(items, list) or any(not isinstance(it, dict) for it in items):
            raise ClaimsInputError(f"{label}.{section}: expected a list of objects")
    if "unparsed_review_lines" in doc:
        val = doc["unparsed_review_lines"]
        if not _is_int(val) or val < 0:
            raise ClaimsInputError(f"{label}.unparsed_review_lines: expected non-negative int")

    for i, ms in enumerate(doc["milestones"]):
        if "issue" in ms and not _is_int(ms["issue"]):
            raise ClaimsInputError(f"{label}.milestones[{i}].issue: expected int")
        for fld in ("tasks_total", "tasks_closed"):
            if fld in ms and (not _is_int(ms[fld]) or ms[fld] < 0):
                raise ClaimsInputError(f"{label}.milestones[{i}].{fld}: expected non-negative int")

    for i, task in enumerate(doc["tasks"]):
        if "issue" in task and not _is_int(task["issue"]):
            raise ClaimsInputError(f"{label}.tasks[{i}].issue: expected int")
        if "pr" in task and task["pr"] is not None:
            pr = task["pr"]
            if not isinstance(pr, dict) or ("number" in pr and not _is_int(pr["number"])):
                raise ClaimsInputError(f"{label}.tasks[{i}].pr: expected object with int number")
        if "reviews" in task:
            reviews = task["reviews"]
            if not isinstance(reviews, list) or any(
                not isinstance(r, dict) or ("round" in r and not _is_int(r["round"]))
                for r in reviews
            ):
                raise ClaimsInputError(f"{label}.tasks[{i}].reviews: expected list of review dicts")

    for i, exp in enumerate(doc["explorations"]):
        if "issue" in exp and not _is_int(exp["issue"]):
            raise ClaimsInputError(f"{label}.explorations[{i}].issue: expected int")

    for i, dec in enumerate(doc["decisions"]):
        if "issue" in dec and dec["issue"] is not None and not _is_int(dec["issue"]):
            raise ClaimsInputError(f"{label}.decisions[{i}].issue: expected int or null")
        if "adr" in dec and dec["adr"] is not None and not isinstance(dec["adr"], str):
            raise ClaimsInputError(f"{label}.decisions[{i}].adr: expected str or null")
    return doc


def load_records(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.records/1`` JSON document."""
    doc = _load_json_object(path, label=path.name)
    return validate_records(doc, label=path.name)


def _blank_span(buf: list[str], start: int, end: int) -> None:
    for idx in range(start, end):
        if buf[idx] != "\n":
            buf[idx] = " "


def _leading_indent(line: str) -> int:
    width = 0
    for ch in line:
        if ch == " ":
            width += 1
        elif ch == "\t":
            width += 4 - (width % 4)
        else:
            break
    return width


def _strip_containers(line: str) -> str:
    while (m := _CONTAINER_PREFIX_RE.match(line)) is not None:
        line = line[m.end() :]
    return line


def _mask_code_blocks(text: str) -> tuple[str, set[int]]:
    """Mask fenced and 4-space indented code blocks (outside lists), preserving newlines."""
    out_lines: list[str] = []
    code_lines: set[int] = set()
    fence_char: str | None = None
    fence_len = 0
    in_indented = False
    in_list = False
    after_blank = True

    for lineno, line in enumerate(text.split("\n"), start=1):
        rest = _strip_containers(line)
        if fence_char is not None:
            code_lines.add(lineno)
            out_lines.append(" " * len(line))
            stripped = rest.lstrip(" \t")
            trimmed = stripped.rstrip(" \t")
            if (
                len(rest) - len(stripped) <= 3
                and len(trimmed) >= fence_len
                and set(trimmed) == {fence_char}
            ):
                fence_char = None
                after_blank = True
            continue

        stripped = line.strip()
        if not stripped:
            out_lines.append(line)
            after_blank = True
            continue

        if in_indented:
            if _leading_indent(line) >= 4:
                code_lines.add(lineno)
                out_lines.append(" " * len(line))
                after_blank = False
                continue
            in_indented = False

        if not in_list and after_blank and _leading_indent(line) >= 4:
            in_indented = True
            code_lines.add(lineno)
            out_lines.append(" " * len(line))
            after_blank = False
            continue

        opened = _FENCE_OPEN_RE.match(rest)
        if opened is not None and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
            fence_char, fence_len = opened.group(1)[0], len(opened.group(1))
            code_lines.add(lineno)
            out_lines.append(" " * len(line))
            after_blank = False
            continue

        if _LIST_ITEM_RE.match(line) is not None:
            in_list = True
        elif after_blank and _leading_indent(line) < 2:
            in_list = False
        after_blank = False
        out_lines.append(line)

    return "\n".join(out_lines), code_lines


def _mask_comments_and_inline_code(text: str, starts: list[int], code_lines: set[int]) -> str:
    """Mask HTML comments and CommonMark inline code spans left-to-right, preserving newlines."""
    buf = list(text)
    i = 0
    n = len(text)
    failed_tick_limit: dict[int, int] = {}
    while i < n:
        if text[i] == "\\" and i + 1 < n and text[i + 1] == "`":
            i += 2
            continue
        if text.startswith("<!--", i):
            close = text.find("-->", i + 4)
            if close != -1:
                _blank_span(buf, i, close + 3)
                i = close + 3
                continue
        if text[i] == "`":
            run_end = i
            while run_end < n and text[run_end] == "`":
                run_end += 1
            tick_len = run_end - i
            if failed_tick_limit.get(tick_len, -1) >= run_end:
                i = run_end
                continue
            j = run_end
            closed = False
            while j < n:
                if text[j] == "\n":
                    next_line = _offset_to_line(j + 1, starts)
                    if next_line in code_lines:
                        break
                    k = j + 1
                    while k < n and text[k] in " \t":
                        k += 1
                    if k == n or text[k] == "\n":
                        break
                if text[j] == "`":
                    c_end = j
                    while c_end < n and text[c_end] == "`":
                        c_end += 1
                    if c_end - j == tick_len:
                        _blank_span(buf, i, c_end)
                        i = c_end
                        closed = True
                        break
                    j = c_end
                else:
                    j += 1
            if not closed:
                failed_tick_limit[tick_len] = j
                i = run_end
            continue
        i += 1
    return "".join(buf)


def _mask_list_ordinals(original_lines: list[str], text: str, code_lines: set[int]) -> str:
    """Mask ordered list markers at block starts and across wrapped/loose list items."""
    lines = text.split("\n")
    out: list[str] = []
    can_start_list = True
    in_list = False
    after_blank = False

    for idx, (orig, masked) in enumerate(zip(original_lines, lines, strict=True)):
        lineno = idx + 1
        stripped = orig.strip()
        is_blank = not stripped or lineno in code_lines or _HR_RE.match(orig) is not None
        is_heading = _HEADING_RE.match(orig) is not None

        if is_blank:
            out.append(masked)
            can_start_list = True
            after_blank = True
            if lineno in code_lines or _HR_RE.match(orig) is not None:
                in_list = False
            continue

        m = _LIST_ORDINAL_LINE_RE.match(orig)
        if m is not None and (in_list or can_start_list or m.group(2) == "1"):
            out.append(" " * m.end() + masked[m.end() :])
            in_list = True
            can_start_list = True
            after_blank = False
            continue

        out.append(masked)
        if _LIST_ITEM_RE.match(orig) is not None:
            in_list = True
            can_start_list = True
            after_blank = False
        elif is_heading:
            in_list = False
            can_start_list = True
            after_blank = False
        elif orig.lstrip(" \t").startswith(">"):
            can_start_list = True
            after_blank = False
        elif in_list and after_blank and _leading_indent(orig) < 2:
            in_list = False
            can_start_list = False
            after_blank = False
        else:
            can_start_list = False
            after_blank = False
    return "\n".join(out)


def _mask_regex(text: str, patterns: Sequence[re.Pattern[str]]) -> str:
    buf = list(text)
    for rx in patterns:
        for m in rx.finditer(text):
            _blank_span(buf, m.start(), m.end())
    return "".join(buf)


def _line_starts(text: str) -> list[int]:
    return [0, *(idx + 1 for idx, ch in enumerate(text) if ch == "\n")]


def _offset_to_line(offset: int, starts: list[int]) -> int:
    return bisect.bisect_right(starts, offset)


def _validate_rel_path(raw_rel: str) -> PurePosixPath | None:
    if not raw_rel or "\x00" in raw_rel or "\\" in raw_rel or raw_rel.startswith(("/", "~")):
        return None
    rel = PurePosixPath(raw_rel)
    if rel.is_absolute() or ".." in rel.parts or rel.as_posix() == ".":
        return None
    return rel


def _resolve_contained_file(base_dir: Path | None, raw_rel: str) -> tuple[Path, str] | None:
    if base_dir is None or _validate_rel_path(raw_rel) is None:
        return None
    root = base_dir.resolve()
    target = (root / raw_rel).resolve()
    if target == root or not target.is_relative_to(root) or not target.is_file():
        return None
    return target, target.relative_to(root).as_posix()


def _require_git() -> str:
    git_bin = shutil.which("git")
    if git_bin is None:
        raise ClaimsToolError("missing required external program: git")
    return git_bin


def _is_git_root(base_dir: Path | None) -> bool:
    return base_dir is not None and (base_dir / ".git").exists()


def _run_git(git_bin: str, base_dir: Path, args: Sequence[str], *, text: bool = True) -> Any:
    try:
        return subprocess.run(
            [git_bin, "-C", str(base_dir), *args],
            capture_output=True,
            text=text,
            check=False,
        )
    except OSError as exc:
        raise ClaimsToolError(f"failed to execute git: {exc}") from exc


def _git_commit_exists(git_bin: str, base_dir: Path, sha: str) -> bool:
    proc = _run_git(git_bin, base_dir, ["rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}"])
    if proc.returncode != 0:
        return False
    full_sha = proc.stdout.strip().lower()
    return len(full_sha) == 40 and full_sha.startswith(sha.lower())


def _git_file_lines(git_bin: str, base_dir: Path, sha: str, rel_path: str) -> int | None:
    spec = f"{sha}:{rel_path}"
    kind = _run_git(git_bin, base_dir, ["cat-file", "-t", spec])
    if kind.returncode != 0 or kind.stdout.strip() != "blob":
        return None
    proc = _run_git(git_bin, base_dir, ["cat-file", "-p", spec], text=False)
    if proc.returncode != 0:
        return None
    return len(proc.stdout.splitlines())


def _resolve_handle_internal(
    handle: str,
    facts: Facts,
    records: Records = None,
    *,
    base_dir: Path | None = None,
    runs: Collection[str] | None = None,
    cited_commit: tuple[str, bool] | None = None,
    fact_dirs: FactDirs = (),
) -> str | None:
    if ":" not in handle:
        return None
    prefix, value = handle.split(":", 1)
    if not value:
        return None

    if prefix == "fact":
        for sheet in facts:
            if value in sheet["facts"]:
                return f"fact:{value}"
        return None

    if prefix == "pr":
        if records is None or not value.isdigit() or len(value) > 9:
            return None
        pr_num = int(value)
        for task in records.get("tasks", []):
            pr = task.get("pr")
            if isinstance(pr, dict) and _is_int(pr.get("number")) and pr["number"] == pr_num:
                return f"records:pr:{pr_num}"
        return None

    if prefix == "issue":
        if records is None or not value.isdigit() or len(value) > 9:
            return None
        issue_num = int(value)
        for section in ("milestones", "tasks", "explorations", "decisions"):
            for item in records.get(section, []):
                if _is_int(item.get("issue")) and item["issue"] == issue_num:
                    return f"records:issue:{issue_num}"
        return None

    if prefix == "adr":
        if records is None or not value.isdigit() or len(value) > 9:
            return None
        expected_adr = f"ADR-{value}"
        for dec in records.get("decisions", []):
            adr = dec.get("adr")
            if isinstance(adr, str) and adr.upper() == expected_adr.upper():
                return f"records:adr:{adr}"
        return None

    if prefix == "fig":
        resolved = _resolve_contained_file(base_dir, value)
        if resolved is not None:
            return f"fig:{resolved[1]}"
        for sheet, fdir in fact_dirs:
            if value in sheet["figures"]:
                alt = _resolve_contained_file(fdir, value)
                if alt is not None:
                    return f"fig:{alt[1]}"
        return None

    if prefix == "file":
        line_num: int | None = None
        rel_str = value
        m = _FILE_LINE_RE.match(value)
        if m is not None:
            raw_line = m.group("line")
            if len(raw_line) > 9:
                return None
            rel_str = m.group("path")
            line_num = int(raw_line)
            if line_num < 1:
                return None
        if cited_commit is not None:
            sha, commit_ok = cited_commit
            if not commit_ok or not _is_git_root(base_dir):
                return None
            assert base_dir is not None
            rel = _validate_rel_path(rel_str)
            if rel is None:
                return None
            total = _git_file_lines(_require_git(), base_dir, sha, rel.as_posix())
            if total is None or (line_num is not None and line_num > total):
                return None
            suffix = f":{line_num}" if line_num is not None else ""
            return f"file:{rel.as_posix()}{suffix}"
        resolved = _resolve_contained_file(base_dir, rel_str)
        if resolved is None:
            return None
        target, norm_rel = resolved
        if line_num is not None:
            try:
                total = len(target.read_bytes().splitlines())
            except OSError:
                return None
            if line_num > total:
                return None
            return f"file:{norm_rel}:{line_num}"
        return f"file:{norm_rel}"

    if prefix == "commit":
        git_bin = _require_git()
        if not _COMMIT_SHA_RE.fullmatch(value) or not _is_git_root(base_dir):
            return None
        assert base_dir is not None
        return f"git:{value}" if _git_commit_exists(git_bin, base_dir, value) else None

    if prefix == "run":
        if runs is not None and value in runs:
            return f"run:{value}"
        return None

    return None


def resolve_handle(
    handle: str,
    facts: Facts,
    records: Records = None,
    *,
    base_dir: Path | None = None,
    runs: Collection[str] | None = None,
    fact_dirs: FactDirs = (),
    cited_commit: str | None = None,
) -> str | None:
    """Resolve an evidence handle against loaded facts, task records, and referenced files."""
    validated_facts = [validate_fact_sheet(sheet) for sheet in facts]
    validated_records = validate_records(records) if records is not None else None
    commit_ctx: tuple[str, bool] | None = None
    if cited_commit is not None:
        sha = cited_commit.removeprefix("commit:")
        commit_ok = (
            _resolve_handle_internal(
                f"commit:{sha}", validated_facts, validated_records, base_dir=base_dir
            )
            is not None
        )
        commit_ctx = (sha, commit_ok)
    return _resolve_handle_internal(
        handle,
        validated_facts,
        validated_records,
        base_dir=base_dir,
        runs=runs,
        cited_commit=commit_ctx,
        fact_dirs=fact_dirs,
    )


def _matches_decimal(
    target: Decimal,
    sig_figs: int,
    zero_decimals: int | None,
    candidate: Decimal,
) -> bool:
    try:
        if target == 0:
            if zero_decimals is None:
                return candidate == 0
            quantum = Decimal(10) ** (-zero_decimals)
            if abs(candidate) >= quantum:
                return False
            return any(
                candidate.quantize(quantum, rounding=mode) == 0
                for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN)
            )
        if candidate == 0:
            return False
        return any(
            Context(prec=sig_figs, rounding=mode).plus(candidate) == target
            for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN)
        )
    except (ArithmeticError, ValueError):
        return False


def _parse_number_spec(core: str, sign: str) -> tuple[Decimal, int, int | None] | None:
    norm_sign = "-" if sign == "\u2212" else sign
    cleaned = f"{norm_sign}{core.replace(',', '')}"
    try:
        target = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    mantissa = re.split(r"[eE]", core.replace(",", ""), maxsplit=1)[0]
    if target == 0:
        zero_decimals = len(mantissa.split(".", 1)[1]) if "." in mantissa else None
        return target, 1, zero_decimals
    digits = mantissa.replace(".", "").lstrip("0")
    return target, max(1, len(digits)), None


def _collect_numeric_sources(facts: Facts, records: Records) -> list[tuple[Decimal, str]]:
    sources: list[tuple[Decimal, str]] = []
    for sheet in facts:
        for key in sorted(sheet["facts"]):
            val = sheet["facts"][key]
            if _is_number(val):
                sources.append((Decimal(str(val)), f"fact:{key}"))
    if records is not None:
        for ms in records.get("milestones", []):
            ms_id = ms.get("id", "")
            for field in ("tasks_closed", "tasks_total"):
                val = ms.get(field)
                if _is_int(val):
                    sources.append((Decimal(val), f"records:milestones.{ms_id}.{field}"))
        for task in records.get("tasks", []):
            t_id = task.get("id", "")
            for rev in task.get("reviews", []):
                if isinstance(rev, dict) and _is_int(rev.get("round")):
                    sources.append((Decimal(rev["round"]), f"records:tasks.{t_id}.reviews.round"))
        unparsed = records.get("unparsed_review_lines")
        if _is_int(unparsed):
            sources.append((Decimal(unparsed), "records:unparsed_review_lines"))
    return sources


def _match_number(
    core: str, sign: str, suffix: str, numeric_sources: Sequence[tuple[Decimal, str]]
) -> str | None:
    if suffix not in _KNOWN_UNIT_SUFFIXES:
        return None
    spec = _parse_number_spec(core, sign)
    if spec is None:
        return None
    target, sig_figs, zero_decimals = spec
    is_percent = suffix == "%"
    ratio_target: Decimal | None = None
    ratio_zero_dec: int | None = None
    if is_percent:
        try:
            ratio_target = target.scaleb(-2)
            ratio_zero_dec = zero_decimals + 2 if zero_decimals is not None else None
        except (ArithmeticError, ValueError):
            ratio_target = None
    for cand, src in numeric_sources:
        if _matches_decimal(target, sig_figs, zero_decimals, cand):
            return src
        if ratio_target is not None and _matches_decimal(
            ratio_target, sig_figs, ratio_zero_dec, cand
        ):
            return src
    return None


def _next_nonspace_char(lines: list[str], line_idx: int, col: int) -> str | None:
    for idx in range(line_idx, len(lines)):
        line = lines[idx]
        start = col if idx == line_idx else 0
        for ch in line[start:]:
            if ch not in " \t":
                return ch
        if idx > line_idx and not line.strip():
            return None
    return None


def _build_sentence_map(
    original_lines: list[str], masked_for_sentences: str, code_lines: set[int]
) -> list[int]:
    """Assign an integer sentence ID to every character offset in the document."""
    n = len(masked_for_sentences)
    sent_ids = [0] * (n + 1)
    lines = masked_for_sentences.split("\n")
    cur_id = 0
    offset = 0
    prev_was_block = True

    for idx, (orig, masked) in enumerate(zip(original_lines, lines, strict=True)):
        lineno = idx + 1
        line_len = len(masked)
        is_blank = (
            not orig.strip()
            or not masked.strip()
            or lineno in code_lines
            or _HR_RE.match(orig) is not None
        )
        is_heading = _HEADING_RE.match(orig) is not None
        is_list = _LIST_ITEM_RE.match(orig) is not None
        is_table = _TABLE_ROW_RE.match(orig) is not None

        if is_blank:
            cur_id += 1
            for pos in range(offset, offset + line_len + 1):
                if pos <= n:
                    sent_ids[pos] = cur_id
            prev_was_block = True
            offset += line_len + 1
            continue

        if prev_was_block or is_heading or is_list or is_table:
            cur_id += 1

        for j in range(line_len):
            pos = offset + j
            sent_ids[pos] = cur_id
            ch = masked[j]
            if ch not in ".!?":
                continue
            k = j + 1
            while k < line_len and masked[k] in ")]}\"'*_":
                k += 1
            next_ch = masked[k] if k < line_len else "\n"
            if next_ch not in (" ", "\t", "\n"):
                continue
            if ch == ".":
                window = masked[max(0, j - 8) : j]
                if _ALWAYS_ABBREV_RE.search(window):
                    continue
                if _ENDABLE_ABBREV_RE.search(window):
                    nxt = _next_nonspace_char(lines, idx, k)
                    if nxt is not None and (nxt.islower() or nxt.isdigit()):
                        continue
            cur_id += 1

        if offset + line_len <= n:
            sent_ids[offset + line_len] = cur_id
        prev_was_block = is_heading or is_table
        offset += line_len + 1

    return sent_ids


def check_claims(
    draft_text: str,
    facts: Facts,
    records: Records = None,
    *,
    base_dir: Path | None = None,
    runs: Collection[str] | None = None,
    fact_dirs: FactDirs = (),
) -> dict[str, Any]:
    """Check numeric, handle, and comparison claims in ``draft_text``."""
    validated_facts = [validate_fact_sheet(sheet) for sheet in facts]
    validated_records = validate_records(records) if records is not None else None

    normalized = draft_text.replace("\r\n", "\n").replace("\r", "\n")
    starts = _line_starts(normalized)
    original_lines = normalized.split("\n")

    no_code_blocks, code_lines = _mask_code_blocks(normalized)
    plain = _mask_comments_and_inline_code(no_code_blocks, starts, code_lines)
    no_urls = _mask_regex(plain, (_URL_RE,))

    # Extract handles first and mask them before scanning numbers and comparison words.
    raw_handles: list[tuple[int, int, int, str]] = []
    after_handles_buf = list(no_urls)
    for m in _HANDLE_RE.finditer(no_urls):
        h_start = m.start("handle")
        token = m.group("handle").rstrip(_HANDLE_TRAILING_PUNCT)
        if h_start > 0 and no_urls[h_start - 1] == "_" and token.endswith("_"):
            token = token.rstrip("_").rstrip(_HANDLE_TRAILING_PUNCT)
        if ":" not in token or token.endswith(":"):
            continue
        end = h_start + len(token)
        raw_handles.append((h_start, end, _offset_to_line(h_start, starts), token))
        _blank_span(after_handles_buf, h_start, end)
    after_handles = "".join(after_handles_buf)

    # Mask list-marker ordinals, dates, and versions before scanning numbers.
    no_ordinals = _mask_list_ordinals(original_lines, after_handles, code_lines)
    for_numbers = _mask_regex(no_ordinals, (*_DATE_RES, *_VERSION_RES))

    # Build sentence map using text where handles, dates, versions, and numbers are masked.
    sent_mask_buf = list(for_numbers)
    for m in _NUMBER_RE.finditer(for_numbers):
        _blank_span(sent_mask_buf, m.start(), m.end())
    sent_ids = _build_sentence_map(original_lines, "".join(sent_mask_buf), code_lines)

    # Resolve commit handles first and record every cited commit (resolved or not) per sentence.
    cited_commits_by_sent: dict[int, tuple[str, bool]] = {}
    handle_claims: list[_ClaimSpan] = []
    for start, end, line, token in raw_handles:
        if token.startswith("commit:"):
            src = _resolve_handle_internal(
                token, validated_facts, validated_records, base_dir=base_dir, runs=runs
            )
            cited_commits_by_sent.setdefault(
                sent_ids[start], (token.split(":", 1)[1], src is not None)
            )
            handle_claims.append(
                _ClaimSpan(start, end, line, token, "handle", src is not None, src)
            )

    for start, end, line, token in raw_handles:
        if token.startswith("commit:"):
            continue
        cited_commit = (
            cited_commits_by_sent.get(sent_ids[start]) if token.startswith("file:") else None
        )
        src = _resolve_handle_internal(
            token,
            validated_facts,
            validated_records,
            base_dir=base_dir,
            runs=runs,
            cited_commit=cited_commit,
            fact_dirs=fact_dirs,
        )
        handle_claims.append(_ClaimSpan(start, end, line, token, "handle", src is not None, src))

    # Extract and resolve numbers.
    numeric_sources = _collect_numeric_sources(validated_facts, validated_records)
    number_claims: list[_ClaimSpan] = []
    for m in _NUMBER_RE.finditer(for_numbers):
        sign = m.group("sign") or ""
        start = m.start()
        if (
            not m.group("mult")
            and sign
            and start > 0
            and for_numbers[start - 1] not in _SIGN_PRECEDERS
        ):
            sign = ""
            start = m.start("core")
        core = m.group("core")
        suffix = m.group("suffix") or ""
        text = normalized[start : m.end()]
        src = _match_number(core, sign, suffix, numeric_sources)
        number_claims.append(
            _ClaimSpan(
                start, m.end(), _offset_to_line(start, starts), text, "number", src is not None, src
            )
        )

    # Gather supporting claims per sentence (resolved numbers and resolved fact: handles).
    supporters: dict[int, tuple[int, str]] = {}
    for claim in (*number_claims, *handle_claims):
        if not claim.resolved or claim.source is None:
            continue
        if claim.kind == "number" or (claim.kind == "handle" and claim.text.startswith("fact:")):
            sid = sent_ids[claim.start]
            prev = supporters.get(sid)
            if prev is None or claim.start < prev[0]:
                supporters[sid] = (claim.start, claim.source)

    # Extract and resolve comparison words.
    comparison_claims: list[_ClaimSpan] = []
    for m in _COMPARISON_RE.finditer(after_handles):
        start, end = m.start(), m.end()
        sup = supporters.get(sent_ids[start])
        comparison_claims.append(
            _ClaimSpan(
                start,
                end,
                _offset_to_line(start, starts),
                normalized[start:end],
                "comparison",
                sup is not None,
                sup[1] if sup is not None else None,
            )
        )

    all_claims = sorted(
        (*handle_claims, *number_claims, *comparison_claims), key=lambda c: (c.start, c.end)
    )
    return {
        "schema": CLAIMS_SCHEMA,
        "claims": [
            {
                "text": c.text,
                "line": c.line,
                "kind": c.kind,
                "resolved": c.resolved,
                "source": c.source,
            }
            for c in all_claims
        ],
    }
