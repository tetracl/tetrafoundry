"""Acceptance tests for kit consistency against CHANGELOG.md (M1 A2)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests._repo_checks import check_kit_changelog_consistency


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
    return proc.stdout.strip()


@pytest.mark.skip(reason="pending M1.T1")
def test_m1_kit_changelog_consistency(tmp_path: Path) -> None:
    """A2: editing kit/ without an Unreleased entry in CHANGELOG.md fails; adding one passes."""
    repo = tmp_path / "fixture"
    (repo / "kit").mkdir(parents=True)
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "Test User")

    (repo / "kit" / "AGENTS.md").write_text(
        "# example: rules for agents\n\n"
        "<!-- tetrafoundry kit v0.1.0 (https://example.invalid). -->\n",
        encoding="utf-8",
    )
    (repo / "kit" / "README.md").write_text("# Kit\n", encoding="utf-8")
    (repo / "CITATION.cff").write_text("version: 0.1.0\n", encoding="utf-8")
    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "base")
    base_sha = _git(repo, "rev-parse", "HEAD")

    (repo / "kit" / "README.md").write_text("# Kit\n\nUpdated text.\n", encoding="utf-8")
    _git(repo, "add", "kit/README.md")
    _git(repo, "commit", "-m", "edit kit without changelog")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD")

    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n## 0.1.0\n\n- Initial release (clarified).\n",
        encoding="utf-8",
    )
    _git(repo, "add", "CHANGELOG.md")
    _git(repo, "commit", "-m", "edit changelog outside Unreleased")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD")

    (repo / "CHANGELOG.md").write_text(
        "# Changelog\n\n## Unreleased\n\n- Updated kit README.\n\n## 0.1.0\n\n- Initial release.\n",
        encoding="utf-8",
    )
    _git(repo, "add", "CHANGELOG.md")
    _git(repo, "commit", "-m", "record kit change under Unreleased")
    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD") == []
