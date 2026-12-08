"""Acceptance tests for the root pinned kit copy (M1 A3)."""

from __future__ import annotations

import io
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests._repo_checks import REPO_ROOT, check_pinned_copy, parse_kit_version_comment


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def _extract_archive(ref: str, paths: tuple[str, ...], dest: Path) -> None:
    proc = subprocess.run(
        ["git", "archive", ref, "--", *paths],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    )
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as archive:
        archive.extractall(dest, filter="tar")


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
    return dest


@pytest.mark.skip(reason="pending M1.T1")
def test_m1_pinned_copy_matches_tag(tmp_path: Path) -> None:
    """A3: root .agents/ matches kit/.agents/ at pinned tag, and fails on any drift."""
    assert check_pinned_copy(REPO_ROOT) == []

    base = _make_pinned_fixture(tmp_path / "base")
    assert check_pinned_copy(base) == []

    modified = tmp_path / "modified"
    shutil.copytree(base, modified, symlinks=True)
    target = modified / ".agents" / "skills" / "review" / "SKILL.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n<!-- drift -->\n", encoding="utf-8")
    assert check_pinned_copy(modified), "expected failure when a file under .agents/ is edited"

    added = tmp_path / "added"
    shutil.copytree(base, added, symlinks=True)
    (added / ".agents" / "skills" / "review" / "EXTRA.md").write_text("extra\n", encoding="utf-8")
    assert check_pinned_copy(added), "expected failure when an extra file is added under .agents/"

    deleted = tmp_path / "deleted"
    shutil.copytree(base, deleted, symlinks=True)
    (deleted / ".agents" / "skills" / "review" / "SKILL.md").unlink()
    assert check_pinned_copy(deleted), "expected failure when a file under .agents/ is deleted"
