"""Acceptance tests for the root pinned kit copy (M1 A3)."""

from __future__ import annotations

import shutil
from pathlib import Path

from tests._helpers import REPO_ROOT, extract_git_archive, run_git
from tests._repo_checks import check_pinned_copy, parse_kit_version_comment


def _make_pinned_fixture(dest: Path) -> Path:
    dest.mkdir()
    run_git(dest, "init")
    run_git(dest, "config", "user.email", "test@example.invalid")
    run_git(dest, "config", "user.name", "Test User")
    extract_git_archive(REPO_ROOT, "HEAD", (".agents", ".claude", "AGENTS.md"), dest)
    tag = f"v{parse_kit_version_comment(dest / 'AGENTS.md')}"
    extract_git_archive(REPO_ROOT, tag, ("kit/.agents", "kit/.claude"), dest)
    run_git(dest, "add", ".")
    run_git(dest, "commit", "-m", "base")
    run_git(dest, "tag", tag)

    # Advance kit/.agents/ after tagging; root .agents/ must still be checked against the tag.
    kit_skill = dest / "kit" / ".agents" / "skills" / "review" / "SKILL.md"
    kit_skill.write_text(kit_skill.read_text(encoding="utf-8") + "\n<!-- post-tag -->\n", "utf-8")
    run_git(dest, "add", "kit/.agents/skills/review/SKILL.md")
    run_git(dest, "commit", "-m", "advance kit after tag")
    return dest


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


def test_pinned_copy_claude_skills_symlinks_and_missing_tag(tmp_path: Path) -> None:
    """Pinned copy also checks .claude/skills symlinks, git-ignored files, and missing tags."""
    base = _make_pinned_fixture(tmp_path / "base")
    assert check_pinned_copy(base) == []

    ignored = tmp_path / "ignored"
    shutil.copytree(base, ignored, symlinks=True)
    (ignored / ".gitignore").write_text(".DS_Store\n", encoding="utf-8")
    (ignored / ".agents" / "skills" / "review" / ".DS_Store").write_bytes(b"ignored\n")
    assert check_pinned_copy(ignored) == []

    wrong_target = tmp_path / "wrong_target"
    shutil.copytree(base, wrong_target, symlinks=True)
    link = wrong_target / ".claude" / "skills" / "review"
    link.unlink()
    link.symlink_to("../../.agents/skills/decision")
    assert check_pinned_copy(wrong_target), "expected failure on wrong symlink target"

    missing_link = tmp_path / "missing_link"
    shutil.copytree(base, missing_link, symlinks=True)
    (missing_link / ".claude" / "skills" / "review").unlink()
    assert check_pinned_copy(missing_link), "expected failure on missing symlink"

    extra_link = tmp_path / "extra_link"
    shutil.copytree(base, extra_link, symlinks=True)
    (extra_link / ".claude" / "skills" / "extra").symlink_to("../../.agents/skills/review")
    assert check_pinned_copy(extra_link), "expected failure on extra symlink"

    not_a_symlink = tmp_path / "not_a_symlink"
    shutil.copytree(base, not_a_symlink, symlinks=True)
    (not_a_symlink / ".claude" / "skills" / "review").unlink()
    (not_a_symlink / ".claude" / "skills" / "review").write_text("not a link\n", encoding="utf-8")
    assert check_pinned_copy(not_a_symlink), "expected failure when symlink replaced by file"

    missing_tag = tmp_path / "missing_tag"
    shutil.copytree(base, missing_tag, symlinks=True)
    (missing_tag / "AGENTS.md").write_text(
        "<!-- tetrafoundry kit v9.9.9 (https://example.invalid). -->\n",
        encoding="utf-8",
    )
    assert check_pinned_copy(missing_tag), "expected failure when pinned tag does not exist"
