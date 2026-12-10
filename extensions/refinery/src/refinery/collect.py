"""GitHub task-record collector for kit repositories."""

from __future__ import annotations

from pathlib import Path
from typing import Any

SCHEMA = "refinery.records/1"


class CollectorError(RuntimeError):
    """Raised when collecting GitHub records fails or ``gh`` is unavailable."""


def parse_review_comment(body: str) -> tuple[list[dict[str, str]], int]:
    """Parse structured review findings; returns ``(findings, unparsed_lines)``."""
    raise NotImplementedError("parse_review_comment is implemented in M2.T2")


def collect_github(
    vault: Path, project: str, *, since: str | None = None, cache_dir: Path | None = None
) -> dict[str, Any]:
    """Collect normalised ``refinery.records/1`` data for ``project`` via ``gh``."""
    raise NotImplementedError("collect_github is implemented in M2.T2")
