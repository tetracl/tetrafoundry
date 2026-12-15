"""Deterministic candidate distillation and routing."""

from __future__ import annotations

import json
import math
from collections.abc import Collection, Sequence
from fractions import Fraction
from pathlib import Path
from typing import Any

from refinery.claims import (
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


class DistillInputError(ValueError):
    """Raised when a candidates document or routing input is invalid."""


def _is_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _to_exact(value: int | float) -> Fraction:
    return Fraction(value) if isinstance(value, int) else Fraction(str(value))


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if key in out:
            raise DistillInputError(f"duplicate JSON key: {key!r}")
        out[key] = val
    return out


def _reject_non_finite(token: str) -> Any:
    raise DistillInputError(f"non-finite JSON constant: {token!r}")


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
        if not isinstance(cid, str) or not cid or cid != cid.strip():
            raise DistillInputError(
                f"{prefix}.id: expected a non-empty string without surrounding whitespace"
            )
        if cid in seen_ids:
            raise DistillInputError(f"{prefix}.id: duplicate candidate id {cid!r}")
        seen_ids.add(cid)

        text = cand["text"]
        if not isinstance(text, str) or not text.strip():
            raise DistillInputError(f"{prefix}.text: expected a non-empty string")

        affects = cand["affects"]
        if not isinstance(affects, list) or any(
            not isinstance(item, str) or not item.strip() for item in affects
        ):
            raise DistillInputError(f"{prefix}.affects: expected a list of non-empty strings")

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
        ):
            raise DistillInputError(
                f"{prefix}.effect_key: expected null or a non-empty key without whitespace"
            )

        evidence = cand["evidence"]
        if not isinstance(evidence, list) or any(
            not isinstance(item, str) or not item.strip() for item in evidence
        ):
            raise DistillInputError(f"{prefix}.evidence: expected a list of non-empty strings")

    return doc


def load_candidates(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.candidates/1`` JSON document."""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise DistillInputError(f"cannot read {path.name}: {exc}") from exc
    try:
        doc = json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise DistillInputError(f"invalid JSON in {path.name}: {exc}") from exc
    return validate_candidates(doc, label=path.name)


def _lookup_effect(
    effect_key: str,
    facts: Facts,
) -> tuple[bool, int | float | None, int | float | None]:
    """Return ``(found_numeric, value, noise)`` from the first fact sheet containing the key."""
    for sheet in facts:
        if effect_key in sheet["facts"]:
            val = sheet["facts"][effect_key]
            if _is_number(val):
                return True, val, sheet["noise"].get(effect_key)
            return False, None, None
    return False, None, None


def _evaluate_effect(
    effect_key: str | None,
    facts: Facts,
) -> tuple[bool, int, Fraction]:
    """Return ``(passes_main, tier, neg_score)`` for deterministic effect-to-noise ranking."""
    if effect_key is None:
        return True, 4, Fraction(0)
    found_numeric, raw_val, raw_noise = _lookup_effect(effect_key, facts)
    if not found_numeric or raw_val is None:
        return False, 5, Fraction(0)
    magnitude = abs(_to_exact(raw_val))
    if magnitude == 0:
        return False, 5, Fraction(0)
    if raw_noise is None:
        return True, 3, -magnitude
    noise = _to_exact(raw_noise)
    if noise == 0:
        return True, 1, -magnitude
    return magnitude > noise, 2, -(magnitude / noise)


def _unresolved_handles(
    evidence: Sequence[str],
    facts: Facts,
    records: Records,
    *,
    base_dir: Path | None,
    runs: Collection[str] | None,
    fact_dirs: FactDirs,
) -> list[str]:
    cited_commit = next((h for h in evidence if h.startswith("commit:")), None)
    unresolved: list[str] = []
    for handle in evidence:
        commit_arg = cited_commit if handle.startswith("file:") else None
        resolved = resolve_handle(
            handle,
            facts,
            records,
            base_dir=base_dir,
            runs=runs,
            fact_dirs=fact_dirs,
            cited_commit=commit_arg,
        )
        if resolved is None:
            unresolved.append(handle)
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
    validated_facts = [validate_fact_sheet(sheet) for sheet in facts]
    validated_records = validate_records(records) if records is not None else None
    validated_fact_dirs = [(validate_fact_sheet(sheet), fdir) for sheet, fdir in fact_dirs]

    main_pool: list[tuple[tuple[int, Fraction, str], str]] = []
    appendix_pool: list[tuple[tuple[int, Fraction, str], str]] = []
    dropped_reasons: dict[str, str] = {}

    for cand in validated_doc["candidates"]:
        cid: str = cand["id"]
        affects: list[str] = cand["affects"]
        evidence: list[str] = cand["evidence"]

        unresolved = _unresolved_handles(
            evidence,
            validated_facts,
            validated_records,
            base_dir=base_dir,
            runs=runs,
            fact_dirs=validated_fact_dirs,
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

        passes_main, tier, neg_score = _evaluate_effect(cand["effect_key"], validated_facts)
        rank_key = (tier, neg_score, cid)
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
