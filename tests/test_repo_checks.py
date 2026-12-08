"""Acceptance tests for repository check tiers (M1 A1)."""

from __future__ import annotations

import os

import pytest

from tests._repo_checks import (
    CHECKS_RECURSION_ENV,
    REPO_ROOT,
    parse_agents_checks_table,
    run_checks_tier,
)


@pytest.mark.skip(reason="pending M1.T1")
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
