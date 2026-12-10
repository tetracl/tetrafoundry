"""Acceptance tests for tf-refinery check-claims (M2 A6)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "check_claims"


@pytest.mark.skip(reason="pending M2.T4")
def test_m2_check_claims_fixtures() -> None:
    """A6: check-claims matches expected resolutions, including 2.1x vs 2.3x against 2.0937."""
    draft, facts = FIXTURES_DIR / "draft.md", FIXTURES_DIR / "facts.json"
    records, expected_path = FIXTURES_DIR / "records.json", FIXTURES_DIR / "expected.json"
    assert all(p.is_file() for p in (draft, facts, records, expected_path))

    cmd = [
        tf_refinery_bin(),
        "check-claims",
        str(draft),
        "--facts",
        str(facts),
        "--records",
        str(records),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 1, f"expected exit 1 (unresolved 2.3x), got {proc.returncode}"
    payload = json.loads(proc.stdout)
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "refinery.claims/1" and payload == expected

    facts_map = json.loads(facts.read_text(encoding="utf-8"))["facts"]
    keys_20937 = {k for k, v in facts_map.items() if v == 2.0937}
    assert keys_20937 and 2.1 not in facts_map.values()
    by_claim = {(c["kind"], c["text"]): c for c in payload["claims"]}
    assert by_claim[("number", "2.1x")]["resolved"] is True
    assert any(k in str(by_claim[("number", "2.1x")]["source"] or "") for k in keys_20937)
    assert by_claim[("number", "2.3x")]["resolved"] is False
