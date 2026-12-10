"""Fact sheet loader and draft claim checker."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

FACTS_SCHEMA = "refinery.facts/1"
CLAIMS_SCHEMA = "refinery.claims/1"
Facts = Sequence[dict[str, Any]]
Records = dict[str, Any] | None


class ClaimsInputError(ValueError):
    """Raised when a fact sheet, task records file, or claim-checker input is invalid."""


def load_fact_sheet(path: Path) -> dict[str, Any]:
    """Load and validate a ``refinery.facts/1`` JSON document."""
    raise NotImplementedError("load_fact_sheet is implemented in M2.T4")


def resolve_handle(
    handle: str, facts: Facts, records: Records = None, *, base_dir: Path | None = None
) -> str | None:
    """Resolve an evidence handle against loaded facts, task records, and referenced files."""
    raise NotImplementedError("resolve_handle is implemented in M2.T4")


def check_claims(
    draft_text: str, facts: Facts, records: Records = None, *, base_dir: Path | None = None
) -> dict[str, Any]:
    """Check numeric, handle, and comparison claims in ``draft_text``."""
    raise NotImplementedError("check_claims is implemented in M2.T4")
