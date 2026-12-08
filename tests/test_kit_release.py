"""Acceptance tests for kit 0.2.0 copy verification and version alignment (M1 A8, A9)."""

from __future__ import annotations

import io
import os
import re
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests._repo_checks import REPO_ROOT

EXPECTED_SKILLS = {"decision", "draft-design", "implement-task", "plan-milestone", "review"}
_GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _export_committed_kit(dest: Path) -> None:
    proc = subprocess.run(
        ["git", "archive", "HEAD", "--", "kit"], cwd=REPO_ROOT, check=True, capture_output=True
    )
    use_filter = hasattr(tarfile, "tar_filter")
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as archive:
        for member in archive.getmembers():
            if member.name == "kit" or not member.name.startswith("kit/"):
                continue
            member.name = member.name.removeprefix("kit/")
            if use_filter:
                archive.extract(member, dest, filter="tar")
            else:
                archive.extract(member, dest)


@pytest.mark.skip(reason="pending M1.T5")
def test_m1_kit_copy_and_links(tmp_path: Path) -> None:
    """A8: copying committed kit/ into an empty git repo gives 5 resolving links and v0.2.0."""
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(
        ["git", "init"], cwd=project, env=_GIT_ENV, check=True, capture_output=True, text=True
    )
    _export_committed_kit(project)

    entries = {p.name: p for p in (project / ".claude" / "skills").iterdir()}
    assert set(entries) == EXPECTED_SKILLS
    for name, link in entries.items():
        assert link.is_symlink(), f".claude/skills/{name} must be a symlink"
        target = link.resolve(strict=True)
        assert target == (project / ".agents" / "skills" / name).resolve(strict=True)
        assert (target / "SKILL.md").is_file()

    agents_text = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert re.search(r"<!--\s*tetrafoundry kit v0\.2\.0\b", agents_text), (
        "copied AGENTS.md does not name kit v0.2.0"
    )


@pytest.mark.skip(reason="pending M1.T5")
def test_m1_kit_version_0_2_0() -> None:
    """A9: kit/AGENTS.md, CITATION.cff, and newest CHANGELOG.md heading all name 0.2.0."""
    agents_text = (REPO_ROOT / "kit" / "AGENTS.md").read_text(encoding="utf-8")
    assert re.search(r"<!--\s*tetrafoundry kit v0\.2\.0\b", agents_text), (
        "kit/AGENTS.md does not name kit v0.2.0"
    )

    citation_text = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
    assert re.search(r"(?m)^version:\s*0\.2\.0\s*$", citation_text), (
        "CITATION.cff does not name version 0.2.0"
    )

    changelog_text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    headings = [
        m.group(1).strip()
        for m in re.finditer(r"(?m)^##\s+(.+?)\s*$", changelog_text)
        if m.group(1).strip().lower() != "unreleased"
    ]
    assert headings and headings[0] == "0.2.0", f"newest CHANGELOG heading is {headings[:1]!r}"
