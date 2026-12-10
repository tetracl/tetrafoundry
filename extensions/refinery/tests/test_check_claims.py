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
    draft_path = FIXTURES_DIR / "draft.md"
    facts_path = FIXTURES_DIR / "facts.json"
    records_path = FIXTURES_DIR / "records.json"
    expected_path = FIXTURES_DIR / "expected.json"
    for path in (draft_path, facts_path, records_path, expected_path):
        assert path.is_file(), f"missing fixture file: {path}"

    proc = subprocess.run(
        [
            tf_refinery_bin(),
            "check-claims",
            str(draft_path),
            "--facts",
            str(facts_path),
            "--records",
            str(records_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    expected_code = 0 if all(claim["resolved"] for claim in expected["claims"]) else 1
    assert proc.returncode == expected_code, f"exited {proc.returncode}: {proc.stderr}"
    assert proc.stderr == ""

    payload = json.loads(proc.stdout)
    assert payload["schema"] == "refinery.claims/1"
    assert payload == expected

    facts_doc = json.loads(facts_path.read_text(encoding="utf-8"))
    assert 2.0937 in facts_doc["facts"].values()
    resolved_by_claim = {(c["kind"], c["text"]): c["resolved"] for c in payload["claims"]}
    assert resolved_by_claim[("number", "2.1x")] is True
    assert resolved_by_claim[("number", "2.3x")] is False
