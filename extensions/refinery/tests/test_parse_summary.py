"""Acceptance tests for tf-refinery parse-summary (M1 A6)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from refinery.summary import AGENT_SESSION_FOOTER, MAX_SECTION_CHARS, parse_summary

from tests._helpers import tf_refinery_bin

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


def test_m1_parse_summary_fixtures() -> None:
    """A6: tf-refinery parse-summary matches expected problems for all 8 fixture descriptions."""
    exe = tf_refinery_bin()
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
    *args: str,
    input_text: str | None = None,
    input_bytes: bytes | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    exe = tf_refinery_bin()
    if input_bytes is not None:
        return subprocess.run(
            [exe, *args], input=input_bytes, capture_output=True, env=env, check=False
        )
    return subprocess.run(
        [exe, *args], input=input_text, capture_output=True, text=True, env=env, check=False
    )


def test_section_601_chars_fixture_is_exact_length() -> None:
    expected = json.loads(
        (FIXTURES_DIR / "section_601_chars.expected.json").read_text(encoding="utf-8")
    )
    assert len(expected["sections"]["achieved"]) == MAX_SECTION_CHARS + 1


def test_empty_input_reports_all_missing() -> None:
    result = parse_summary("")
    assert result["schema"] == "refinery.summary/1"
    assert result["sections"] == {"achieved": None, "approach": None, "tried": None, "issues": None}
    assert result["problems"] == [
        {"section": k, "kind": "missing"} for k in ("achieved", "approach", "tried", "issues")
    ]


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


@pytest.mark.parametrize(
    ("order", "expected_missing"),
    [
        (("achieved", "tried", "approach", "issues"), ["tried"]),
        (("issues", "achieved", "approach", "tried"), ["issues"]),
        (("approach", "tried", "issues", "achieved"), ["achieved"]),
        (("issues", "tried", "approach", "achieved"), ["approach", "tried", "issues"]),
    ],
)
def test_wrong_order_reported_as_missing(
    order: tuple[str, ...], expected_missing: list[str]
) -> None:
    blocks = {
        "achieved": "## What was achieved\nDone.",
        "approach": "## Approach and why\nDirect.",
        "tried": "## Tried and dropped\nNone.",
        "issues": "## Known issues and risks\nNone.",
    }
    result = parse_summary("\n\n".join(blocks[k] for k in order) + "\n")
    for key in expected_missing:
        assert result["sections"][key] is None
    for key in set(blocks) - set(expected_missing):
        assert result["sections"][key] is not None
    assert result["problems"] == [{"section": k, "kind": "missing"} for k in expected_missing]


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
        achieved="```markdown\n## Approach and why\nExample inside fence.\n```",
        approach="Tracked tilde fences too:\n~~~\n## Not a heading\n~~~",
    )
    result = parse_summary(text)
    assert "## Approach and why" in (result["sections"]["achieved"] or "")
    assert "## Not a heading" in (result["sections"]["approach"] or "")
    assert result["problems"] == []


def test_inline_triple_backticks_do_not_open_fence() -> None:
    result = parse_summary(_summary(achieved="```inline``` code at line start."))
    assert result["sections"]["achieved"] == "```inline``` code at line start."
    assert result["sections"]["approach"] == "Direct."
    assert result["problems"] == []


def test_list_and_blockquote_fenced_code_blocks() -> None:
    list_text = _summary(
        achieved="- Script:\n- ```python\n  # comment\n  x = 1\n  ```\n  ### subheading",
        approach="10. ```python\n    y = 2\n    ```\n\n- ```python\n  unclosed in list",
        tried="> ```python\n> ## Not a heading\n> ```\n\n> ```python\n> unclosed in blockquote",
        issues="None.",
    )
    result = parse_summary(list_text)
    assert "# comment" in (result["sections"]["achieved"] or "")
    assert "### subheading" not in (result["sections"]["achieved"] or "")
    assert "y = 2" in (result["sections"]["approach"] or "")
    assert "unclosed in list" in (result["sections"]["approach"] or "")
    assert "## Not a heading" in (result["sections"]["tried"] or "")
    assert "unclosed in blockquote" in (result["sections"]["tried"] or "")
    assert result["sections"]["issues"] == "None."
    assert result["problems"] == []


def test_html_comments_do_not_match_headings() -> None:
    text = "<!--\n## What was achieved\n-->\n" + _summary(achieved="Real body.")
    result = parse_summary(text)
    assert result["sections"]["achieved"] == "Real body."
    assert result["problems"] == []


def test_html_comments_inside_sections_stripped() -> None:
    comment_only = _summary(
        achieved="<!-- TODO -->",
        approach="<!--\nplaceholder\n-->",
        tried=f"None.\n<!-- {'x' * 700} -->",
        issues="```html\n<!-- kept inside fence -->\n```",
    )
    result = parse_summary(comment_only)
    assert result["sections"]["achieved"] == ""
    assert result["sections"]["approach"] == ""
    assert result["sections"]["tried"] == "None."
    assert "<!-- kept inside fence -->" in (result["sections"]["issues"] or "")
    assert result["problems"] == [
        {"section": "achieved", "kind": "empty"},
        {"section": "approach", "kind": "empty"},
    ]


def test_agent_session_footer_stripped() -> None:
    with_footer = _summary(issues=f"None.\n\n{AGENT_SESSION_FOOTER}")
    res = parse_summary(with_footer)
    assert res["sections"]["issues"] == "None."
    assert res["problems"] == []

    only_footer = _summary(issues=f"\n{AGENT_SESSION_FOOTER}\n")
    empty_res = parse_summary(only_footer)
    assert empty_res["sections"]["issues"] == ""
    assert empty_res["problems"] == [{"section": "issues", "kind": "empty"}]

    exact_600 = "x" * MAX_SECTION_CHARS
    boundary_res = parse_summary(_summary(issues=f"{exact_600}\n\n{AGENT_SESSION_FOOTER}"))
    assert boundary_res["sections"]["issues"] == exact_600
    assert boundary_res["problems"] == []

    fenced_footer = _summary(issues=f"```\n{AGENT_SESSION_FOOTER}\n```")
    fenced_res = parse_summary(fenced_footer)
    assert AGENT_SESSION_FOOTER in (fenced_res["sections"]["issues"] or "")
    assert fenced_res["problems"] == []


def test_agent_session_footer_drops_trailing_attribution_adr_0002() -> None:
    """ADR-0002: standalone footer closes the active K1 section, excluding trailing attribution."""
    trailing = f"None.\n\n{AGENT_SESSION_FOOTER}\n\nGenerated with Example Tool\n"
    res = parse_summary(_summary(issues=trailing))
    assert res["sections"]["issues"] == "None."
    assert res["problems"] == []

    empty_trailing = f"\n{AGENT_SESSION_FOOTER}\nCo-Authored-By: Tool <tool@example.invalid>\n"
    empty_res = parse_summary(_summary(issues=empty_trailing))
    assert empty_res["sections"]["issues"] == ""
    assert empty_res["problems"] == [{"section": "issues", "kind": "empty"}]

    exact_600 = "x" * MAX_SECTION_CHARS
    boundary = f"{exact_600}\n\n{AGENT_SESSION_FOOTER}\nTrailing signature line.\n"
    boundary_res = parse_summary(_summary(issues=boundary))
    assert boundary_res["sections"]["issues"] == exact_600
    assert boundary_res["problems"] == []

    fenced = f"```\n{AGENT_SESSION_FOOTER}\nkept inside fence\n```"
    fenced_res = parse_summary(_summary(issues=fenced))
    assert "kept inside fence" in (fenced_res["sections"]["issues"] or "")
    assert fenced_res["problems"] == []


def test_duplicate_heading_keeps_first_and_closes_section() -> None:
    result = parse_summary("## What was achieved\nFirst body.\n\n" + _summary(achieved="Second."))
    assert result["sections"] == {
        "achieved": "First body.",
        "approach": "Direct.",
        "tried": "None.",
        "issues": "None.",
    }
    assert result["problems"] == []


def test_crlf_line_endings() -> None:
    result = parse_summary(_summary().replace("\n", "\r\n"))
    assert result["sections"] == {
        "achieved": "Done.",
        "approach": "Direct.",
        "tried": "None.",
        "issues": "None.",
    }
    assert result["problems"] == []


def test_cli_stdin() -> None:
    sample = (FIXTURES_DIR / "complete.md").read_text(encoding="utf-8")
    expected = json.loads((FIXTURES_DIR / "complete.expected.json").read_text(encoding="utf-8"))
    proc = _run_cli("parse-summary", "-", input_text=sample)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert json.loads(proc.stdout) == expected


def test_cli_errors_exit_2(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "bad.md"
    bad_utf8.write_bytes(b"\xff\xfe## What was achieved\n")
    for args in (
        ("parse-summary",),
        ("parse-summary", str(tmp_path / "does_not_exist.md")),
        ("parse-summary", str(tmp_path)),
        ("parse-summary", str(bad_utf8)),
    ):
        proc = _run_cli(*args)
        assert proc.returncode == 2
        assert proc.stdout == ""
        assert proc.stderr.strip() != ""

    stdin_utf8 = _run_cli("parse-summary", "-", input_bytes=b"\xff\xfe## What was achieved\n")
    assert stdin_utf8.returncode == 2
    assert stdin_utf8.stdout == b""
    assert stdin_utf8.stderr.strip() != b""


def test_cli_closed_stdin_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    from refinery.cli import main

    monkeypatch.setattr(sys, "stdin", None)
    assert main(["parse-summary", "-"]) == 2


def test_cli_non_ascii_c_locale_and_utf8_bom(tmp_path: Path) -> None:
    unicode_body = "Speedup α → 2.1x (error ≤ 1e-12)."
    bom_file = tmp_path / "bom_unicode.md"
    bom_file.write_bytes(b"\xef\xbb\xbf" + _summary(achieved=unicode_body).encode("utf-8"))

    env = {**os.environ, "LC_ALL": "C", "LANG": "C", "PYTHONUTF8": "0"}
    proc = _run_cli("parse-summary", str(bom_file), env=env)
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert proc.stdout.isascii()
    payload = json.loads(proc.stdout)
    assert payload["sections"]["achieved"] == unicode_body
    assert payload["problems"] == []

    stdin_proc = _run_cli(
        "parse-summary", "-", input_bytes=b"\xef\xbb\xbf" + _summary().encode("utf-8")
    )
    assert stdin_proc.returncode == 0
    assert json.loads(stdin_proc.stdout.decode("utf-8"))["problems"] == []
