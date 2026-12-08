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
_K1_ALT = "|".join(rf"{re.escape(h)}\b" for h in K1_HEADINGS)
_NEXT_SECTION = rf"(?=^## (?!{_K1_ALT})|\Z)"


def test_m1_implement_task_k1_headings() -> None:
    """A4: kit implement-task step 5 names the four K1 level-2 headings in order."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "implement-task" / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    step5_match = re.search(rf"(?ms)^## 5\. Pull request\b.*?\n(.*?){_NEXT_SECTION}", text)
    assert step5_match is not None, "missing '## 5. Pull request' section in implement-task"
    step5 = step5_match.group(1)

    positions: list[int] = []
    for heading in K1_HEADINGS:
        match = re.search(rf"(?<!#)## {re.escape(heading)}(?!\w)", step5)
        assert match is not None, (
            f"missing level-2 heading '## {heading}' in step 5 of {path.relative_to(REPO_ROOT)}"
        )
        positions.append(match.start())
    assert positions == sorted(positions), "K1 headings must appear in the stated order"


def test_m1_fidelity_k1_headings() -> None:
    """A5: kit fidelity review brief names all four K1 headings in its Check section."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "review" / "references" / "fidelity.md"
    text = path.read_text(encoding="utf-8")
    check_match = re.search(rf"(?ms)^## Check\s*\n(.*?){_NEXT_SECTION}", text)
    assert check_match is not None, "missing '## Check' section in fidelity.md"
    check_section = check_match.group(1)
    for heading in K1_HEADINGS:
        assert heading in check_section, (
            f"missing K1 heading {heading!r} in Check section of {path.relative_to(REPO_ROOT)}"
        )


def test_implement_task_k1_rules_and_parser_alignment() -> None:
    """K1 behavioural rules appear in implement-task step 5 and match parse_summary."""
    from refinery.summary import parse_summary

    path = REPO_ROOT / "kit" / ".agents" / "skills" / "implement-task" / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    step5_match = re.search(rf"(?ms)^## 5\. Pull request\b.*?\n(.*?){_NEXT_SECTION}", text)
    assert step5_match is not None
    step5 = step5_match.group(1)

    step2_match = re.search(r"(?ms)^2\.\s+(.*?)(?=^3\.\s|\Z)", step5)
    assert step2_match is not None
    step2 = step2_match.group(1)
    step2_norm = " ".join(step2.split()).lower()

    assert "trivial tasks included" in step2_norm
    assert "`None.`" in step2
    assert "at most 600 characters, counted after trimming" in step2_norm
    assert "checks or runs that ran" in step2_norm

    heading_lines = [line.strip() for line in step2.splitlines() if re.match(r"^\s*## .+", line)]
    assert heading_lines == [f"## {heading}" for heading in K1_HEADINGS]
    sample = "\n\n".join(f"{heading}\n\nNone." for heading in heading_lines)
    parsed = parse_summary(sample)
    assert parsed["problems"] == []
    assert parsed["sections"] == {
        "achieved": "None.",
        "approach": "None.",
        "tried": "None.",
        "issues": "None.",
    }


def test_fidelity_k1_check_content() -> None:
    """K1 fidelity check verifies summary sections agree with code and checks."""
    path = REPO_ROOT / "kit" / ".agents" / "skills" / "review" / "references" / "fidelity.md"
    text = path.read_text(encoding="utf-8")
    check_match = re.search(rf"(?ms)^## Check\s*\n(.*?){_NEXT_SECTION}", text)
    assert check_match is not None
    check_norm = " ".join(check_match.group(1).split()).lower()
    assert "agree with the code" in check_norm
    assert "checks that ran" in check_norm
    assert "claims more than the code does" in check_norm
    assert "is a finding" in check_norm


@pytest.mark.skip(reason="pending M1.T4")
def test_m1_kit_k3_exploration() -> None:
    """A7: kit/AGENTS.md lists exploration label and has Exploration section with three rules."""
    text = (REPO_ROOT / "kit" / "AGENTS.md").read_text(encoding="utf-8")
    labels_match = re.search(r"(?ms)^-\s+Labels in use:(.*?)(?=^-\s|\n\n|\Z)", text)
    assert labels_match is not None, "missing 'Labels in use:' bullet in kit/AGENTS.md"
    assert "`exploration`" in labels_match.group(1), "missing `exploration` label in kit/AGENTS.md"

    section_match = re.search(rf"(?ms)^## Exploration\s*\n(.*?){_NEXT_SECTION}", text)
    assert section_match is not None, "missing '## Exploration' section in kit/AGENTS.md"
    section = section_match.group(1)

    rules = {
        m.group(1): m.group(2)
        for m in re.finditer(r"(?ms)^\s*([123])\.\s+(.*?)(?=^\s*[123]\.\s|\Z)", section)
    }
    assert set(rules) == {"1", "2", "3"}, "Exploration section must have numbered rules 1, 2, and 3"
    assert "Explore:" in rules["1"] and "exploration" in rules["1"]
    assert "sub-issue" in rules["1"] and "milestone" in rules["1"]
    assert "main branch" in rules["2"] and "task" in rules["2"] and "plan" in rules["2"]
    assert "close" in rules["3"].lower() and "rule 9" in rules["3"].lower()
    assert "600" in section
    for heading in K1_HEADINGS:
        assert heading in section, f"missing K1 heading {heading!r} in Exploration section"
