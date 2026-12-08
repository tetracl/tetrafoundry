"""Acceptance tests for tf-refinery parse-summary (M1 A6)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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
    resolved = str(candidate) if candidate.exists() else shutil.which("tf-refinery")
    assert resolved is not None, "tf-refinery command not found in environment"
    return resolved


@pytest.mark.skip(reason="pending M1.T2")
def test_m1_parse_summary_fixtures() -> None:
    """A6: tf-refinery parse-summary matches expected problems for all 8 fixture descriptions."""
    exe = _tf_refinery_bin()
    assert len(FIXTURE_CASES) == 8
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
