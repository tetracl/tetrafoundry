"""Acceptance tests for the root pinned kit copy (M1 A3)."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests._repo_checks import REPO_ROOT, check_pinned_copy, parse_kit_version_comment

_GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=repo, env=_GIT_ENV, check=True, capture_output=True, text=True
    )


def _extract_archive(ref: str, paths: tuple[str, ...], dest: Path) -> None:
    proc = subprocess.run(
        ["git", "archive", ref, "--", *paths], cwd=REPO_ROOT, check=True, capture_output=True
    )
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as archive:
        if hasattr(tarfile, "tar_filter"):
            archive.extractall(dest, filter="tar")
        else:
            archive.extractall(dest)


def _make_pinned_fixture(dest: Path) -> Path:
    dest.mkdir()
    _git(dest, "init")
    _git(dest, "config", "user.email", "test@example.invalid")
    _git(dest, "config", "user.name", "Test User")
    _extract_archive("HEAD", (".agents", ".claude", "AGENTS.md"), dest)
    tag = f"v{parse_kit_version_comment(dest / 'AGENTS.md')}"
    _extract_archive(tag, ("kit/.agents", "kit/.claude"), dest)
    _git(dest, "add", ".")
    _git(dest, "commit", "-m", "base")
    _git(dest, "tag", tag)

    # Advance kit/.agents/ after tagging; root .agents/ must still be checked against the tag.
    kit_skill = dest / "kit" / ".agents" / "skills" / "review" / "SKILL.md"
    kit_skill.write_text(kit_skill.read_text(encoding="utf-8") + "\n<!-- post-tag -->\n", "utf-8")
    _git(dest, "add", "kit/.agents/skills/review/SKILL.md")
    _git(dest, "commit", "-m", "advance kit after tag")
    return dest


@pytest.mark.skip(reason="pending M1.T1")
def test_m1_pinned_copy_matches_tag(tmp_path: Path) -> None:
    """A3: root .agents/ matches kit/.agents/ at pinned tag, and fails on any drift."""
    assert check_pinned_copy(REPO_ROOT) == []

    base = _make_pinned_fixture(tmp_path / "base")
    assert check_pinned_copy(base) == []

    # Matching post-tag HEAD kit/ instead of the pinned tag must fail.
    modified = tmp_path / "modified"
    shutil.copytree(base, modified, symlinks=True)
    shutil.copy2(
        modified / "kit" / ".agents" / "skills" / "review" / "SKILL.md",
        modified / ".agents" / "skills" / "review" / "SKILL.md",
    )
    assert check_pinned_copy(modified), "expected failure when root .agents/ drifts from tag"

    added = tmp_path / "added"
    shutil.copytree(base, added, symlinks=True)
    (added / ".agents" / "skills" / "review" / "EXTRA.md").write_text("extra\n", encoding="utf-8")
    assert check_pinned_copy(added), "expected failure when an extra file is added under .agents/"

    deleted = tmp_path / "deleted"
    shutil.copytree(base, deleted, symlinks=True)
    (deleted / ".agents" / "skills" / "review" / "SKILL.md").unlink()
    assert check_pinned_copy(deleted), "expected failure when a file under .agents/ is deleted"
