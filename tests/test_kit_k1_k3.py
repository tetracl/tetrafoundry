"""Acceptance tests for kit changes K1 and K3 (M1 A4, A5, A7)."""

from __future__ import annotations

import re

import pytest

from tests._repo_checks import REPO_ROOT

K1_HEADINGS = (
    "What was achieved",
    "Approach and why",
    "Tried and dropped",
    "Known issues and risks",
)


@pytest.mark.skip(reason="pending M1.T3")
def test_m1_implement_task_k1_headings() -> None:
    """A4: kit implement-task step 5 names the four K1 level-2 headings in order."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "implement-task" / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    step5_match = re.search(r"(?ms)^## 5\. Pull request\b.*?\n(.*?)(?=^## |\Z)", text)
    assert step5_match is not None, "missing '## 5. Pull request' section in implement-task"
    step5 = step5_match.group(1)

    positions: list[int] = []
    for heading in K1_HEADINGS:
        match = re.search(rf"(?m)^[ \t]*## {re.escape(heading)}[ \t]*$", step5)
        assert match is not None, (
            f"missing level-2 heading '## {heading}' in step 5 of {path.relative_to(REPO_ROOT)}"
        )
        positions.append(match.start())
    assert positions == sorted(positions), "K1 headings must appear in the stated order"


@pytest.mark.skip(reason="pending M1.T3")
def test_m1_fidelity_k1_headings() -> None:
    """A5: kit fidelity review brief names all four K1 headings in its Check section."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "review" / "references" / "fidelity.md"
    text = path.read_text(encoding="utf-8")
    check_match = re.search(r"(?ms)^## Check\s*\n(.*?)(?=^## |\Z)", text)
    assert check_match is not None, "missing '## Check' section in fidelity.md"
    check_section = check_match.group(1)
    for heading in K1_HEADINGS:
        assert heading in check_section, (
            f"missing K1 heading {heading!r} in Check section of {path.relative_to(REPO_ROOT)}"
        )


@pytest.mark.skip(reason="pending M1.T4")
def test_m1_kit_k3_exploration() -> None:
    """A7: kit/AGENTS.md lists exploration label and has Exploration section with three rules."""
    text = (REPO_ROOT / "kit" / "AGENTS.md").read_text(encoding="utf-8")
    labels_match = re.search(r"(?ms)^-\s+Labels in use:(.*?)(?=^-\s|\n\n|\Z)", text)
    assert labels_match is not None, "missing 'Labels in use:' bullet in kit/AGENTS.md"
    assert "`exploration`" in labels_match.group(1), "missing `exploration` label in kit/AGENTS.md"

    section_match = re.search(r"(?ms)^## Exploration\s*\n(.*?)(?=^## |\Z)", text)
    assert section_match is not None, "missing '## Exploration' section in kit/AGENTS.md"
    section = section_match.group(1)
    for num in ("1", "2", "3"):
        assert re.search(rf"(?m)^\s*{num}\.\s", section), f"missing rule {num} in Exploration"
    for token in ("Explore:", "exploration", "milestone", "main branch", "600"):
        assert token in section, f"missing {token!r} in Exploration section"
    for heading in K1_HEADINGS:
        assert heading in section, f"missing K1 heading {heading!r} in Exploration section"
    assert "close" in section.lower() and "rule 9" in section.lower()
