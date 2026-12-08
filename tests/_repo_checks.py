"""Repository check helpers for protected paths, checks tiers, and kit metadata."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECKS_RECURSION_ENV = "TETRAFOUNDRY_IN_CHECKS_TEST"


def parse_agents_checks_table(agents_md: Path) -> dict[str, str]:
    """Parse the Checks tier table from a root AGENTS.md file."""
    raise NotImplementedError("parse_agents_checks_table is implemented in M1.T1")


def run_checks_tier(repo_root: Path, tier: str) -> int:
    """Run a named tier from root AGENTS.md and return its exit code."""
    raise NotImplementedError("run_checks_tier is implemented in M1.T1")


def parse_kit_version_comment(agents_md: Path) -> str:
    """Extract the kit version (e.g. '0.1.0') from an AGENTS.md version comment."""
    raise NotImplementedError("parse_kit_version_comment is implemented in M1.T1")


def check_kit_changelog_consistency(
    repo_root: Path,
    *,
    base_ref: str,
    head_ref: str = "HEAD",
) -> list[str]:
    """Verify that any change under kit/ has a matching CHANGELOG.md update."""
    raise NotImplementedError("check_kit_changelog_consistency is implemented in M1.T1")


def check_kit_version_alignment(repo_root: Path) -> list[str]:
    """Verify kit/AGENTS.md, CITATION.cff, and CHANGELOG.md name the same version."""
    raise NotImplementedError("check_kit_version_alignment is implemented in M1.T1")


def check_pinned_copy(repo_root: Path) -> list[str]:
    """Verify root .agents/ and .claude/skills match kit/ at the pinned version tag."""
    raise NotImplementedError("check_pinned_copy is implemented in M1.T1")


def check_license_checksums(repo_root: Path) -> list[str]:
    """Verify SHA-256 checksums of LICENSE and LICENSE-KIT."""
    raise NotImplementedError("check_license_checksums is implemented in M1.T1")
