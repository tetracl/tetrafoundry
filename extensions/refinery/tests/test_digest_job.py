"""Acceptance tests for the digest job (M3 A8, A9, A10)."""

from __future__ import annotations

import json
import os
import shutil
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from _hermes import load_hermes_module
from refinery.claims import check_claims
from refinery.digest import build_digest_data

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DIGEST_DIR = FIXTURES_DIR / "digest"
SINCE = "2026-12-09T00:00:00Z"
NO_SUMMARY = "No summary (pull request predates kit 0.2.0)"
SECTIONS = [
    "Needs you",
    "ELI5",
    "Worth your attention",
    "Milestone progress",
    "Routine",
    "Explorations closed",
    "Provenance",
]


@pytest.fixture
def job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Run the digest job on a copy of a fixture vault; return the vault and the note."""
    bins = [FIXTURES_DIR / "collect_github" / "bin", Path(tf_refinery_bin()).parent]
    path = os.pathsep.join([*map(str, bins), os.environ.get("PATH", "")])
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(DIGEST_DIR / "gh"))
    monkeypatch.setenv("REFINERY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("REFINERY_STATE_DIR", str(tmp_path / "state"))
    recorded = json.loads((DIGEST_DIR / "recorded_model_outputs.json").read_text("utf-8"))

    def score(project: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        """Stand in for the host's model: the recorded output for one project."""
        assert problems == []
        return recorded[project["name"]]

    def _run(vault_name: str) -> tuple[Path, str | None]:
        vault = tmp_path / vault_name
        shutil.copytree(DIGEST_DIR / vault_name, vault)
        monkeypatch.setenv("REFINERY_VAULT", str(vault))
        written = load_hermes_module("digest_job").run_digest(score, since=SINCE)
        notes = list((vault / "Refinery").rglob("* Digest.md"))
        assert len(notes) == (0 if written is None else 1)
        return vault, notes[0].read_text("utf-8") if notes else None

    return _run


@pytest.mark.skip(reason="pending M3.T2")
def test_m3_quiet_run_writes_no_note(job: Any) -> None:
    """A8: nothing changed and nothing waits, so no note is written."""
    vault, note = job("quiet_vault")
    assert note is None
    assert [p.name for p in (vault / "Refinery").iterdir()] == ["Projects.md"]


@pytest.mark.skip(reason="pending M3.T2")
def test_m3_pull_request_without_summary(job: Any) -> None:
    """A9: a pull request without a K1 summary says so."""
    _, note = job("vault")
    assert note is not None
    lines = [line for line in note.splitlines() if NO_SUMMARY in line]
    assert len(lines) == 1 and "pr:15" in lines[0]


@pytest.mark.skip(reason="pending M3.T2")
def test_m3_note_sections_and_claims(job: Any) -> None:
    """A10: the sections are in the order of design section 13 and every claim resolves."""
    vault, note = job("vault")
    assert note is not None
    headings = [line.lstrip("#").strip() for line in note.splitlines() if line.startswith("#")]
    assert [heading for heading in headings if heading in SECTIONS] == SECTIONS
    assert "unverified" not in note

    # Each project's part carries its own claims, so check each against its own records.
    data = build_digest_data(vault, since=SINCE)
    parts = load_hermes_module("digest_job").project_parts(note)
    assert list(parts) == [project["name"] for project in data["projects"]]
    # A followed project's items stand in a collapsed callout, and not under "Needs you".
    before, _, waiting = parts["upstream"].partition("Waiting for the maintainer")
    assert before.splitlines()[-1].startswith("> [!") and before.rstrip().endswith("]-")
    assert "issue:21" in waiting and "issue:21" not in before
    for project in data["projects"]:
        claims = check_claims(parts[project["name"]], [], project["records"])["claims"]
        assert claims and all(claim["resolved"] for claim in claims), claims
    # Nothing outside the projects' parts makes a claim that was not checked.
    kept = Counter(line for part in parts.values() for line in part.splitlines())
    rest = list((Counter(note.splitlines()) - kept).elements())
    assert check_claims("\n\n".join(rest), [])["claims"] == []
