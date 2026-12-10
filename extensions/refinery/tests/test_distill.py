"""Acceptance tests for tf-refinery distill (M2 A11, A12)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "distill"


def _distill_cmd() -> list[str]:
    candidates, facts = FIXTURES_DIR / "candidates.json", FIXTURES_DIR / "facts.json"
    assert candidates.is_file() and facts.is_file()
    return [tf_refinery_bin(), "distill", str(candidates), "--facts", str(facts)]


@pytest.mark.skip(reason="pending M2.T6")
def test_m2_distill_routing_fixtures() -> None:
    """A11: tf-refinery distill produces expected main, appendix, and dropped lists."""
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))
    cands = json.loads((FIXTURES_DIR / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    assert len(cands) > 8
    assert sum(1 for c in cands if c.get("changes_decision") == "yes" and c.get("affects")) > 5

    proc = subprocess.run(_distill_cmd(), capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["schema"] == "refinery.routing/1" and payload == expected
    assert len(payload["main"]) == 5 and len(payload["appendix"]) == 3
    assert len(payload["dropped"]) >= 1 and set(payload["dropped"]) <= set(payload["reasons"])


@pytest.mark.skip(reason="pending M2.T6")
def test_m2_distill_byte_identical() -> None:
    """A12: repeated runs of tf-refinery distill print byte-identical output across hash seeds."""
    cmd = _distill_cmd()
    runs = [
        subprocess.run(
            cmd, capture_output=True, env={**os.environ, "PYTHONHASHSEED": s}, check=False
        )
        for s in ("0", "1", "4242")
    ]
    assert all(r.returncode == 0 and r.stderr == b"" for r in runs)
    assert runs[0].stdout == runs[1].stdout == runs[2].stdout
    assert json.loads(runs[0].stdout.decode("utf-8"))["schema"] == "refinery.routing/1"
