"""Deterministic candidate distillation and routing."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

CANDIDATES_SCHEMA = "refinery.candidates/1"
ROUTING_SCHEMA = "refinery.routing/1"
MAX_MAIN_POINTS = 5
MAX_APPENDIX_POINTS = 3


class DistillInputError(ValueError):
    """Raised when a candidates document or routing input is invalid."""


def distill_candidates(
    candidates_doc: dict[str, Any],
    facts: Sequence[dict[str, Any]],
    records: dict[str, Any] | None = None,
    *,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """Route candidate points into ``main``, ``appendix``, and ``dropped`` lists."""
    raise NotImplementedError("distill_candidates is implemented in M2.T6")
