"""Acceptance tests for kit 0.2.0 copy verification and version alignment (M1 A8, A9)."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from tests._helpers import REPO_ROOT, export_committed_kit, run_git
from tests._repo_checks import check_kit_version_alignment, parse_kit_version_comment

EXPECTED_SKILLS = {"decision", "draft-design", "implement-task", "plan-milestone", "review"}


def test_m1_kit_copy_and_links(tmp_path: Path) -> None:
    """A8: copying committed kit/ into an empty git repo gives 5 resolving links and v0.2.0."""
    project = tmp_path / "project"
    project.mkdir()
    run_git(project, "init")
    export_committed_kit(project)

    entries = {p.name: p for p in (project / ".claude" / "skills").iterdir()}
    assert set(entries) == EXPECTED_SKILLS
    for name, link in entries.items():
        assert link.is_symlink(), f".claude/skills/{name} must be a symlink"
        target = link.resolve(strict=True)
        assert target == (project / ".agents" / "skills" / name).resolve(strict=True)
        assert (target / "SKILL.md").is_file()

    assert parse_kit_version_comment(project / "AGENTS.md") == "0.2.0", (
        "copied AGENTS.md does not name kit v0.2.0"
    )


def test_m1_kit_version_0_2_0() -> None:
    """A9: kit/AGENTS.md, CITATION.cff, and newest CHANGELOG.md heading all name 0.2.0."""
    assert check_kit_version_alignment(REPO_ROOT, expected_version="0.2.0") == []


def test_kit_release_0_2_0_cp_symlinks_and_changelog_entries(tmp_path: Path) -> None:
    """cp -R preserves relative .claude/skills symlinks and CHANGELOG.md 0.2.0 lists K1 and K3."""
    kit_src = tmp_path / "kit-src"
    kit_src.mkdir()
    export_committed_kit(kit_src)

    project = tmp_path / "copied-project"
    project.mkdir()
    run_git(project, "init")
    subprocess.run(
        ["cp", "-R", f"{kit_src}/.", str(project)],
        check=True,
        capture_output=True,
        text=True,
    )

    entries = {p.name: p for p in (project / ".claude" / "skills").iterdir()}
    assert set(entries) == EXPECTED_SKILLS
    for name, link in entries.items():
        assert link.is_symlink()
        assert os.readlink(link) == f"../../.agents/skills/{name}"

    changelog_text = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    match = re.search(r"(?ms)^##\s+0\.2\.0\s*\n(.*?)(?=^##\s+|\Z)", changelog_text)
    assert match is not None, "CHANGELOG.md is missing '## 0.2.0' section"
    release_body = match.group(1)
    assert re.search(r"(?m)^-\s+.*\(K1\):", release_body), (
        "CHANGELOG.md 0.2.0 section is missing K1 entry"
    )
    assert re.search(r"(?m)^-\s+.*\(K3\):", release_body), (
        "CHANGELOG.md 0.2.0 section is missing K3 entry"
    )
