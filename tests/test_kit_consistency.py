"""Acceptance tests for kit consistency against CHANGELOG.md (M1 A2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests._helpers import REPO_ROOT, run_git
from tests._repo_checks import check_kit_changelog_consistency, check_kit_version_alignment


def _init_kit_fixture(repo: Path) -> str:
    (repo / "kit").mkdir(parents=True)
    run_git(repo, "init")
    run_git(repo, "config", "user.email", "test@example.invalid")
    run_git(repo, "config", "user.name", "Test User")

    (repo / "kit" / "AGENTS.md").write_text(
        "# example: rules for agents\n\n"
        "<!-- tetrafoundry kit v0.1.0 (https://example.invalid). -->\n",
        encoding="utf-8",
    )
    (repo / "kit" / "README.md").write_text("# Kit\n", encoding="utf-8")
    (repo / "CITATION.cff").write_text("version: 0.1.0\n", encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n- Pre-existing note.\n\n## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-m", "base")
    return run_git(repo, "rev-parse", "HEAD").stdout.strip()


def test_m1_kit_changelog_consistency(tmp_path: Path) -> None:
    """A2: editing kit/ without a new Unreleased entry in CHANGELOG.md fails; adding one passes."""
    repo = tmp_path / "fixture"
    base_sha = _init_kit_fixture(repo)

    (repo / "kit" / "README.md").write_text("# Kit\n\nUpdated text.\n", encoding="utf-8")
    run_git(repo, "add", "kit/README.md")
    run_git(repo, "commit", "-m", "edit kit without changelog")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD")

    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n- Pre-existing note.\n\n"
        "## 0.1.0\n\n- Initial release (clarified).\n",
        encoding="utf-8",
    )
    run_git(repo, "add", "CHANGELOG.md")
    run_git(repo, "commit", "-m", "edit changelog outside Unreleased")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD")

    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n- Pre-existing note.\n- Updated kit README.\n\n"
        "## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    run_git(repo, "add", "CHANGELOG.md")
    run_git(repo, "commit", "-m", "record kit change under Unreleased")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD") == []


def test_kit_changelog_consistency_release_bump_and_non_kit(tmp_path: Path) -> None:
    """A release bump matching kit/AGENTS.md, CITATION.cff, and CHANGELOG.md passes."""
    repo = tmp_path / "fixture"
    base_sha = _init_kit_fixture(repo)

    # Non-kit edit requires no CHANGELOG change.
    (repo / "README.md").write_text("# Repo\n", encoding="utf-8")
    run_git(repo, "add", "README.md")
    run_git(repo, "commit", "-m", "edit non-kit file")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD") == []

    # Bumping kit/AGENTS.md + CHANGELOG without CITATION.cff fails.
    (repo / "kit" / "AGENTS.md").write_text(
        "# example: rules for agents\n\n"
        "<!-- tetrafoundry kit v0.2.0 (https://example.invalid). -->\n",
        encoding="utf-8",
    )
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n## 0.2.0\n\n- Release 0.2.0.\n\n"
        "## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    run_git(repo, "add", "kit/AGENTS.md", "CHANGELOG.md")
    run_git(repo, "commit", "-m", "bump kit and changelog without citation")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD")

    # Aligning CITATION.cff makes the release bump valid.
    (repo / "CITATION.cff").write_text("version: 0.2.0\n", encoding="utf-8")
    run_git(repo, "add", "CITATION.cff")
    run_git(repo, "commit", "-m", "align citation version")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD") == []

    # Uncommitted edits under kit/ are caught when head_ref=None until Unreleased gains an entry.
    after_release = run_git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "kit" / "README.md").write_text("# Kit\n\nWorking-tree edit.\n", encoding="utf-8")
    assert check_kit_changelog_consistency(repo, base_ref=after_release, head_ref=None)

    # Adding only a subheading under Unreleased does not count as a changelog entry.
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n### Changed\n\n## 0.2.0\n\n- Release 0.2.0.\n\n"
        "## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    assert check_kit_changelog_consistency(repo, base_ref=after_release, head_ref=None)

    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n### Changed\n\n- Working-tree kit update.\n\n"
        "## 0.2.0\n\n- Release 0.2.0.\n\n## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    assert check_kit_changelog_consistency(repo, base_ref=after_release, head_ref=None) == []


def test_kit_version_alignment_live() -> None:
    """Live kit/AGENTS.md, CITATION.cff, and newest CHANGELOG.md heading agree."""
    assert check_kit_version_alignment(REPO_ROOT) == []


def test_kit_version_alignment_mismatches(tmp_path: Path) -> None:
    """Version alignment catches mismatches or missing metadata across all three files."""
    repo = tmp_path / "fixture"
    _init_kit_fixture(repo)
    assert check_kit_version_alignment(repo) == []

    (repo / "CITATION.cff").write_text("version: 0.2.0\n", encoding="utf-8")
    assert check_kit_version_alignment(repo)

    (repo / "CITATION.cff").write_text("version: 0.1.0\n", encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-12-08\n\n- Release.\n",
        encoding="utf-8",
    )
    assert check_kit_version_alignment(repo) == []

    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n## 0.2.0\n\n- Release.\n",
        encoding="utf-8",
    )
    assert check_kit_version_alignment(repo)

    (repo / "kit" / "AGENTS.md").write_text("# No version comment\n", encoding="utf-8")
    assert check_kit_version_alignment(repo)


def test_kit_version_alignment_expected_version_and_formats(tmp_path: Path) -> None:
    """GA4: expected_version checks exact match with quoted CITATION.cff and [Unreleased]."""
    repo = tmp_path / "fixture"
    _init_kit_fixture(repo)
    (repo / "kit" / "AGENTS.md").write_text(
        "# example\n\n<!-- tetrafoundry kit v0.2.0 (https://example.invalid). -->\n",
        encoding="utf-8",
    )
    (repo / "CITATION.cff").write_text('version: "0.2.0" # quoted\n', encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [0.2.0] - 2026-12-09\n\n- Release.\n",
        encoding="utf-8",
    )
    assert check_kit_version_alignment(repo, expected_version="0.2.0") == []
    assert check_kit_version_alignment(repo, expected_version="0.3.0")

    (repo / "CITATION.cff").write_text("version: '0.2.0'\n", encoding="utf-8")
    assert check_kit_version_alignment(repo, expected_version="0.2.0") == []


def _live_base_ref() -> str | None:
    bases: list[str] = []
    for ref in ("origin/main", "main"):
        proc = run_git(REPO_ROOT, "merge-base", ref, "HEAD", check=False)
        if proc.returncode == 0:
            bases.append(proc.stdout.strip())
    if not bases:
        return None
    best = bases[0]
    for sha in bases[1:]:
        if (
            sha != best
            and run_git(REPO_ROOT, "merge-base", "--is-ancestor", best, sha, check=False).returncode
            == 0
        ):
            best = sha
    return best


def test_kit_changelog_consistency_live() -> None:
    """Live branch changes under kit/ (committed or working tree) have a CHANGELOG.md update."""
    head_sha = run_git(REPO_ROOT, "rev-parse", "HEAD").stdout.strip()
    base_ref = _live_base_ref()
    checked = False
    if base_ref is not None:
        assert check_kit_changelog_consistency(REPO_ROOT, base_ref=base_ref, head_ref=None) == []
        checked = True
    if base_ref is None or base_ref == head_sha:
        parent_proc = run_git(REPO_ROOT, "rev-parse", "--verify", "--quiet", "HEAD~1", check=False)
        if parent_proc.returncode == 0:
            parent = parent_proc.stdout.strip()
            assert (
                check_kit_changelog_consistency(REPO_ROOT, base_ref=parent, head_ref="HEAD") == []
            )
            checked = True
    if not checked:
        pytest.skip("no main, origin/main, or HEAD~1 ref available to diff against")
