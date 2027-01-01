"""Tests for the golden set of pull requests (M3 A12)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from refinery.claims import check_claims
from refinery.summary import is_valid_summary

GOLDEN_DIR = Path(__file__).resolve().parent / "golden" / "pull_requests"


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


def test_golden_pull_requests_are_well_formed() -> None:
    """Every entry, approved or not, has the documented form and texts a digest could hold."""
    paths = sorted(GOLDEN_DIR.glob("*.json"))
    assert paths
    for path in paths:
        entry = json.loads(path.read_text("utf-8"))
        assert set(entry) == {"project", "input", "ideal", "approved"}, path.name
        assert isinstance(entry["approved"], bool), path.name

        source = entry["input"]
        assert set(source) == {"number", "title", "state", "summary"}, path.name
        assert path.name == f"pr-{source['number']}.json"
        assert is_valid_summary(source["summary"]), path.name

        ideal = entry["ideal"]
        assert set(ideal) == {"eli5", "why", "routing"}, path.name
        assert ideal["routing"] in {"main", "appendix", "dropped"}, path.name
        for text in (ideal["eli5"], ideal["why"]):
            # Design 3.9: one to three sentences.
            assert 1 <= len(re.findall(r"[.!?](?=\s|$)", text)) <= 3, path.name
            # A digest would mark these, because nothing in it supports them.
            assert check_claims(text, [])["claims"] == [], path.name
