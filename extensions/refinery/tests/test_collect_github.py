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
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
LIST_TYPES = {"issues", "pulls", "agents_md"}


def _collect_json(cache_dir: Path, log_path: Path) -> dict[str, Any]:
    vault, fake_bin = FIXTURES_DIR / "vault", FIXTURES_DIR / "bin"
    assert vault.is_dir() and (fake_bin / "gh").is_file() and os.access(fake_bin / "gh", os.X_OK)
    gh_cfg = cache_dir.parent / "gh_config"
    gh_cfg.mkdir(parents=True, exist_ok=True)
    skip = {"GITHUB_TOKEN", "REFINERY_MACHINE"}
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GH_") and k not in skip},
        "PATH": f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
        "REFINERY_VAULT": str(vault),
        "REFINERY_CACHE_DIR": str(cache_dir),
        "GH_CONFIG_DIR": str(gh_cfg),
        "FAKE_GH_FIXTURES": str(FIXTURES_DIR),
        "FAKE_GH_LOG": str(log_path),
    }
    cmd = [tf_refinery_bin(), "collect", "github", "--project", "example"]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    return json.loads(proc.stdout)


def _strip_collected(doc: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in doc.items() if k != "collected"}


@pytest.mark.skip(reason="pending M2.T2")
def test_m2_collect_github_records(tmp_path: Path) -> None:
    """A3: tf-refinery collect github prints expected refinery.records/1 on recorded fixtures."""
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))
    payload = _collect_json(tmp_path / "cache", tmp_path / "gh.jsonl")
    assert payload["schema"] == "refinery.records/1"
    assert isinstance(payload.get("collected"), str) and UTC_RE.match(payload["collected"])
    assert _strip_collected(payload) == _strip_collected(expected)


@pytest.mark.skip(reason="pending M2.T3")
def test_m2_collect_github_cache_requests(tmp_path: Path) -> None:
    """A4: second collect github makes at most one list request per object type."""
    cache_dir, log1, log2 = tmp_path / "cache", tmp_path / "run1.jsonl", tmp_path / "run2.jsonl"
    p1, p2 = _collect_json(cache_dir, log1), _collect_json(cache_dir, log2)
    assert _strip_collected(p1) == _strip_collected(p2)
    calls1 = [json.loads(ln) for ln in log1.read_text(encoding="utf-8").splitlines() if ln.strip()]
    calls2 = [json.loads(ln) for ln in log2.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(calls1) > len(calls2) > 0 and {c["kind"] for c in calls2} <= {"list"}
    counts = Counter(c["object_type"] for c in calls2)
    assert set(counts) <= LIST_TYPES and all(n <= 1 for n in counts.values())


@pytest.mark.skip(reason="pending M2.T2")
def test_m2_collect_github_unparsed_review_lines(tmp_path: Path) -> None:
    """A5: unparsed review lines are skipped and counted in unparsed_review_lines."""
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))
    payload = _collect_json(tmp_path / "cache", tmp_path / "gh.jsonl")
    assert payload["schema"] == "refinery.records/1"
    assert (
        isinstance(payload["unparsed_review_lines"], int) and payload["unparsed_review_lines"] > 0
    )
    assert payload["unparsed_review_lines"] == expected["unparsed_review_lines"]
    assert [t["reviews"] for t in payload["tasks"]] == [t["reviews"] for t in expected["tasks"]]
