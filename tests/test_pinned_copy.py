"""Acceptance tests for the root pinned kit copy (M1 A3)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests._repo_checks import REPO_ROOT, check_pinned_copy


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


@pytest.mark.skip(reason="pending M1.T1")
def test_m1_pinned_copy_matches_tag(tmp_path: Path) -> None:
    """A3: root .agents/ matches kit/.agents/ at pinned tag, and fails if mutated."""
    assert check_pinned_copy(REPO_ROOT) == []

    fixture = tmp_path / "fixture"
    fixture.mkdir()
    _git(fixture, "init")
    _git(fixture, "config", "user.email", "test@example.invalid")
    _git(fixture, "config", "user.name", "Test User")
    for rel in (".agents", ".claude", "kit/.agents", "kit/.claude"):
        shutil.copytree(REPO_ROOT / rel, fixture / rel, symlinks=True)
    shutil.copy2(REPO_ROOT / "AGENTS.md", fixture / "AGENTS.md")
    _git(fixture, "add", ".")
    _git(fixture, "commit", "-m", "base")
    _git(fixture, "tag", "v0.1.0")
    assert check_pinned_copy(fixture) == []

    target = fixture / ".agents" / "skills" / "review" / "SKILL.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n<!-- drift -->\n", encoding="utf-8")
    assert check_pinned_copy(fixture), "expected failure when root .agents/ drifts from tag"
