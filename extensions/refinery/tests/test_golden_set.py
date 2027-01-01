"""Acceptance test for the golden set of pull requests (M3 A12)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

GOLDEN_DIR = Path(__file__).resolve().parent / "golden" / "pull_requests"


@pytest.mark.skip(reason="pending M3.T3")
def test_m3_golden_pull_requests_approved() -> None:
    """A12: at least 10 pull requests have an ideal digest entry the maintainer approved."""
    entries = [json.loads(path.read_text("utf-8")) for path in sorted(GOLDEN_DIR.glob("*.json"))]
    approved = [entry for entry in entries if entry["approved"] is True]
    assert len({entry["input"]["number"] for entry in approved}) >= 10
    for entry in approved:
        assert entry["input"]["state"] == "merged"
        assert entry["input"]["summary"]["problems"] == []
        sections = entry["input"]["summary"]["sections"]
        assert set(sections) == {"achieved", "approach", "tried", "issues"}
        assert all(text.strip() for text in sections.values())
        assert entry["ideal"]["eli5"].strip() and entry["ideal"]["why"].strip()
        assert entry["ideal"]["routing"] in {"main", "appendix", "dropped"}
