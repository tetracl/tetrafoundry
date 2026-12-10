"""Acceptance tests for tf-refinery distill (M2 A11, A12)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "distill"


def _distill_args() -> list[str]:
    candidates = FIXTURES_DIR / "candidates.json"
    facts = FIXTURES_DIR / "facts.json"
    records = FIXTURES_DIR / "records.json"
    for path in (candidates, facts, records):
        assert path.is_file(), f"missing fixture file: {path}"
    return [
        tf_refinery_bin(),
        "distill",
        str(candidates),
        "--facts",
        str(facts),
        "--records",
        str(records),
    ]


@pytest.mark.skip(reason="pending M2.T6")
def test_m2_distill_routing_fixtures() -> None:
    """A11: tf-refinery distill produces expected main, appendix, and dropped lists."""
    expected_path = FIXTURES_DIR / "expected.json"
    assert expected_path.is_file(), f"missing expected file: {expected_path}"

    proc = subprocess.run(_distill_args(), capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"exited {proc.returncode}: {proc.stderr}"
    assert proc.stderr == ""

    payload = json.loads(proc.stdout)
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "refinery.routing/1"
    assert len(payload["main"]) <= 5
    assert len(payload["appendix"]) <= 3
    assert payload == expected


@pytest.mark.skip(reason="pending M2.T6")
def test_m2_distill_byte_identical() -> None:
    """A12: two runs of tf-refinery distill on the same inputs print byte-identical output."""
    cmd = _distill_args()
    first = subprocess.run(cmd, capture_output=True, check=False)
    second = subprocess.run(cmd, capture_output=True, check=False)
    assert first.returncode == 0, f"run 1 exited {first.returncode}: {first.stderr!r}"
    assert second.returncode == 0, f"run 2 exited {second.returncode}: {second.stderr!r}"
    assert first.stderr == b""
    assert second.stderr == b""
    assert first.stdout == second.stdout
    assert json.loads(first.stdout.decode("utf-8"))["schema"] == "refinery.routing/1"
