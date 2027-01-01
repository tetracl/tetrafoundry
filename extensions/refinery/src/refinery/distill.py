"""Deterministic candidate distillation and routing."""

from __future__ import annotations

import functools
import re
from collections.abc import Collection, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from refinery.claims import (
    EvidenceContext,
    FactDirs,
    Facts,
    Records,
    cmp_sci,
    exact_mag_parts,
    has_control_or_space,
    has_surrogate,
    is_finite_number,
    is_valid_fact_key,
    load_fact_sheet,
    load_json_object,
    load_records,
    looks_unsafe_text,
    redact_diagnostic_value,
    safe_label,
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
_SAFE_RUN_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\Z")
_SAFE_REL_PATH_RE = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\Z")
_SAFE_FILE_HANDLE_RE = re.compile(
    r"^(?P<path>[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)(?::[0-9]{1,9})?\Z"
)

# Compatibility aliases for callers importing the shared exact/safe loaders from refinery.distill.
load_fact_sheet_exact = load_fact_sheet
load_records_safe = load_records


class DistillInputError(ValueError):
    """Raised when a candidates document or routing input is invalid."""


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
        return cmp_sci(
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
    if is_finite_number(value):
        mag_m, mag_e = exact_mag_parts(value)
        if mag_m == 0:
            return ("num", 0, 0, 0)
        sign = -1 if value < 0 else 1
        return ("num", sign, mag_m, mag_e)
    return ("other", value)


def validate_candidates(doc: Any, *, label: str = "candidates") -> dict[str, Any]:
    """Validate an in-memory ``refinery.candidates/1`` document."""
    if not isinstance(doc, dict):
        raise DistillInputError(f"{label}: expected a JSON object")
    missing = sorted(_DOC_KEYS - set(doc))
    if missing:
        raise DistillInputError(f"{label}: missing required key(s): {', '.join(missing)}")
    unknown = sorted(set(doc) - _DOC_KEYS)
    if unknown:
        shown = ", ".join(redact_diagnostic_value(k) for k in unknown)
        raise DistillInputError(f"{label}: unknown key(s): {shown}")
    if doc["schema"] != CANDIDATES_SCHEMA:
        raise DistillInputError(
            f"{label}: expected schema {CANDIDATES_SCHEMA!r}, "
            f"got {redact_diagnostic_value(doc['schema'])}"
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
            shown = ", ".join(redact_diagnostic_value(k) for k in c_unknown)
            raise DistillInputError(f"{prefix}: unknown key(s): {shown}")

        cid = cand["id"]
        if (
            not isinstance(cid, str)
            or not _SAFE_CANDIDATE_ID_RE.fullmatch(cid)
            or looks_unsafe_text(cid)
        ):
            raise DistillInputError(
                f"{prefix}.id: expected a safe identifier matching "
                "[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
            )
        if cid in seen_ids:
            raise DistillInputError(f"{prefix}.id: duplicate candidate id {cid!r}")
        seen_ids.add(cid)

        text = cand["text"]
        if not isinstance(text, str) or not text.strip() or has_surrogate(text):
            raise DistillInputError(f"{prefix}.text: expected a non-empty UTF-8 string")

        affects = cand["affects"]
        if not isinstance(affects, list) or any(
            not isinstance(item, str) or not item.strip() or has_surrogate(item) for item in affects
        ):
            raise DistillInputError(f"{prefix}.affects: expected a list of non-empty UTF-8 strings")

        changes = cand["changes_decision"]
        if not isinstance(changes, str) or changes not in _DECISION_VALUES:
            raise DistillInputError(
                f"{prefix}.changes_decision: expected 'yes', 'no', or 'unclear', "
                f"got {redact_diagnostic_value(changes)}"
            )

        effect_key = cand["effect_key"]
        if effect_key is not None and (not is_valid_fact_key(effect_key)):
            raise DistillInputError(
                f"{prefix}.effect_key: expected null or a valid fact key "
                "[A-Za-z0-9](?:[A-Za-z0-9._/-]{0,126}[A-Za-z0-9_-])?"
            )

        evidence = cand["evidence"]
        if not isinstance(evidence, list) or any(
            not isinstance(item, str) or not item.strip() or has_surrogate(item)
            for item in evidence
        ):
            raise DistillInputError(
                f"{prefix}.evidence: expected a list of non-empty UTF-8 strings"
            )

    return doc


def load_candidates(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.candidates/1`` JSON document."""
    lbl = safe_label(path)
    doc = load_json_object(path, label=lbl, exc_cls=DistillInputError, exact_decimal=False)
    return validate_candidates(doc, label=lbl)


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
                        "conflicting duplicate fact key across fact sheets: "
                        f"{redact_diagnostic_value(key)}"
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
    if not is_finite_number(raw_val):
        return False, 5, _ZERO_RATIO
    mag_m, mag_e = exact_mag_parts(raw_val)
    if mag_m == 0:
        return False, 5, _ZERO_RATIO
    if raw_noise is None:
        return True, 3, _DescRatio(mag_m, mag_e, 1, 0)
    noise_m, noise_e = exact_mag_parts(raw_noise)
    if noise_m == 0:
        return True, 1, _DescRatio(mag_m, mag_e, 1, 0)
    passes_main = cmp_sci(mag_m, mag_e, noise_m, noise_e) > 0
    return passes_main, 2, _DescRatio(mag_m, mag_e, noise_m, noise_e)


def _is_well_formed_handle(handle: str) -> bool:
    """Guard handle syntax before delegating to ``EvidenceContext.resolve_handle``."""
    if ":" not in handle or has_surrogate(handle) or has_control_or_space(handle):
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
    if prefix == "fact":
        return is_valid_fact_key(value)
    if prefix == "run":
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
    if not value or looks_unsafe_text(value):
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
        if is_valid_fact_key(value):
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
    ctx: EvidenceContext,
    *,
    resolve_cache: dict[tuple[str, tuple[str, ...] | None], bool],
) -> list[str]:
    def _resolves(handle: str, commits_key: tuple[str, ...] | None = None) -> bool:
        key = (handle, commits_key)
        cached = resolve_cache.get(key)
        if cached is not None:
            return cached
        ok = ctx.resolve_handle(handle, cited_commits=commits_key) is not None
        resolve_cache[key] = ok
        return ok

    cited_commits = [h for h in evidence if h.startswith("commit:")]
    well_formed_commits = tuple(
        sorted({h.split(":", 1)[1] for h in cited_commits if _is_well_formed_handle(h)})
    )
    unresolved: list[str] = []
    for handle in evidence:
        if not _is_well_formed_handle(handle):
            unresolved.append(_sanitize_unresolved_handle(handle))
            continue
        if handle.startswith("file:") and cited_commits:
            if not well_formed_commits or not _resolves(handle, well_formed_commits):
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
    repo_dir: Path | None = None,
    _context: EvidenceContext | None = None,
    _candidates_validated: bool = False,
) -> dict[str, Any]:
    """Route candidate points into ``main``, ``appendix``, and ``dropped`` lists."""
    validated_doc = candidates_doc if _candidates_validated else validate_candidates(candidates_doc)
    ctx = (
        _context
        if _context is not None
        else EvidenceContext.from_inputs(
            facts, records, base_dir=base_dir, runs=runs, fact_dirs=fact_dirs, repo_dir=repo_dir
        )
    )
    merged_facts = _merge_facts(ctx.facts)
    resolve_cache: dict[tuple[str, tuple[str, ...] | None], bool] = {}

    main_pool: list[tuple[tuple[int, _DescRatio, str], str]] = []
    appendix_pool: list[tuple[tuple[int, _DescRatio, str], str]] = []
    dropped_reasons: dict[str, str] = {}

    for cand in validated_doc["candidates"]:
        cid: str = cand["id"]
        affects: list[str] = cand["affects"]
        evidence: list[str] = cand["evidence"]

        unresolved = _unresolved_handles(evidence, ctx, resolve_cache=resolve_cache)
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
