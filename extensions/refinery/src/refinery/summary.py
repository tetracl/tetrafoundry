"""Parser for kit K1 task and exploration summaries."""

from __future__ import annotations

from typing import Any

SCHEMA = "refinery.summary/1"
MAX_SECTION_CHARS = 600
SUMMARY_HEADINGS: tuple[tuple[str, str], ...] = (
    ("achieved", "What was achieved"),
    ("approach", "Approach and why"),
    ("tried", "Tried and dropped"),
    ("issues", "Known issues and risks"),
)


def parse_summary(text: str) -> dict[str, Any]:
    """Parse a markdown summary into a refinery.summary/1 dictionary."""
    raise NotImplementedError("parse_summary is implemented in M1.T2")
