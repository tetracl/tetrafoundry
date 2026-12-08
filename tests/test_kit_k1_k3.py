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
    """A4: kit implement-task names the four K1 level-2 headings in order."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "implement-task" / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    positions = [text.find(f"## {h}") for h in K1_HEADINGS]
    for heading, idx in zip(K1_HEADINGS, positions, strict=True):
        assert idx != -1, f"missing level-2 heading '## {heading}' in {path.relative_to(REPO_ROOT)}"
    assert positions == sorted(positions), "K1 headings must appear in the stated order"


@pytest.mark.skip(reason="pending M1.T3")
def test_m1_fidelity_k1_headings() -> None:
    """A5: kit fidelity review brief names all four K1 headings."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "review" / "references" / "fidelity.md"
    text = path.read_text(encoding="utf-8")
    for heading in K1_HEADINGS:
        assert heading in text, f"missing K1 heading {heading!r} in {path.relative_to(REPO_ROOT)}"


@pytest.mark.skip(reason="pending M1.T4")
def test_m1_kit_k3_exploration() -> None:
    """A7: kit/AGENTS.md lists exploration label and has Exploration section with three rules."""
    text = (REPO_ROOT / "kit" / "AGENTS.md").read_text(encoding="utf-8")
    labels_match = re.search(r"Labels in use:.*", text)
    assert labels_match is not None, "missing 'Labels in use:' line in kit/AGENTS.md"
    assert "`exploration`" in labels_match.group(0), "missing `exploration` label in kit/AGENTS.md"

    section_match = re.search(r"(?ms)^## Exploration\s*\n(.*?)(?=^## |\Z)", text)
    assert section_match is not None, "missing '## Exploration' section in kit/AGENTS.md"
    section = section_match.group(1)
    for num in ("1", "2", "3"):
        assert re.search(rf"(?m)^\s*{num}\.\s", section), f"missing rule {num} in Exploration"
    for token in ("Explore:", "exploration", "milestone", "main branch"):
        assert token in section, f"missing {token!r} in Exploration section"
    assert "close" in section.lower() and "rule 9" in section.lower()
