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
        assert type(source["number"]) is int and source["number"] > 0, path.name
        assert path.name == f"pr-{source['number']}.json"
        assert source["title"].strip() and source["state"] == "merged", path.name
        assert is_valid_summary(source["summary"]), path.name
        assert source["summary"]["problems"] == [], path.name
        sections = source["summary"]["sections"]
        assert all(text and text.strip() for text in sections.values()), path.name

        ideal = entry["ideal"]
        assert set(ideal) == {"eli5", "why", "routing"}, path.name
        assert ideal["routing"] in {"main", "appendix", "dropped"}, path.name
        # Design 3.9 and 12: an ELI5 has one to three sentences, a point has one.
        for text, most in ((ideal["eli5"], 3), (ideal["why"], 1)):
            assert 1 <= len(re.findall(r"[.!?](?=\s|$)", text)) <= most, path.name
            # Markdown and indentation could hide a claim from the check below.
            assert text == " ".join(text.split()), path.name
            assert not re.search(r"[`*_<>\[\]#|~]", text), path.name
            # A digest would mark these, because nothing in it supports them.
            assert check_claims(text, [])["claims"] == [], path.name
