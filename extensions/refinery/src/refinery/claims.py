"""Fact sheet loader and draft claim checker."""

from __future__ import annotations

import bisect
import json
import math
import os
import re
import shutil
import subprocess
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any

from refinery.summary import is_valid_summary

FACTS_SCHEMA = "refinery.facts/1"
RECORDS_SCHEMA = "refinery.records/1"
CLAIMS_SCHEMA = "refinery.claims/1"
Facts = Sequence[dict[str, Any]]
Records = dict[str, Any] | None
FactDirs = Sequence[tuple[dict[str, Any], Path]]

_FACTS_KEYS = frozenset(
    {"schema", "id", "project", "created", "source", "facts", "noise", "figures"}
)
FACT_KEY_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._/-]{0,126}[A-Za-z0-9_-])?\Z")
_ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]00:00)$")
_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_CONTAINER_PREFIX_RE = re.compile(r"^(?: {0,3}>[ \t]?| {0,3}(?:[-*+]|\d{1,9}[.)])[ \t]+)")
_URL_RE = re.compile(r"https?://[^\s<>()\[\]{}\"'|]+")
_URL_TRAILING_TRIM = ".,;:!?*_~`"
_HANDLE_RE = re.compile(
    r"(?<![A-Za-z0-9:/.-])(?<![A-Za-z0-9]_)"
    r"(?P<handle>"
    r"pr:\d{1,9}(?![A-Za-z0-9])"
    r"|issue:\d{1,9}(?![A-Za-z0-9])"
    r"|adr:\d{1,9}(?![A-Za-z0-9])"
    r"|commit:[^\s()\[\]{}<>\"'`|]+"
    r"|fact:[^\s()\[\]{}<>\"'`|]+"
    r"|fig:[^\s()\[\]{}<>\"'`|]+"
    r"|file:[^\s()\[\]{}<>\"'`|]+"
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
_SOFT_WS = r"(?:[ \t]+|[ \t]*\n[ \t]*)"
_YEAR_FOLLOW_WORDS = (
    r"and|or|the|a|an|this|that|it|we|they|our|was|were|is|are|"
    r"has|have|had|will|would|could|should|when|while|before|after|"
    r"for|with|at|on|as|but|because|where|which"
)
_YEAR_BOUNDARY = (
    r"(?!\.\d)(?![eE][+-]?\d)(?![A-Za-z0-9_%×µ/])"
    rf"(?=[ \t]*(?:[,.;:!?)\]}}]|\Z|\n[ \t]*(?:\n|\Z))|{_SOFT_WS}(?:{_YEAR_FOLLOW_WORDS})\b)"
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
)
_YEAR_RANGE_RE = re.compile(
    rf"\b(?:from{_SOFT_WS}(?:19|20)\d{{2}}{_SOFT_WS}(?:to|until|through|[-\u2013\u2014]){_SOFT_WS}"
    rf"|between{_SOFT_WS}(?:19|20)\d{{2}}{_SOFT_WS}and{_SOFT_WS})"
    rf"(?:19|20)\d{{2}}{_YEAR_BOUNDARY}",
    re.IGNORECASE,
)
_IN_SINCE_UNTIL_YEAR_RE = re.compile(
    rf"\b(?:in|since|until){_SOFT_WS}(?:19|20)\d{{2}}{_YEAR_BOUNDARY}",
    re.IGNORECASE,
)
_BY_FROM_YEAR_RE = re.compile(
    rf"\b(?:by|from){_SOFT_WS}(?:19|20)\d{{2}}"
    rf"(?!{_SOFT_WS}(?:to|until|through|[-\u2013\u2014]){_SOFT_WS}\d)"
    rf"{_YEAR_BOUNDARY}",
    re.IGNORECASE,
)
_QUANT_PRECEDERS = frozenset(
    {
        "grew",
        "grow",
        "grows",
        "growing",
        "grown",
        "increased",
        "increase",
        "increases",
        "increasing",
        "decreased",
        "decrease",
        "decreases",
        "decreasing",
        "dropped",
        "drop",
        "drops",
        "dropping",
        "fell",
        "fall",
        "falls",
        "falling",
        "rose",
        "rise",
        "rises",
        "rising",
        "reduced",
        "reduce",
        "reduces",
        "reducing",
        "expanded",
        "expand",
        "expands",
        "expanding",
        "scaled",
        "scale",
        "scales",
        "scaling",
        "changed",
        "change",
        "changes",
        "changing",
        "shifted",
        "shift",
        "shifts",
        "shifting",
        "jumped",
        "jump",
        "jumps",
        "jumping",
        "multiply",
        "multiplies",
        "multiplying",
        "multiplied",
        "divide",
        "divides",
        "dividing",
        "divided",
        "add",
        "adds",
        "added",
        "adding",
        "subtract",
        "subtracts",
        "subtracted",
        "subtracting",
        "differed",
        "differs",
        "exceeded",
        "exceeds",
        "ranged",
        "ranges",
        "range",
        "varied",
        "varies",
        "vary",
        "went",
        "faster",
        "slower",
        "larger",
        "smaller",
        "higher",
        "lower",
        "more",
        "less",
        "up",
        "down",
        "off",
        "offset",
    }
)
_SECRET_RES = (
    re.compile(r"-----BEGIN\b", re.IGNORECASE),
    re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{10,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{10,}"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{17,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]+"),
    re.compile(r"(?:password|secret|token|api_key)\s*=\s*\S+", re.IGNORECASE),
)
_HIGH_ENTROPY_TOKEN_RE = re.compile(r"[A-Za-z0-9+/_=-]{20,}")
_PRIVATE_PATH_RE = re.compile(
    r"(?:/Users/|/home/|C:\\Users\\|[A-Za-z]:[\\/]|://|@|(?:^|[\s=:('\"])/[A-Za-z0-9._-]+)",
    re.IGNORECASE,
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


def safe_os_error(exc: OSError) -> str:
    """Return a path-free diagnostic string for an ``OSError``."""
    return exc.strerror or type(exc).__name__


def safe_label(path: Path) -> str:
    """Return a sanitized basename-only label suitable for diagnostics (design §3.8)."""
    name = path.name
    if not name or len(name) > 64 or has_surrogate(name) or looks_unsafe_text(name):
        return "<redacted>"
    return name


def has_surrogate(text: str) -> bool:
    """Return ``True`` if ``text`` contains an unpaired UTF-16 surrogate code point."""
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in text)


def has_control_or_space(text: str) -> bool:
    """Return ``True`` if ``text`` contains whitespace or ASCII control characters."""
    return any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def _shannon_entropy(token: str) -> float:
    counts = Counter(token)
    total = len(token)
    return -sum((count / total) * math.log2(count / total) for count in counts.values())


def _has_mixed_token_classes(token: str) -> bool:
    classes = (
        any("A" <= ch <= "Z" for ch in token)
        + any("a" <= ch <= "z" for ch in token)
        + any("0" <= ch <= "9" for ch in token)
    )
    return classes >= 2


def looks_unsafe_text(value: str) -> bool:
    """Return ``True`` if ``value`` resembles a secret, high-entropy token, or private path."""
    if (
        value.startswith(("/", "~"))
        or _PRIVATE_PATH_RE.search(value)
        or ".." in value
        or "\\" in value
        or has_control_or_space(value)
    ):
        return True
    if any(rx.search(value) for rx in _SECRET_RES):
        return True
    return any(
        _has_mixed_token_classes(m.group(0)) and _shannon_entropy(m.group(0)) > 4.0
        for m in _HIGH_ENTROPY_TOKEN_RE.finditer(value)
    )


def redact_diagnostic_value(value: Any) -> str:
    """Format an input-derived value safely for error diagnostics (design §3.8)."""
    if value is None or isinstance(value, (bool, int)):
        return repr(value)
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else "'<non-finite>'"
    if isinstance(value, Decimal):
        return repr(str(value)) if value.is_finite() else "'<non-finite>'"
    if isinstance(value, str):
        if not value or len(value) > 64 or has_surrogate(value) or looks_unsafe_text(value):
            return "'<redacted>'"
        return repr(value)
    return f"<{type(value).__name__}>"


def is_valid_fact_key(key: Any) -> bool:
    """Return ``True`` when ``key`` conforms to the unified Refinery fact-key grammar."""
    return (
        isinstance(key, str)
        and FACT_KEY_RE.fullmatch(key) is not None
        and ".." not in key
        and "//" not in key
        and not looks_unsafe_text(key)
    )


def is_finite_number(value: Any) -> bool:
    """Return ``True`` for ``int`` (excluding ``bool``) and finite ``float``/``Decimal``."""
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, Decimal):
        return value.is_finite()
    return False


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def exact_mag_parts(value: int | float | Decimal) -> tuple[int, int]:
    """Return canonical exact ``(mantissa, exponent)`` with ``mantissa >= 0`` for ``|value|``."""
    if isinstance(value, int):
        mantissa, exp = abs(value), 0
    else:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
        tup = dec.copy_abs().as_tuple()
        assert isinstance(tup.exponent, int)
        mantissa = 0
        for digit in tup.digits:
            mantissa = mantissa * 10 + digit
        exp = tup.exponent
    if mantissa == 0:
        return 0, 0
    while mantissa % 10 == 0:
        mantissa //= 10
        exp += 1
    return mantissa, exp


def cmp_sci(m1: int, e1: int, m2: int, e2: int) -> int:
    """Compare ``m1 * 10**e1`` against ``m2 * 10**e2`` exactly for ``m1, m2 >= 0``."""
    if m1 == 0 and m2 == 0:
        return 0
    if m1 == 0:
        return -1
    if m2 == 0:
        return 1
    if e1 == e2:
        return -1 if m1 < m2 else (1 if m1 > m2 else 0)
    if e1 > e2:
        de = e1 - e2
        if m1.bit_length() - 1 + 3 * de >= m2.bit_length():
            return 1
        lhs = m1 * (10**de)
        return -1 if lhs < m2 else (1 if lhs > m2 else 0)
    return -cmp_sci(m2, e2, m1, e1)


def load_json_object(
    path: Path,
    *,
    label: str | None = None,
    exc_cls: type[Exception] = ClaimsInputError,
    exact_decimal: bool = False,
) -> dict[str, Any]:
    """Load a JSON object with duplicate-key, non-finite, and optional exact-Decimal handling."""
    lbl = safe_label(path) if label is None else label
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise exc_cls(f"cannot read {lbl}: {safe_os_error(exc)}") from exc
    except UnicodeDecodeError as exc:
        raise exc_cls(f"cannot read {lbl}: invalid UTF-8 ({exc.reason})") from exc

    def _reject_dup(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key, val in pairs:
            if key in out:
                raise exc_cls(f"duplicate JSON key: {redact_diagnostic_value(key)}")
            out[key] = val
        return out

    def _reject_nf(token: str) -> Any:
        raise exc_cls(f"non-finite JSON constant: {token!r}")

    def _parse_dec(token: str) -> Decimal:
        try:
            val = Decimal(token)
        except (InvalidOperation, ValueError) as exc:
            raise exc_cls(f"invalid JSON number in {lbl}") from exc
        if not val.is_finite():
            raise exc_cls(f"non-finite JSON number in {lbl}")
        return val

    kwargs: dict[str, Any] = {
        "object_pairs_hook": _reject_dup,
        "parse_constant": _reject_nf,
    }
    if exact_decimal:
        kwargs["parse_float"] = _parse_dec
    try:
        doc = json.loads(raw, **kwargs)
    except exc_cls:
        raise
    except json.JSONDecodeError as exc:
        raise exc_cls(
            f"invalid JSON in {lbl}: {exc.msg} (line {exc.lineno}, col {exc.colno})"
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise exc_cls(f"invalid JSON in {lbl}: {type(exc).__name__}") from exc
    if not isinstance(doc, dict):
        raise exc_cls(f"{lbl}: expected a JSON object")
    return doc


def _require_str(value: Any, *, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or has_surrogate(value):
        raise ClaimsInputError(f"{field}: expected a non-empty UTF-8 string")
    return value


def _validate_iso_ts(value: Any, *, field: str) -> None:
    raw = _require_str(value, field=field).strip()
    if not _ISO_UTC_RE.fullmatch(raw):
        raise ClaimsInputError(
            f"{field}: invalid ISO-8601 UTC timestamp {redact_diagnostic_value(value)}"
        )
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ClaimsInputError(
            f"{field}: invalid ISO-8601 UTC timestamp {redact_diagnostic_value(value)}"
        ) from exc


def validate_fact_sheet(doc: Any, *, label: str = "fact sheet") -> dict[str, Any]:
    """Validate an in-memory ``refinery.facts/1`` document (supports exact ``Decimal``)."""
    if not isinstance(doc, dict):
        raise ClaimsInputError(f"{label}: expected a JSON object")
    missing = sorted(_FACTS_KEYS - set(doc))
    if missing:
        raise ClaimsInputError(f"{label}: missing required key(s): {', '.join(missing)}")
    unknown = sorted(set(doc) - _FACTS_KEYS)
    if unknown:
        shown = ", ".join(redact_diagnostic_value(k) for k in unknown)
        raise ClaimsInputError(f"{label}: unknown key(s): {shown}")
    if doc["schema"] != FACTS_SCHEMA:
        got = redact_diagnostic_value(doc["schema"])
        raise ClaimsInputError(f"{label}: expected schema {FACTS_SCHEMA!r}, got {got}")
    for key in ("id", "project", "source"):
        _require_str(doc[key], field=f"{label}.{key}")
    _validate_iso_ts(doc["created"], field=f"{label}.created")

    facts = doc["facts"]
    if not isinstance(facts, dict):
        raise ClaimsInputError(f"{label}.facts: expected a mapping")
    for k, v in facts.items():
        if not is_valid_fact_key(k):
            raise ClaimsInputError(f"{label}.facts: invalid fact key {redact_diagnostic_value(k)}")
        if isinstance(v, str):
            if has_surrogate(v):
                raise ClaimsInputError(
                    f"{label}.facts[{redact_diagnostic_value(k)}]: "
                    "unpaired Unicode surrogate is not allowed"
                )
        elif not (isinstance(v, bool) or is_finite_number(v)):
            raise ClaimsInputError(
                f"{label}.facts[{redact_diagnostic_value(k)}]: "
                "expected finite number, string, or bool"
            )

    noise = doc["noise"]
    if not isinstance(noise, dict):
        raise ClaimsInputError(f"{label}.noise: expected a mapping")
    for k, v in noise.items():
        if not isinstance(k, str) or k not in facts:
            raise ClaimsInputError(
                f"{label}.noise: key {redact_diagnostic_value(k)} is not present in facts"
            )
        if not is_finite_number(facts[k]):
            raise ClaimsInputError(
                f"{label}.noise[{redact_diagnostic_value(k)}]: noise requires a numeric fact"
            )
        if v is not None and (not is_finite_number(v) or v < 0):
            raise ClaimsInputError(
                f"{label}.noise[{redact_diagnostic_value(k)}]: "
                "expected non-negative finite number or null"
            )

    figures = doc["figures"]
    if not isinstance(figures, list) or any(
        not isinstance(item, str) or not item.strip() or has_surrogate(item) for item in figures
    ):
        raise ClaimsInputError(f"{label}.figures: expected a list of non-empty UTF-8 strings")
    return doc


def load_fact_sheet(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.facts/1`` JSON document preserving exact decimal digits."""
    lbl = safe_label(path)
    doc = load_json_object(path, label=lbl, exc_cls=ClaimsInputError, exact_decimal=True)
    return validate_fact_sheet(doc, label=lbl)


def validate_records(doc: Any, *, label: str = "records") -> dict[str, Any]:
    """Validate an in-memory ``refinery.records/1`` document."""
    if not isinstance(doc, dict):
        raise ClaimsInputError(f"{label}: expected a JSON object")
    if doc.get("schema") != RECORDS_SCHEMA:
        raise ClaimsInputError(
            f"{label}: expected schema {RECORDS_SCHEMA!r}, "
            f"got {redact_diagnostic_value(doc.get('schema'))}"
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
        # Records written before ADR-0006 have neither field; those with ``pulls`` are newer.
        upgraded = "issue_state" in dec or "pr" in dec or "pulls" in doc
        if upgraded:
            allowed = (None,) if dec.get("issue") is None else ("open", "closed")
            if "issue_state" not in dec or dec["issue_state"] not in allowed:
                raise ClaimsInputError(
                    f"{label}.decisions[{i}].issue_state: expected open or closed with an issue, "
                    "null without one"
                )
        if dec.get("pr") is not None:
            fields = ["number", "state", "draft"]
            # Records written before ADR-0009 have no summary here.
            if isinstance(dec["pr"], dict) and "summary" in dec["pr"]:
                fields.append("summary")
            _check_pull(dec["pr"], fields, field=f"{label}.decisions[{i}].pr")
        elif upgraded and "pr" not in dec:
            raise ClaimsInputError(f"{label}.decisions[{i}].pr: expected object or null")
        if upgraded:
            states = (dec["issue_state"], (dec["pr"] or {}).get("state"))
            if dec.get("state") != ("open" if "open" in states else "closed"):
                raise ClaimsInputError(
                    f"{label}.decisions[{i}].state: expected open if the issue or the pull request "
                    "is open, else closed"
                )

    # Records written before ADR-0008 have no ``pulls``.
    pulls = doc.get("pulls", [])
    if not isinstance(pulls, list):
        raise ClaimsInputError(f"{label}.pulls: expected a list of objects")
    for i, pull in enumerate(pulls):
        _check_pull(pull, _PULL_FIELDS, field=f"{label}.pulls[{i}]")
    return doc


def _one_of(*allowed: str) -> Callable[[Any], bool]:
    return lambda value: isinstance(value, str) and value in allowed


def _is_bool(value: Any) -> bool:
    return isinstance(value, bool)


def _is_iso_ts(value: Any) -> bool:
    try:
        _validate_iso_ts(value, field="")
    except ClaimsInputError:
        return False
    return True


# The fields of a ``pulls`` entry (design section 9).
_PULL_FIELDS: dict[str, tuple[Callable[[Any], bool], str]] = {
    "number": (_is_int, "int"),
    "title": (lambda value: isinstance(value, str), "str"),
    "bot": (_is_bool, "bool"),
    "state": (_one_of("open", "closed", "merged"), "open, closed or merged"),
    "draft": (_is_bool, "bool"),
    "ready": (_is_bool, "bool"),
    "merged_at": (lambda value: value is None or _is_iso_ts(value), "UTC timestamp or null"),
    "checks": (_one_of("pass", "fail", "pending", "none"), "pass, fail, pending or none"),
    "summary": (is_valid_summary, "refinery.summary/1 object"),
    "updated": (_is_iso_ts, "UTC timestamp"),
}


def _check_pull(pull: Any, fields: Collection[str], *, field: str) -> None:
    if not isinstance(pull, dict):
        raise ClaimsInputError(f"{field}: expected object")
    for name in fields:
        is_valid, expected = _PULL_FIELDS[name]
        if name not in pull or not is_valid(pull[name]):
            raise ClaimsInputError(f"{field}.{name}: expected {expected}")


def load_records(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.records/1`` JSON document."""
    lbl = safe_label(path)
    doc = load_json_object(path, label=lbl, exc_cls=ClaimsInputError, exact_decimal=False)
    return validate_records(doc, label=lbl)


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


def _mask_comments_and_inline_code(
    text: str, starts: list[int], code_lines: set[int]
) -> tuple[str, set[int]]:
    """Mask HTML comments and CommonMark inline code spans left-to-right, preserving newlines.

    Also returns 1-based line numbers whose non-whitespace content consisted solely of HTML
    comments (such as Refinery region markers), which act as structural sentence boundaries.
    """
    buf = list(text)
    comments_only_buf = list(text)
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
                _blank_span(comments_only_buf, i, close + 3)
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
    orig_lines = text.split("\n")
    comment_stripped_lines = "".join(comments_only_buf).split("\n")
    comment_only_lines = {
        lineno
        for lineno, (orig, stripped) in enumerate(
            zip(orig_lines, comment_stripped_lines, strict=True), start=1
        )
        if orig.strip() and not stripped.strip()
    }
    return "".join(buf), comment_only_lines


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


def _mask_urls(text: str) -> str:
    """Mask URLs while preserving trailing sentence punctuation and closing Markdown delimiters."""
    buf = list(text)
    for m in _URL_RE.finditer(text):
        end = m.end()
        while end > m.start() and text[end - 1] in _URL_TRAILING_TRIM:
            end -= 1
        _blank_span(buf, m.start(), end)
    return "".join(buf)


def _preceding_word_in_paragraph(text: str, pos: int) -> str | None:
    """Return the word immediately preceding ``pos`` across at most one soft line break."""
    idx = pos
    newlines = 0
    while idx > 0:
        ch = text[idx - 1]
        if ch in " \t":
            idx -= 1
        elif ch == "\n":
            newlines += 1
            if newlines > 1:
                return None
            idx -= 1
        else:
            break
    end = idx
    while idx > 0 and text[idx - 1].isalpha():
        idx -= 1
    return text[idx:end].lower() if idx < end else None


def _mask_contextual_years(text: str) -> str:
    """Mask temporal year phrases/ranges while preserving quantitative ranges and deltas."""
    buf = list(text)
    for m in _YEAR_RANGE_RE.finditer(text):
        prev = _preceding_word_in_paragraph(text, m.start())
        if prev in _QUANT_PRECEDERS:
            continue
        _blank_span(buf, m.start(), m.end())
    for m in _IN_SINCE_UNTIL_YEAR_RE.finditer(text):
        _blank_span(buf, m.start(), m.end())
    for m in _BY_FROM_YEAR_RE.finditer(text):
        prev = _preceding_word_in_paragraph(text, m.start())
        if prev in _QUANT_PRECEDERS:
            continue
        _blank_span(buf, m.start(), m.end())
    return "".join(buf)


def _strip_handle_emphasis(text: str, h_start: int, token: str) -> str:
    """Strip trailing punctuation and at most one matched Markdown emphasis delimiter."""
    token = token.rstrip(_HANDLE_TRAILING_PUNCT)
    if not token or token[-1] not in ("_", "*"):
        return token
    ech = token[-1]
    trail_len = 0
    while trail_len < len(token) and token[len(token) - 1 - trail_len] == ech:
        trail_len += 1

    # Case 1: emphasis delimiter opens immediately before the handle (e.g. _fact:k_ or _fact:k__).
    if h_start > 0 and text[h_start - 1] == ech:
        open_len = 0
        k = h_start - 1
        while k >= 0 and text[k] == ech and open_len < 3:
            open_len += 1
            k -= 1
        strip_n = min(open_len, trail_len)
        return token[:-strip_n].rstrip(_HANDLE_TRAILING_PUNCT)

    # Case 2: emphasis delimiter opened earlier in the same paragraph (e.g. **Faster with fact:k**).
    para_start = text.rfind("\n\n", 0, h_start)
    para_prefix = text[para_start + 2 if para_start != -1 else 0 : h_start]
    # Track net unclosed delimiter runs of `ech` in para_prefix.
    open_stack: list[int] = []
    i = 0
    n = len(para_prefix)
    while i < n:
        if para_prefix[i] == ech:
            j = i
            while j < n and para_prefix[j] == ech:
                j += 1
            run = j - i
            prev_ch = para_prefix[i - 1] if i > 0 else " "
            next_ch = para_prefix[j] if j < n else " "
            left_flank = not next_ch.isspace() and (
                ech == "*" or prev_ch.isspace() or prev_ch in "([{\"'/"
            )
            right_flank = not prev_ch.isspace() and (
                ech == "*" or next_ch.isspace() or next_ch in ")]}\"'.,;:!?"
            )
            if right_flank and open_stack and open_stack[-1] == run:
                open_stack.pop()
            elif left_flank and run <= 3:
                open_stack.append(run)
            i = j
            continue
        i += 1
    if open_stack:
        strip_n = min(open_stack[-1], trail_len)
        return token[:-strip_n].rstrip(_HANDLE_TRAILING_PUNCT)
    return token


def _sanitize_handle_text(token: str) -> str:
    """Redact secret-bearing or absolute-path handles in claim output (§3.8)."""
    if ":" not in token:
        return token
    prefix, value = token.split(":", 1)
    if has_surrogate(value) or looks_unsafe_text(value):
        return f"{prefix}:<redacted>"
    return token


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


# Set for example inside a git hook; they would send a query to another repository.
_GIT_REPO_VARS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
        "GIT_PREFIX",
    }
)


def _run_git(git_bin: str, base_dir: Path, args: Sequence[str], *, text: bool = True) -> Any:
    try:
        return subprocess.run(
            [git_bin, "-C", str(base_dir), *args],
            env={k: v for k, v in os.environ.items() if k not in _GIT_REPO_VARS},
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


def _git_is_tracked(git_bin: str, target: Path) -> bool:
    # Git also lists the files below a name that is a directory in the index, so compare.
    args = ["--literal-pathspecs", "ls-files", "-z", "--", target.name]
    proc = _run_git(git_bin, target.parent, args, text=False)
    return proc.returncode == 0 and os.fsencode(target.name) in proc.stdout.split(b"\0")


def _is_repo_root(repo_dir: Path) -> bool:
    """Ask git, because it ignores an empty ``.git`` and uses the repository around it."""
    if not (repo_dir / ".git").exists():
        return False
    proc = _run_git(_require_git(), repo_dir, ["rev-parse", "--show-toplevel"])
    top = proc.stdout.rstrip("\n")
    return proc.returncode == 0 and bool(top) and os.path.samefile(top, repo_dir)


class EvidenceContext:
    """Pre-validated, indexed evidence context shared by ``check_claims`` and ``distill``."""

    def __init__(
        self,
        *,
        facts: list[dict[str, Any]],
        records: Records,
        base_dir: Path | None,
        runs: Collection[str] | None,
        fact_dirs: Sequence[tuple[dict[str, Any], Path]],
        repo_dir: Path | None = None,
    ) -> None:
        if repo_dir is not None and not _is_repo_root(repo_dir):
            raise ClaimsInputError("--repo: expected the root directory of a git repository")
        self.facts = facts
        self.records = records
        self.base_dir = base_dir
        self._repo_dir = repo_dir
        self.runs = frozenset(runs) if runs is not None else frozenset()

        fact_keys: set[str] = set()
        for sheet in facts:
            fact_keys.update(sheet["facts"].keys())
        self.fact_keys = frozenset(fact_keys)
        self.fact_figures: tuple[tuple[frozenset[str], Path], ...] = tuple(
            (frozenset(sheet["figures"]), fdir) for sheet, fdir in fact_dirs
        )

        pr_numbers: set[int] = set()
        issue_numbers: set[int] = set()
        adrs_by_upper: dict[str, str] = {}
        if records is not None:
            for item in (*records.get("tasks", []), *records.get("decisions", [])):
                pr = item.get("pr")
                if isinstance(pr, dict) and _is_int(pr.get("number")):
                    pr_numbers.add(pr["number"])
            pr_numbers.update(pull["number"] for pull in records.get("pulls", []))
            for section in ("milestones", "tasks", "explorations", "decisions"):
                for item in records.get(section, []):
                    if _is_int(item.get("issue")):
                        issue_numbers.add(item["issue"])
            for dec in records.get("decisions", []):
                adr = dec.get("adr")
                if isinstance(adr, str):
                    adrs_by_upper.setdefault(adr.upper(), adr)
        self.pr_numbers = frozenset(pr_numbers)
        self.issue_numbers = frozenset(issue_numbers)
        self.adrs_by_upper = adrs_by_upper

        self._commit_cache: dict[str, bool] = {}
        self._git_file_lines_cache: dict[tuple[str, str], int | None] = {}
        self._disk_file_cache: dict[tuple[Path | None, str], tuple[Path, str] | None] = {}
        self._disk_lines_cache: dict[Path, int | None] = {}
        self._untracked_cache: dict[Path, bool] = {}

    @classmethod
    def from_inputs(
        cls,
        facts: Facts,
        records: Records = None,
        *,
        base_dir: Path | None = None,
        runs: Collection[str] | None = None,
        fact_dirs: FactDirs = (),
        repo_dir: Path | None = None,
    ) -> EvidenceContext:
        """Validate ``facts``, ``records``, and ``fact_dirs`` once and build lookup indexes."""
        validated_by_id: dict[int, dict[str, Any]] = {}
        validated_facts: list[dict[str, Any]] = []
        for sheet in facts:
            v = validate_fact_sheet(sheet)
            validated_by_id[id(sheet)] = v
            validated_facts.append(v)
        validated_records = validate_records(records) if records is not None else None
        validated_fact_dirs: list[tuple[dict[str, Any], Path]] = []
        for sheet, fdir in fact_dirs:
            v = validated_by_id.get(id(sheet))
            if v is None:
                v = validate_fact_sheet(sheet)
                validated_by_id[id(sheet)] = v
            validated_fact_dirs.append((v, fdir))
        return cls(
            facts=validated_facts,
            records=validated_records,
            base_dir=base_dir,
            runs=runs,
            fact_dirs=validated_fact_dirs,
            repo_dir=repo_dir,
        )

    @cached_property
    def git_dir(self) -> Path | None:
        """The only repository that ``commit:`` and commit-cited ``file:`` handles read."""
        if self._repo_dir is not None:
            return self._repo_dir
        base = self.base_dir
        return base if base is not None and _is_repo_root(base) else None

    def _commit_exists(self, sha: str) -> bool:
        if sha in self._commit_cache:
            return self._commit_cache[sha]
        git_bin = _require_git()
        if not _COMMIT_SHA_RE.fullmatch(sha) or self.git_dir is None:
            ok = False
        else:
            ok = _git_commit_exists(git_bin, self.git_dir, sha)
        self._commit_cache[sha] = ok
        return ok

    def _git_lines(self, sha: str, rel_posix: str) -> int | None:
        key = (sha, rel_posix)
        if key in self._git_file_lines_cache:
            return self._git_file_lines_cache[key]
        assert self.git_dir is not None
        total = _git_file_lines(_require_git(), self.git_dir, sha, rel_posix)
        self._git_file_lines_cache[key] = total
        return total

    def _contained_file(self, base_dir: Path | None, raw_rel: str) -> tuple[Path, str] | None:
        key = (base_dir, raw_rel)
        if key in self._disk_file_cache:
            return self._disk_file_cache[key]
        res = _resolve_contained_file(base_dir, raw_rel)
        self._disk_file_cache[key] = res
        return res

    def _is_untracked(self, target: Path) -> bool:
        """Return ``True`` for a file inside a git repository that git does not track."""
        if target not in self._untracked_cache:
            self._untracked_cache[target] = ".git" in target.parts or (
                any((parent / ".git").exists() for parent in target.parents)
                and not _git_is_tracked(_require_git(), target)
            )
        return self._untracked_cache[target]

    def _disk_lines(self, target: Path) -> int | None:
        if target in self._disk_lines_cache:
            return self._disk_lines_cache[target]
        try:
            total: int | None = len(target.read_bytes().splitlines())
        except OSError:
            total = None
        self._disk_lines_cache[target] = total
        return total

    def resolve_handle(
        self,
        handle: str,
        *,
        cited_commits: Sequence[str] | None = None,
    ) -> str | None:
        """Resolve one evidence handle; ``file:`` with ``cited_commits`` is order-independent."""
        if ":" not in handle:
            return None
        prefix, value = handle.split(":", 1)
        if not value:
            return None

        if prefix == "fact":
            if not is_valid_fact_key(value):
                return None
            return f"fact:{value}" if value in self.fact_keys else None

        if prefix == "pr":
            if self.records is None or not value.isascii() or not value.isdigit() or len(value) > 9:
                return None
            pr_num = int(value)
            return f"records:pr:{pr_num}" if pr_num in self.pr_numbers else None

        if prefix == "issue":
            if self.records is None or not value.isascii() or not value.isdigit() or len(value) > 9:
                return None
            issue_num = int(value)
            return f"records:issue:{issue_num}" if issue_num in self.issue_numbers else None

        if prefix == "adr":
            if self.records is None or not value.isascii() or not value.isdigit() or len(value) > 9:
                return None
            adr = self.adrs_by_upper.get(f"ADR-{value}".upper())
            return f"records:adr:{adr}" if adr is not None else None

        if prefix == "fig":
            resolved = self._contained_file(self.base_dir, value)
            if resolved is not None:
                return f"fig:{resolved[1]}"
            for figs, fdir in self.fact_figures:
                if value in figs:
                    alt = self._contained_file(fdir, value)
                    if alt is not None:
                        return f"fig:{alt[1]}"
            return None

        if prefix == "file":
            line_num: int | None = None
            rel_str = value
            m = _FILE_LINE_RE.match(value)
            if m is not None:
                raw_line = m.group("line")
                if not raw_line.isascii() or len(raw_line) > 9:
                    return None
                rel_str = m.group("path")
                line_num = int(raw_line)
                if line_num < 1:
                    return None
            if cited_commits is not None:
                if self.git_dir is None:
                    return None
                rel = _validate_rel_path(rel_str)
                if rel is None:
                    return None
                rel_posix = rel.as_posix()
                suffix = f":{line_num}" if line_num is not None else ""
                for raw_sha in sorted({c.removeprefix("commit:") for c in cited_commits}):
                    if not self._commit_exists(raw_sha):
                        continue
                    total = self._git_lines(raw_sha, rel_posix)
                    if total is not None and (line_num is None or line_num <= total):
                        return f"file:{rel_posix}{suffix}"
                return None
            resolved = self._contained_file(self.base_dir, rel_str)
            if resolved is None or self._is_untracked(resolved[0]):
                return None
            target, norm_rel = resolved
            if line_num is not None:
                total = self._disk_lines(target)
                if total is None or line_num > total:
                    return None
                return f"file:{norm_rel}:{line_num}"
            return f"file:{norm_rel}"

        if prefix == "commit":
            return f"git:{value}" if self._commit_exists(value) else None

        if prefix == "run":
            return f"run:{value}" if value in self.runs else None

        return None


def resolve_handle(
    handle: str,
    facts: Facts,
    records: Records = None,
    *,
    base_dir: Path | None = None,
    runs: Collection[str] | None = None,
    fact_dirs: FactDirs = (),
    repo_dir: Path | None = None,
    cited_commit: str | None = None,
) -> str | None:
    """Resolve an evidence handle against loaded facts, task records, and referenced files."""
    ctx = EvidenceContext.from_inputs(
        facts, records, base_dir=base_dir, runs=runs, fact_dirs=fact_dirs, repo_dir=repo_dir
    )
    commits = [cited_commit.removeprefix("commit:")] if cited_commit is not None else None
    return ctx.resolve_handle(handle, cited_commits=commits)


def _round_sig_figs_half_even(value: Decimal, sig_figs: int) -> tuple[int, int, int] | None:
    """Round nonzero finite ``value`` to ``sig_figs`` significant digits under ROUND_HALF_EVEN.

    Returns canonical ``(sign, mantissa, exponent)`` with ``mantissa > 0`` and no trailing zeros,
    independent of Decimal ``Emax``/``Emin`` context bounds.
    """
    tup = value.as_tuple()
    if not isinstance(tup.exponent, int):
        return None
    digits = tup.digits
    first_nz = 0
    while first_nz < len(digits) and digits[first_nz] == 0:
        first_nz += 1
    if first_nz == len(digits):
        return None
    sig = digits[first_nz:]
    exp = tup.exponent
    if len(sig) > sig_figs:
        drop = len(sig) - sig_figs
        kept = 0
        for d in sig[:sig_figs]:
            kept = kept * 10 + d
        rem_first = sig[sig_figs]
        rem_rest_nonzero = any(d != 0 for d in sig[sig_figs + 1 :])
        if rem_first > 5 or (rem_first == 5 and (rem_rest_nonzero or (kept % 2 == 1))):
            kept += 1
        exp += drop
    else:
        kept = 0
        for d in sig:
            kept = kept * 10 + d
    while kept % 10 == 0:
        kept //= 10
        exp += 1
    return tup.sign, kept, exp


def _canonical_nonzero_parts(value: Decimal) -> tuple[int, int, int] | None:
    tup = value.as_tuple()
    if not isinstance(tup.exponent, int):
        return None
    mantissa = 0
    for d in tup.digits:
        mantissa = mantissa * 10 + d
    if mantissa == 0:
        return None
    exp = tup.exponent
    while mantissa % 10 == 0:
        mantissa //= 10
        exp += 1
    return tup.sign, mantissa, exp


def _matches_decimal(
    target: Decimal,
    sig_figs: int,
    zero_exp: int | None,
    candidate: Decimal,
) -> bool:
    """Return ``True`` when ``candidate`` rounds to ``target`` under ``ROUND_HALF_EVEN``."""
    try:
        if target == 0:
            if zero_exp is None:
                return candidate == 0
            # Under ROUND_HALF_EVEN, 0 is even so candidate rounds to 0 at quantum 10**zero_exp
            # iff |candidate| <= 0.5 * 10**zero_exp == 5 * 10**(zero_exp - 1).
            mag_m, mag_e = exact_mag_parts(candidate)
            return cmp_sci(mag_m, mag_e, 5, zero_exp - 1) <= 0
        if candidate == 0:
            return False
        target_parts = _canonical_nonzero_parts(target)
        if target_parts is None:
            return False
        return _round_sig_figs_half_even(candidate, sig_figs) == target_parts
    except (ArithmeticError, ValueError):
        return False


def _parse_number_spec(core: str, sign: str) -> tuple[Decimal, int, int | None] | None:
    norm_sign = "-" if sign == "\u2212" else sign
    stripped_core = core.replace(",", "")
    cleaned = f"{norm_sign}{stripped_core}"
    try:
        target = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    if target == 0:
        if "." not in stripped_core and "e" not in stripped_core and "E" not in stripped_core:
            return target, 1, None
        exp = target.as_tuple().exponent
        if not isinstance(exp, int):
            return None
        return target, 1, exp
    mantissa = re.split(r"[eE]", stripped_core, maxsplit=1)[0]
    digits = mantissa.replace(".", "").lstrip("0")
    return target, max(1, len(digits)), None


def _collect_numeric_sources(facts: Facts, records: Records) -> list[tuple[Decimal, str]]:
    sources: list[tuple[Decimal, str]] = []
    for sheet in facts:
        for key in sorted(sheet["facts"]):
            val = sheet["facts"][key]
            if is_finite_number(val):
                if isinstance(val, Decimal):
                    dec = val
                elif isinstance(val, int):
                    dec = Decimal(val)
                else:
                    dec = Decimal(str(val))
                sources.append((dec, f"fact:{key}"))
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
    target, sig_figs, zero_exp = spec
    is_percent = suffix == "%"
    ratio_target: Decimal | None = None
    ratio_zero_exp: int | None = None
    if is_percent:
        tup = target.as_tuple()
        if isinstance(tup.exponent, int):
            try:
                ratio_target = Decimal((tup.sign, tup.digits, tup.exponent - 2))
                ratio_zero_exp = zero_exp - 2 if zero_exp is not None else None
            except (ArithmeticError, ValueError):
                ratio_target = None
    for cand, src in numeric_sources:
        if _matches_decimal(target, sig_figs, zero_exp, cand):
            return src
        if ratio_target is not None and _matches_decimal(
            ratio_target, sig_figs, ratio_zero_exp, cand
        ):
            return src
    return None


def _next_nonspace_char(
    original_lines: list[str], lines: list[str], line_idx: int, col: int
) -> str | None:
    for idx in range(line_idx, len(lines)):
        if idx > line_idx and not original_lines[idx].strip():
            return None
        line = lines[idx]
        start = col if idx == line_idx else 0
        for ch in line[start:]:
            if ch not in " \t":
                return ch
        if idx > line_idx:
            orig_ch = next((c for c in original_lines[idx] if c not in " \t"), None)
            if orig_ch is not None:
                return orig_ch
    return None


def _build_sentence_map(
    original_lines: list[str],
    masked_for_sentences: str,
    code_lines: set[int],
    comment_only_lines: set[int],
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
            or lineno in code_lines
            or lineno in comment_only_lines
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
            while k < line_len and masked[k] in ")]}\"'*_~":
                k += 1
            next_ch = masked[k] if k < line_len else "\n"
            if next_ch not in (" ", "\t", "\n"):
                continue
            if ch == ".":
                window = masked[max(0, j - 8) : j]
                if _ALWAYS_ABBREV_RE.search(window):
                    continue
                if _ENDABLE_ABBREV_RE.search(window):
                    nxt = _next_nonspace_char(original_lines, lines, idx, k)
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
    repo_dir: Path | None = None,
    _context: EvidenceContext | None = None,
) -> dict[str, Any]:
    """Check numeric, handle, and comparison claims in ``draft_text``."""
    ctx = (
        _context
        if _context is not None
        else EvidenceContext.from_inputs(
            facts, records, base_dir=base_dir, runs=runs, fact_dirs=fact_dirs, repo_dir=repo_dir
        )
    )

    normalized = draft_text.replace("\r\n", "\n").replace("\r", "\n")
    starts = _line_starts(normalized)
    original_lines = normalized.split("\n")

    no_code_blocks, code_lines = _mask_code_blocks(normalized)
    plain, comment_only_lines = _mask_comments_and_inline_code(no_code_blocks, starts, code_lines)
    no_urls = _mask_urls(plain)

    # Extract handles first and mask them before scanning numbers and comparison words.
    raw_handles: list[tuple[int, int, int, str]] = []
    after_handles_buf = list(no_urls)
    for m in _HANDLE_RE.finditer(no_urls):
        h_start = m.start("handle")
        token = _strip_handle_emphasis(no_urls, h_start, m.group("handle"))
        if ":" not in token or token.endswith(":"):
            continue
        end = h_start + len(token)
        raw_handles.append((h_start, end, _offset_to_line(h_start, starts), token))
        _blank_span(after_handles_buf, h_start, end)
    after_handles = "".join(after_handles_buf)

    # Mask list-marker ordinals, dates, and versions before scanning numbers.
    no_ordinals = _mask_list_ordinals(original_lines, after_handles, code_lines)
    for_numbers = _mask_contextual_years(_mask_regex(no_ordinals, (*_DATE_RES, *_VERSION_RES)))

    # Build sentence map using text where handles, dates, versions, and numbers are masked.
    sent_mask_buf = list(for_numbers)
    for m in _NUMBER_RE.finditer(for_numbers):
        _blank_span(sent_mask_buf, m.start(), m.end())
    sent_ids = _build_sentence_map(
        original_lines, "".join(sent_mask_buf), code_lines, comment_only_lines
    )

    # Resolve commit handles first and record every cited commit per sentence (order-independent).
    cited_commits_by_sent: dict[int, list[str]] = {}
    handle_claims: list[_ClaimSpan] = []
    for start, end, line, token in raw_handles:
        if token.startswith("commit:"):
            src = ctx.resolve_handle(token)
            cited_commits_by_sent.setdefault(sent_ids[start], []).append(token.split(":", 1)[1])
            shown = _sanitize_handle_text(token)
            handle_claims.append(
                _ClaimSpan(start, end, line, shown, "handle", src is not None, src)
            )

    for start, end, line, token in raw_handles:
        if token.startswith("commit:"):
            continue
        cited_commits = (
            cited_commits_by_sent.get(sent_ids[start]) if token.startswith("file:") else None
        )
        src = ctx.resolve_handle(token, cited_commits=cited_commits)
        shown = _sanitize_handle_text(token)
        handle_claims.append(_ClaimSpan(start, end, line, shown, "handle", src is not None, src))

    # Extract and resolve numbers.
    numeric_sources = _collect_numeric_sources(ctx.facts, ctx.records)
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
