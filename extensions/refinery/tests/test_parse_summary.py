"""Acceptance tests for tf-refinery parse-summary (M1 A6)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from refinery.summary import MAX_SECTION_CHARS, parse_summary

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "parse_summary"
FIXTURE_CASES = (
    "complete",
    "missing_achieved",
    "missing_approach",
    "missing_tried",
    "missing_issues",
    "heading_level_3",
    "all_none",
    "section_601_chars",
)


def _tf_refinery_bin() -> str:
    candidate = Path(sys.executable).parent / "tf-refinery"
    assert candidate.is_file(), f"tf-refinery not installed in active environment: {candidate}"
    return str(candidate)


def test_m1_parse_summary_fixtures() -> None:
    """A6: tf-refinery parse-summary matches expected problems for all 8 fixture descriptions."""
    exe = _tf_refinery_bin()
    for case in FIXTURE_CASES:
        input_path = FIXTURES_DIR / f"{case}.md"
        expected_path = FIXTURES_DIR / f"{case}.expected.json"
        assert input_path.is_file(), f"missing fixture input: {input_path.name}"
        assert expected_path.is_file(), f"missing expected file: {expected_path.name}"

        proc = subprocess.run(
            [exe, "parse-summary", str(input_path)], capture_output=True, text=True, check=False
        )
        assert proc.returncode == 0, f"{case}: exited {proc.returncode}: {proc.stderr}"
        payload = json.loads(proc.stdout)
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        assert payload["schema"] == "refinery.summary/1"
        assert payload["problems"] == expected["problems"], f"{case}: problems mismatch"
        if "sections" in expected:
            assert payload["sections"] == expected["sections"], f"{case}: sections mismatch"


def _summary(
    achieved: str = "Done.",
    approach: str = "Direct.",
    tried: str = "None.",
    issues: str = "None.",
) -> str:
    return (
        f"## What was achieved\n{achieved}\n\n"
        f"## Approach and why\n{approach}\n\n"
        f"## Tried and dropped\n{tried}\n\n"
        f"## Known issues and risks\n{issues}\n"
    )


def _run_cli(
    *args: str, input_text: str | None = None, input_bytes: bytes | None = None
) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    exe = _tf_refinery_bin()
    if input_bytes is not None:
        return subprocess.run([exe, *args], input=input_bytes, capture_output=True, check=False)
    return subprocess.run(
        [exe, *args], input=input_text, capture_output=True, text=True, check=False
    )


def test_section_601_chars_fixture_is_exact_length() -> None:
    expected = json.loads(
        (FIXTURES_DIR / "section_601_chars.expected.json").read_text(encoding="utf-8")
    )
    assert len(expected["sections"]["achieved"]) == MAX_SECTION_CHARS + 1


def test_empty_input_reports_all_missing() -> None:
    result = parse_summary("")
    assert result == {
        "schema": "refinery.summary/1",
        "sections": {"achieved": None, "approach": None, "tried": None, "issues": None},
        "problems": [
            {"section": "achieved", "kind": "missing"},
            {"section": "approach", "kind": "missing"},
            {"section": "tried", "kind": "missing"},
            {"section": "issues", "kind": "missing"},
        ],
    }


def test_empty_and_whitespace_sections() -> None:
    result = parse_summary(_summary(achieved="", approach="   \t  "))
    assert result["sections"] == {
        "achieved": "",
        "approach": "",
        "tried": "None.",
        "issues": "None.",
    }
    assert result["problems"] == [
        {"section": "achieved", "kind": "empty"},
        {"section": "approach", "kind": "empty"},
    ]


def test_600_character_trimmed_boundary() -> None:
    exact_600 = "x" * MAX_SECTION_CHARS
    over_601 = "y" * (MAX_SECTION_CHARS + 1)

    ok_result = parse_summary(_summary(achieved=f"   \n{exact_600}\n   \t "))
    assert ok_result["sections"]["achieved"] == exact_600
    assert ok_result["problems"] == []

    long_result = parse_summary(_summary(achieved=over_601))
    assert long_result["sections"]["achieved"] == over_601
    assert long_result["problems"] == [{"section": "achieved", "kind": "too_long"}]


def test_wrong_order_reported_as_missing() -> None:
    swapped = (
        "## What was achieved\nDone.\n\n"
        "## Tried and dropped\nNone.\n\n"
        "## Approach and why\nDirect.\n\n"
        "## Known issues and risks\nNone.\n"
    )
    result = parse_summary(swapped)
    assert result["sections"] == {
        "achieved": "Done.",
        "approach": None,
        "tried": "None.",
        "issues": "None.",
    }
    assert result["problems"] == [{"section": "approach", "kind": "missing"}]

    reversed_first = (
        "## Known issues and risks\nNone.\n\n"
        "## What was achieved\nDone.\n\n"
        "## Approach and why\nDirect.\n\n"
        "## Tried and dropped\nNone.\n"
    )
    reversed_result = parse_summary(reversed_first)
    assert reversed_result["sections"] == {
        "achieved": None,
        "approach": None,
        "tried": None,
        "issues": "None.",
    }
    assert reversed_result["problems"] == [
        {"section": "achieved", "kind": "missing"},
        {"section": "approach", "kind": "missing"},
        {"section": "tried", "kind": "missing"},
    ]


@pytest.mark.parametrize(
    "bad_heading",
    [
        "## what was achieved",
        "## WHAT WAS ACHIEVED",
        "## What Was Achieved",
        "# What was achieved",
        "### What was achieved",
        "##  What was achieved",
        "## What was achieved:",
        "## What was achieved ##",
        " ## What was achieved",
    ],
)
def test_wrong_case_or_heading_syntax_reported_as_missing(bad_heading: str) -> None:
    text = (
        f"{bad_heading}\nDone.\n\n"
        "## Approach and why\nDirect.\n\n"
        "## Tried and dropped\nNone.\n\n"
        "## Known issues and risks\nNone.\n"
    )
    result = parse_summary(text)
    assert result["sections"]["achieved"] is None
    assert result["problems"] == [{"section": "achieved", "kind": "missing"}]


def test_surrounding_pr_sections_and_hash_issue_refs() -> None:
    text = (
        "Closes #14\n\n"
        "## Acceptance rows covered\n- A6\n\n"
        + _summary(achieved="Implemented summary parsing.\n#14 is referenced at line start.")
        + "\n### Checks run\n- full tier\n\n"
        "## Deviations from the plan\nNone.\n"
    )
    result = parse_summary(text)
    assert result["sections"] == {
        "achieved": "Implemented summary parsing.\n#14 is referenced at line start.",
        "approach": "Direct.",
        "tried": "None.",
        "issues": "None.",
    }
    assert result["problems"] == []


def test_fenced_code_blocks_do_not_match_or_close_headings() -> None:
    text = _summary(
        achieved=(
            "```inline``` code at line start does not open a fence.\n"
            "```markdown\n## Approach and why\nExample inside fence.\n```"
        ),
        approach="Tracked tilde fences too:\n~~~\n## Not a heading\n~~~",
    )
    result = parse_summary(text)
    assert "## Approach and why" in (result["sections"]["achieved"] or "")
    assert "## Not a heading" in (result["sections"]["approach"] or "")
    assert result["problems"] == []


def test_duplicate_heading_keeps_first_and_closes_section() -> None:
    text = "## What was achieved\nFirst body.\n\n" + _summary(achieved="Duplicate body.")
    result = parse_summary(text)
    assert result["sections"] == {
        "achieved": "First body.",
        "approach": "Direct.",
        "tried": "None.",
        "issues": "None.",
    }
    assert result["problems"] == []


def test_crlf_line_endings() -> None:
    result = parse_summary(_summary().replace("\n", "\r\n"))
    assert result == {
        "schema": "refinery.summary/1",
        "sections": {
            "achieved": "Done.",
            "approach": "Direct.",
            "tried": "None.",
            "issues": "None.",
        },
        "problems": [],
    }


def test_cli_stdin() -> None:
    sample = (FIXTURES_DIR / "complete.md").read_text(encoding="utf-8")
    expected = json.loads((FIXTURES_DIR / "complete.expected.json").read_text(encoding="utf-8"))
    proc = _run_cli("parse-summary", "-", input_text=sample)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert json.loads(proc.stdout) == expected


def test_cli_missing_file_and_unreadable_inputs_exit_2(tmp_path: Path) -> None:
    missing_proc = _run_cli("parse-summary", str(tmp_path / "does_not_exist.md"))
    assert missing_proc.returncode == 2
    assert missing_proc.stdout == ""
    assert missing_proc.stderr.strip() != ""

    dir_proc = _run_cli("parse-summary", str(tmp_path))
    assert dir_proc.returncode == 2
    assert dir_proc.stdout == ""
    assert dir_proc.stderr.strip() != ""

    bad_utf8 = tmp_path / "bad.md"
    bad_utf8.write_bytes(b"\xff\xfe## What was achieved\n")
    utf8_proc = _run_cli("parse-summary", str(bad_utf8))
    assert utf8_proc.returncode == 2
    assert utf8_proc.stdout == ""
    assert utf8_proc.stderr.strip() != ""

    stdin_utf8_proc = _run_cli("parse-summary", "-", input_bytes=b"\xff\xfe## What was achieved\n")
    assert stdin_utf8_proc.returncode == 2
    assert stdin_utf8_proc.stdout == b""
    assert stdin_utf8_proc.stderr.strip() != b""


def test_cli_bad_arguments_exit_2() -> None:
    proc = _run_cli("parse-summary")
    assert proc.returncode == 2
    assert proc.stdout == ""
    assert proc.stderr.strip() != ""
