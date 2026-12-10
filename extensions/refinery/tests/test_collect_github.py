"""Acceptance tests for tf-refinery collect github (M2 A3, A4, A5)."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "collect_github"
UTC_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _collect_json(cache_dir: Path, log_path: Path) -> dict[str, Any]:
    vault, fake_bin = FIXTURES_DIR / "vault", FIXTURES_DIR / "bin"
    assert vault.is_dir(), f"missing fixture vault: {vault}"
    assert (fake_bin / "gh").is_file(), f"missing fake gh shim: {fake_bin / 'gh'}"

    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
        "REFINERY_VAULT": str(vault),
        "REFINERY_CACHE_DIR": str(cache_dir),
        "FAKE_GH_FIXTURES": str(FIXTURES_DIR),
        "FAKE_GH_LOG": str(log_path),
    }
    proc = subprocess.run(
        [tf_refinery_bin(), "collect", "github", "--project", "example"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"exited {proc.returncode}: {proc.stderr}"
    assert proc.stderr == ""
    return json.loads(proc.stdout)


def _without_collected(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in payload.items() if k != "collected"}


def _read_gh_log(log_path: Path) -> list[dict[str, Any]]:
    assert log_path.is_file(), f"fake gh did not write request log: {log_path}"
    raw = log_path.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


@pytest.mark.skip(reason="pending M2.T2")
def test_m2_collect_github_records(tmp_path: Path) -> None:
    """A3: tf-refinery collect github prints expected refinery.records/1 on recorded fixtures."""
    expected_path = FIXTURES_DIR / "expected.json"
    assert expected_path.is_file(), f"missing expected file: {expected_path}"

    payload = _collect_json(tmp_path / "cache", tmp_path / "gh.jsonl")
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "refinery.records/1"
    assert isinstance(payload.get("collected"), str)
    assert UTC_TIMESTAMP_RE.match(payload["collected"]) is not None
    assert _without_collected(payload) == _without_collected(expected)


@pytest.mark.skip(reason="pending M2.T3")
def test_m2_collect_github_cache_requests(tmp_path: Path) -> None:
    """A4: second collect github makes at most one list request per object type."""
    cache_dir = tmp_path / "cache"
    log1, log2 = tmp_path / "run1.jsonl", tmp_path / "run2.jsonl"

    payload1 = _collect_json(cache_dir, log1)
    payload2 = _collect_json(cache_dir, log2)
    assert _without_collected(payload1) == _without_collected(payload2)

    calls1, calls2 = _read_gh_log(log1), _read_gh_log(log2)
    assert len(calls1) > len(calls2) > 0
    assert all(call.get("kind") != "detail" for call in calls2)
    counts = Counter(call["object_type"] for call in calls2)
    assert all(count <= 1 for count in counts.values())


@pytest.mark.skip(reason="pending M2.T2")
def test_m2_collect_github_unparsed_review_lines(tmp_path: Path) -> None:
    """A5: unparsed review lines are skipped and counted in unparsed_review_lines."""
    expected_path = FIXTURES_DIR / "expected.json"
    assert expected_path.is_file(), f"missing expected file: {expected_path}"

    payload = _collect_json(tmp_path / "cache", tmp_path / "gh.jsonl")
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    assert payload["schema"] == "refinery.records/1"
    assert isinstance(payload["unparsed_review_lines"], int)
    assert payload["unparsed_review_lines"] > 0
    assert payload["unparsed_review_lines"] == expected["unparsed_review_lines"]
    assert [t["reviews"] for t in payload["tasks"]] == [t["reviews"] for t in expected["tasks"]]
