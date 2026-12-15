"""Deterministic candidate distillation and routing."""

from __future__ import annotations

import functools
import json
import math
import re
from collections import Counter
from collections.abc import Collection, Sequence
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from refinery.claims import (
    ClaimsInputError,
    FactDirs,
    Facts,
    Records,
    resolve_handle,
    validate_fact_sheet,
    validate_records,
)

CANDIDATES_SCHEMA = "refinery.candidates/1"
ROUTING_SCHEMA = "refinery.routing/1"
MAX_MAIN_POINTS = 5
MAX_APPENDIX_POINTS = 3

_DOC_KEYS = frozenset({"schema", "candidates"})
_CANDIDATE_KEYS = frozenset({"id", "text", "affects", "changes_decision", "effect_key", "evidence"})
_DECISION_VALUES = frozenset({"yes", "no", "unclear"})
_KNOWN_HANDLE_PREFIXES = frozenset({"pr", "issue", "commit", "file", "run", "fact", "fig", "adr"})

_SAFE_CANDIDATE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_SAFE_FACT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,127}\Z")
_SAFE_RUN_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\Z")
_SAFE_REL_PATH_RE = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\Z")
_SAFE_FILE_HANDLE_RE = re.compile(
    r"^(?P<path>[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)(?::[0-9]{1,9})?\Z"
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
_PRIVATE_PATH_RE = re.compile(r"(?:/Users/|/home/|C:\\Users\\|://|@)", re.IGNORECASE)


class DistillInputError(ValueError):
    """Raised when a candidates document or routing input is invalid."""


def _safe_os_error(exc: OSError) -> str:
    return exc.strerror or type(exc).__name__


def _safe_label(path: Path) -> str:
    return path.name or "input"


def _has_surrogate(text: str) -> bool:
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in text)


def _has_control_or_space(text: str) -> bool:
    return any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)


def _is_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, Decimal):
        return value.is_finite()
    return False


def _exact_mag_parts(value: int | float | Decimal) -> tuple[int, int]:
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


def _cmp_sci(m1: int, e1: int, m2: int, e2: int) -> int:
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
    return -_cmp_sci(m2, e2, m1, e1)


@functools.total_ordering
class _DescRatio:
    """Exact non-negative rational value ordered descending (larger ratio sorts first)."""

    __slots__ = ("num_m", "num_e", "den_m", "den_e")

    def __init__(self, num_m: int, num_e: int, den_m: int = 1, den_e: int = 0) -> None:
        self.num_m = num_m
        self.num_e = num_e
        self.den_m = den_m
        self.den_e = den_e

    def _cmp_value(self, other: _DescRatio) -> int:
        return _cmp_sci(
            self.num_m * other.den_m,
            self.num_e + other.den_e,
            other.num_m * self.den_m,
            other.num_e + self.den_e,
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _DescRatio):
            return NotImplemented
        return self._cmp_value(other) == 0

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, _DescRatio):
            return NotImplemented
        return self._cmp_value(other) > 0


_ZERO_RATIO = _DescRatio(0, 0, 1, 0)


def _exact_value_key(value: Any) -> tuple[Any, ...]:
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, str):
        return ("str", value)
    if _is_number(value):
        mag_m, mag_e = _exact_mag_parts(value)
        if mag_m == 0:
            return ("num", 0, 0, 0)
        sign = -1 if value < 0 else 1
        return ("num", sign, mag_m, mag_e)
    return ("other", value)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise DistillInputError(f"duplicate JSON key: {key!r}")
        out[key] = val
    return out


def _reject_non_finite(token: str) -> Any:
    raise DistillInputError(f"non-finite JSON constant: {token!r}")


def _parse_exact_decimal(token: str) -> Decimal:
    try:
        val = Decimal(token)
    except (InvalidOperation, ValueError) as exc:
        raise DistillInputError(f"invalid JSON number: {token!r}") from exc
    if not val.is_finite():
        raise DistillInputError(f"non-finite JSON number: {token!r}")
    return val


def _shannon_entropy(token: str) -> float:
    counts = Counter(token)
    total = len(token)
    return -sum((count / total) * math.log2(count / total) for count in counts.values())


def _looks_unsafe_text(value: str) -> bool:
    if (
        _PRIVATE_PATH_RE.search(value)
        or ".." in value
        or "\\" in value
        or _has_control_or_space(value)
    ):
        return True
    if any(rx.search(value) for rx in _SECRET_RES):
        return True
    return any(_shannon_entropy(m.group(0)) > 4.0 for m in _HIGH_ENTROPY_TOKEN_RE.finditer(value))


def _check_no_surrogates_in_fact_sheet(sheet: Any, *, label: str) -> None:
    if not isinstance(sheet, dict):
        return
    for key in ("schema", "id", "project", "created", "source"):
        val = sheet.get(key)
        if isinstance(val, str) and _has_surrogate(val):
            raise ClaimsInputError(f"{label}.{key}: unpaired Unicode surrogate is not allowed")
    facts = sheet.get("facts")
    if isinstance(facts, dict):
        for k, v in facts.items():
            if isinstance(k, str) and _has_surrogate(k):
                raise ClaimsInputError(
                    f"{label}.facts: unpaired Unicode surrogate in key is not allowed"
                )
            if isinstance(v, str) and _has_surrogate(v):
                raise ClaimsInputError(
                    f"{label}.facts[{k!r}]: unpaired Unicode surrogate is not allowed"
                )
    noise = sheet.get("noise")
    if isinstance(noise, dict):
        for k in noise:
            if isinstance(k, str) and _has_surrogate(k):
                raise ClaimsInputError(
                    f"{label}.noise: unpaired Unicode surrogate in key is not allowed"
                )
    figures = sheet.get("figures")
    if isinstance(figures, list):
        for idx, fig in enumerate(figures):
            if isinstance(fig, str) and _has_surrogate(fig):
                raise ClaimsInputError(
                    f"{label}.figures[{idx}]: unpaired Unicode surrogate is not allowed"
                )


def _normalize_sheet_for_claims(sheet: Any, *, label: str = "fact sheet") -> dict[str, Any]:
    """Validate a fact sheet allowing exact ``Decimal`` numbers and return a claims-safe view."""
    if not isinstance(sheet, dict):
        return validate_fact_sheet(sheet, label=label)
    _check_no_surrogates_in_fact_sheet(sheet, label=label)

    normalized = dict(sheet)
    raw_facts = sheet.get("facts")
    if isinstance(raw_facts, dict):
        norm_facts: dict[str, Any] = {}
        for k, v in raw_facts.items():
            if isinstance(v, Decimal):
                if not v.is_finite():
                    raise ClaimsInputError(
                        f"{label}.facts[{k!r}]: expected finite number, string, or bool"
                    )
                norm_facts[k] = 0.0 if v == 0 else (1.0 if v > 0 else -1.0)
            else:
                norm_facts[k] = v
        normalized["facts"] = norm_facts

    raw_noise = sheet.get("noise")
    if isinstance(raw_noise, dict):
        norm_noise: dict[str, Any] = {}
        for k, v in raw_noise.items():
            if isinstance(v, Decimal):
                if not v.is_finite():
                    raise ClaimsInputError(
                        f"{label}.noise[{k!r}]: expected non-negative finite number or null"
                    )
                norm_noise[k] = 0.0 if v == 0 else (1.0 if v > 0 else -1.0)
            else:
                norm_noise[k] = v
        normalized["noise"] = norm_noise

    validate_fact_sheet(normalized, label=label)
    return normalized


def load_fact_sheet_exact(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.facts/1`` JSON document preserving exact decimal digits."""
    label = _safe_label(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ClaimsInputError(f"cannot read {label}: {_safe_os_error(exc)}") from exc
    except UnicodeDecodeError as exc:
        raise ClaimsInputError(f"cannot read {label}: invalid UTF-8 ({exc.reason})") from exc
    try:
        doc = json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
            parse_float=_parse_exact_decimal,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ClaimsInputError(f"invalid JSON in {label}: {exc}") from exc
    _normalize_sheet_for_claims(doc, label=label)
    return doc


def load_records_safe(path: Path) -> dict[str, Any]:
    """Load and validate ``refinery.records/1`` without exposing absolute paths on I/O errors."""
    label = _safe_label(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ClaimsInputError(f"cannot read {label}: {_safe_os_error(exc)}") from exc
    except UnicodeDecodeError as exc:
        raise ClaimsInputError(f"cannot read {label}: invalid UTF-8 ({exc.reason})") from exc
    try:
        doc = json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ClaimsInputError(f"invalid JSON in {label}: {exc}") from exc
    return validate_records(doc, label=label)


def validate_candidates(doc: Any, *, label: str = "candidates") -> dict[str, Any]:
    """Validate an in-memory ``refinery.candidates/1`` document."""
    if not isinstance(doc, dict):
        raise DistillInputError(f"{label}: expected a JSON object")
    missing = sorted(_DOC_KEYS - set(doc))
    if missing:
        raise DistillInputError(f"{label}: missing required key(s): {', '.join(missing)}")
    unknown = sorted(set(doc) - _DOC_KEYS)
    if unknown:
        raise DistillInputError(f"{label}: unknown key(s): {', '.join(unknown)}")
    if doc["schema"] != CANDIDATES_SCHEMA:
        raise DistillInputError(
            f"{label}: expected schema {CANDIDATES_SCHEMA!r}, got {doc['schema']!r}"
        )

    candidates = doc["candidates"]
    if not isinstance(candidates, list):
        raise DistillInputError(f"{label}.candidates: expected a list")

    seen_ids: set[str] = set()
    for idx, cand in enumerate(candidates):
        prefix = f"{label}.candidates[{idx}]"
        if not isinstance(cand, dict):
            raise DistillInputError(f"{prefix}: expected a JSON object")
        c_missing = sorted(_CANDIDATE_KEYS - set(cand))
        if c_missing:
            raise DistillInputError(f"{prefix}: missing required key(s): {', '.join(c_missing)}")
        c_unknown = sorted(set(cand) - _CANDIDATE_KEYS)
        if c_unknown:
            raise DistillInputError(f"{prefix}: unknown key(s): {', '.join(c_unknown)}")

        cid = cand["id"]
        if (
            not isinstance(cid, str)
            or not _SAFE_CANDIDATE_ID_RE.fullmatch(cid)
            or _looks_unsafe_text(cid)
        ):
            raise DistillInputError(
                f"{prefix}.id: expected a safe identifier matching "
                "[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
            )
        if cid in seen_ids:
            raise DistillInputError(f"{prefix}.id: duplicate candidate id {cid!r}")
        seen_ids.add(cid)

        text = cand["text"]
        if not isinstance(text, str) or not text.strip() or _has_surrogate(text):
            raise DistillInputError(f"{prefix}.text: expected a non-empty UTF-8 string")

        affects = cand["affects"]
        if not isinstance(affects, list) or any(
            not isinstance(item, str) or not item.strip() or _has_surrogate(item)
            for item in affects
        ):
            raise DistillInputError(f"{prefix}.affects: expected a list of non-empty UTF-8 strings")

        changes = cand["changes_decision"]
        if not isinstance(changes, str) or changes not in _DECISION_VALUES:
            raise DistillInputError(
                f"{prefix}.changes_decision: expected 'yes', 'no', or 'unclear', got {changes!r}"
            )

        effect_key = cand["effect_key"]
        if effect_key is not None and (
            not isinstance(effect_key, str)
            or not effect_key
            or any(ch.isspace() for ch in effect_key)
            or _has_surrogate(effect_key)
        ):
            raise DistillInputError(
                f"{prefix}.effect_key: expected null or a non-empty key without whitespace"
            )

        evidence = cand["evidence"]
        if not isinstance(evidence, list) or any(
            not isinstance(item, str) or not item.strip() or _has_surrogate(item)
            for item in evidence
        ):
            raise DistillInputError(
                f"{prefix}.evidence: expected a list of non-empty UTF-8 strings"
            )

    return doc


def load_candidates(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.candidates/1`` JSON document."""
    label = _safe_label(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise DistillInputError(f"cannot read {label}: {_safe_os_error(exc)}") from exc
    except UnicodeDecodeError as exc:
        raise DistillInputError(f"cannot read {label}: invalid UTF-8 ({exc.reason})") from exc
    try:
        doc = json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise DistillInputError(f"invalid JSON in {label}: {exc}") from exc
    return validate_candidates(doc, label=label)


def _merge_facts(
    facts: Facts,
) -> dict[str, tuple[Any, int | float | Decimal | None]]:
    """Merge fact sheets and reject conflicting duplicate keys across sheets."""
    merged: dict[str, tuple[Any, int | float | Decimal | None]] = {}
    fingerprints: dict[str, tuple[tuple[Any, ...], tuple[Any, ...] | None]] = {}
    for sheet in facts:
        noise_map = sheet["noise"]
        for key, val in sheet["facts"].items():
            raw_noise = noise_map.get(key)
            fp = (
                _exact_value_key(val),
                None if raw_noise is None else _exact_value_key(raw_noise),
            )
            if key in fingerprints:
                if fingerprints[key] != fp:
                    raise DistillInputError(
                        f"conflicting duplicate fact key across fact sheets: {key!r}"
                    )
                continue
            fingerprints[key] = fp
            merged[key] = (val, raw_noise)
    return merged


def _evaluate_effect(
    effect_key: str | None,
    merged_facts: dict[str, tuple[Any, int | float | Decimal | None]],
) -> tuple[bool, int, _DescRatio]:
    """Return ``(passes_main, tier, desc_ratio)`` for deterministic effect-to-noise ranking."""
    if effect_key is None:
        return True, 4, _ZERO_RATIO
    entry = merged_facts.get(effect_key)
    if entry is None:
        return False, 5, _ZERO_RATIO
    raw_val, raw_noise = entry
    if not _is_number(raw_val):
        return False, 5, _ZERO_RATIO
    mag_m, mag_e = _exact_mag_parts(raw_val)
    if mag_m == 0:
        return False, 5, _ZERO_RATIO
    if raw_noise is None:
        return True, 3, _DescRatio(mag_m, mag_e, 1, 0)
    noise_m, noise_e = _exact_mag_parts(raw_noise)
    if noise_m == 0:
        return True, 1, _DescRatio(mag_m, mag_e, 1, 0)
    passes_main = _cmp_sci(mag_m, mag_e, noise_m, noise_e) > 0
    return passes_main, 2, _DescRatio(mag_m, mag_e, noise_m, noise_e)


def _is_well_formed_handle(handle: str) -> bool:
    """Guard handle syntax before calling ``claims.resolve_handle``."""
    if ":" not in handle or _has_surrogate(handle) or _has_control_or_space(handle):
        return False
    prefix, value = handle.split(":", 1)
    if not value or prefix not in _KNOWN_HANDLE_PREFIXES:
        return False
    if prefix in ("pr", "issue", "adr"):
        return value.isascii() and value.isdigit() and len(value) <= 9
    if prefix == "commit":
        return (
            value.isascii()
            and 4 <= len(value) <= 40
            and all(ch in "0123456789abcdefABCDEF" for ch in value)
        )
    if prefix in ("fact", "run"):
        return True
    if prefix == "file" and ":" in value:
        rel, line_part = value.rsplit(":", 1)
        if line_part.isdigit() and not line_part.isascii():
            return False
        if line_part.isascii() and line_part.isdigit():
            if len(line_part) > 9:
                return False
            value = rel
    return bool(value) and "\\" not in value and not value.startswith(("/", "~"))


def _sanitize_unresolved_handle(handle: str) -> str:
    """Redact unsafe evidence handles deterministically so drop reasons satisfy design §3.8."""
    if ":" not in handle:
        return "<redacted>"
    prefix, value = handle.split(":", 1)
    if prefix not in _KNOWN_HANDLE_PREFIXES:
        return "<redacted>"
    if not value or _looks_unsafe_text(value):
        return f"{prefix}:<redacted>"
    if prefix in ("pr", "issue", "adr"):
        if value.isascii() and value.isdigit() and len(value) <= 9:
            return handle
        return f"{prefix}:<redacted>"
    if prefix == "commit":
        if (
            value.isascii()
            and 4 <= len(value) <= 40
            and all(ch in "0123456789abcdefABCDEF" for ch in value)
        ):
            return handle
        return f"{prefix}:<redacted>"
    if prefix == "fact":
        if _SAFE_FACT_RE.fullmatch(value) and "//" not in value:
            return handle
        return f"{prefix}:<redacted>"
    if prefix == "run":
        if _SAFE_RUN_RE.fullmatch(value):
            return handle
        return f"{prefix}:<redacted>"
    if prefix == "fig":
        if _SAFE_REL_PATH_RE.fullmatch(value) and ".." not in value.split("/"):
            return handle
        return f"{prefix}:<redacted>"
    m = _SAFE_FILE_HANDLE_RE.fullmatch(value)
    if m is not None and ".." not in m.group("path").split("/"):
        return handle
    return f"{prefix}:<redacted>"


def _unresolved_handles(
    evidence: Sequence[str],
    claims_facts: Facts,
    records: Records,
    *,
    base_dir: Path | None,
    runs: Collection[str] | None,
    fact_dirs: FactDirs,
    resolve_cache: dict[tuple[str, str | None], bool],
) -> list[str]:
    def _resolves(handle: str, commit_arg: str | None = None) -> bool:
        key = (handle, commit_arg)
        cached = resolve_cache.get(key)
        if cached is not None:
            return cached
        ok = (
            resolve_handle(
                handle,
                claims_facts,
                records,
                base_dir=base_dir,
                runs=runs,
                fact_dirs=fact_dirs,
                cited_commit=commit_arg,
            )
            is not None
        )
        resolve_cache[key] = ok
        return ok

    cited_commits = [h for h in evidence if h.startswith("commit:")]
    well_formed_commits = sorted({h for h in cited_commits if _is_well_formed_handle(h)})
    unresolved: list[str] = []
    for handle in evidence:
        if not _is_well_formed_handle(handle):
            unresolved.append(_sanitize_unresolved_handle(handle))
            continue
        if handle.startswith("file:") and cited_commits:
            if not well_formed_commits or not any(
                _resolves(handle, commit_h) for commit_h in well_formed_commits
            ):
                unresolved.append(_sanitize_unresolved_handle(handle))
            continue
        if not _resolves(handle, None):
            unresolved.append(_sanitize_unresolved_handle(handle))
    return unresolved


def distill_candidates(
    candidates_doc: dict[str, Any],
    facts: Facts,
    records: Records = None,
    *,
    base_dir: Path | None = None,
    runs: Collection[str] | None = None,
    fact_dirs: FactDirs = (),
) -> dict[str, Any]:
    """Route candidate points into ``main``, ``appendix``, and ``dropped`` lists."""
    validated_doc = validate_candidates(candidates_doc)
    claims_facts = [_normalize_sheet_for_claims(sheet) for sheet in facts]
    validated_records = validate_records(records) if records is not None else None
    claims_fact_dirs = [(_normalize_sheet_for_claims(sheet), fdir) for sheet, fdir in fact_dirs]
    merged_facts = _merge_facts(facts)
    resolve_cache: dict[tuple[str, str | None], bool] = {}

    main_pool: list[tuple[tuple[int, _DescRatio, str], str]] = []
    appendix_pool: list[tuple[tuple[int, _DescRatio, str], str]] = []
    dropped_reasons: dict[str, str] = {}

    for cand in validated_doc["candidates"]:
        cid: str = cand["id"]
        affects: list[str] = cand["affects"]
        evidence: list[str] = cand["evidence"]

        unresolved = _unresolved_handles(
            evidence,
            claims_facts,
            validated_records,
            base_dir=base_dir,
            runs=runs,
            fact_dirs=claims_fact_dirs,
            resolve_cache=resolve_cache,
        )
        direct_reasons: list[str] = []
        if not affects:
            direct_reasons.append("empty affects")
        if not evidence:
            direct_reasons.append("no evidence")
        elif unresolved:
            direct_reasons.append(f"unresolved evidence: {', '.join(sorted(set(unresolved)))}")

        if direct_reasons:
            dropped_reasons[cid] = "; ".join(direct_reasons)
            continue

        passes_main, tier, desc_ratio = _evaluate_effect(cand["effect_key"], merged_facts)
        rank_key = (tier, desc_ratio, cid)
        if cand["changes_decision"] == "yes" and passes_main:
            main_pool.append((rank_key, cid))
        else:
            appendix_pool.append((rank_key, cid))

    main_pool.sort(key=lambda item: item[0])
    main_ids = [cid for _, cid in main_pool[:MAX_MAIN_POINTS]]
    appendix_pool.extend(main_pool[MAX_MAIN_POINTS:])

    appendix_pool.sort(key=lambda item: item[0])
    appendix_ids = [cid for _, cid in appendix_pool[:MAX_APPENDIX_POINTS]]
    for _, cid in appendix_pool[MAX_APPENDIX_POINTS:]:
        dropped_reasons[cid] = "appendix capacity exceeded"

    dropped_ids = sorted(dropped_reasons)
    reasons = {cid: dropped_reasons[cid] for cid in dropped_ids}
    return {
        "schema": ROUTING_SCHEMA,
        "main": main_ids,
        "appendix": appendix_ids,
        "dropped": dropped_ids,
        "reasons": reasons,
    }
