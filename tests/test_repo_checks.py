"""Acceptance tests for repository check tiers (M1 A1)."""

from __future__ import annotations

import os
import shlex
import shutil
import sys
from pathlib import Path

import pytest

from tests._repo_checks import (
    CHECKS_RECURSION_ENV,
    REPO_ROOT,
    check_license_checksums,
    parse_agents_checks_table,
    run_checks_tier,
)


def test_m1_agents_checks_tiers() -> None:
    """A1: quick, full, and milestone tiers are filled in, and quick and full exit 0."""
    tiers = parse_agents_checks_table(REPO_ROOT / "AGENTS.md")
    for tier in ("quick", "full", "milestone"):
        assert tier in tiers, f"missing {tier!r} tier in AGENTS.md"
        command = tiers[tier].strip()
        assert command, f"empty {tier!r} command in AGENTS.md"
        assert "Not set yet" not in command
        assert not (command.startswith("<") and command.endswith(">"))

    if os.environ.get(CHECKS_RECURSION_ENV) == "1":
        return

    assert run_checks_tier(REPO_ROOT, "quick") == 0
    assert run_checks_tier(REPO_ROOT, "full") == 0


def test_parse_agents_checks_table_edge_cases(tmp_path: Path) -> None:
    """Checks table parser handles backticks, missing section, and run_checks_tier errors."""
    missing_section = tmp_path / "NO_CHECKS.md"
    missing_section.write_text(
        "# Rules\n\n## Other\n\n| Tier | Command |\n| --- | --- |\n", "utf-8"
    )
    assert parse_agents_checks_table(missing_section) == {}

    repo = tmp_path / "repo"
    repo.mkdir()
    py = shlex.quote(sys.executable)
    (repo / "AGENTS.md").write_text(
        "# example: rules\n\n"
        "## Checks\n\n"
        "| Tier | Command |\n"
        "| --- | --- |\n"
        f'| quick | `{py} -c "import os, sys; '
        f"sys.exit(0 if os.environ.get({CHECKS_RECURSION_ENV!r}) == '1' else 2)\"` |\n"
        f'| fail | `{py} -c "import sys; sys.exit(3)"` |\n'
        "| empty |  |\n\n"
        "## Protected paths\n\n"
        "| Path | What must not change |\n"
        "| --- | --- |\n"
        "| `kit/` | Everything |\n",
        encoding="utf-8",
    )

    tiers = parse_agents_checks_table(repo / "AGENTS.md")
    assert set(tiers) == {"quick", "fail", "empty"}
    assert tiers["empty"] == ""
    assert run_checks_tier(repo, "quick") == 0
    assert run_checks_tier(repo, "fail") == 3
    with pytest.raises(ValueError, match="missing or empty"):
        run_checks_tier(repo, "empty")
    with pytest.raises(ValueError, match="missing or empty"):
        run_checks_tier(repo, "milestone")


def test_license_checksums_live() -> None:
    """Live LICENSE and LICENSE-KIT match expected SHA-256 checksums."""
    assert check_license_checksums(REPO_ROOT) == []


def test_license_checksums_detects_drift_and_missing(tmp_path: Path) -> None:
    """Modified or missing LICENSE / LICENSE-KIT fails checksum verification."""
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copy2(REPO_ROOT / "LICENSE", repo / "LICENSE")
    shutil.copy2(REPO_ROOT / "LICENSE-KIT", repo / "LICENSE-KIT")
    assert check_license_checksums(repo) == []

    (repo / "LICENSE").write_text("tampered\n", encoding="utf-8")
    problems = check_license_checksums(repo)
    assert len(problems) == 1
    assert "LICENSE" in problems[0]

    (repo / "LICENSE-KIT").unlink()
    problems = check_license_checksums(repo)
    assert len(problems) == 2
    assert any("LICENSE-KIT" in p for p in problems)
