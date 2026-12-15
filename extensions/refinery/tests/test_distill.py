"""Acceptance tests for tf-refinery distill (M2 A11, A12)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
from refinery.claims import ClaimsToolError
from refinery.distill import (
    DistillInputError,
    distill_candidates,
    load_candidates,
    validate_candidates,
)

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "distill"


def _distill_cmd() -> list[str]:
    candidates, facts = FIXTURES_DIR / "candidates.json", FIXTURES_DIR / "facts.json"
    assert candidates.is_file() and facts.is_file()
    return [tf_refinery_bin(), "distill", str(candidates), "--facts", str(facts)]


def _qualifies(
    cand: dict[str, Any], facts: dict[str, Any], noise: dict[str, Any]
) -> tuple[bool, bool]:
    ev = cand.get("evidence") or []
    valid = bool(
        cand.get("affects") and ev and all(h.startswith("fact:") and h[5:] in facts for h in ev)
    )
    ek = cand.get("effect_key")
    sig = ek is None or (ek in facts and abs(facts[ek]) > (noise.get(ek) or 0))
    return valid, valid and cand.get("changes_decision") == "yes" and sig


def test_m2_distill_routing_fixtures() -> None:
    """A11: tf-refinery distill produces expected main, appendix, and dropped lists."""
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))
    cands = json.loads((FIXTURES_DIR / "candidates.json").read_text(encoding="utf-8"))["candidates"]
    fdoc = json.loads((FIXTURES_DIR / "facts.json").read_text(encoding="utf-8"))
    flags = [_qualifies(c, fdoc["facts"], fdoc["noise"]) for c in cands]
    assert sum(m for _, m in flags) > 5 and (sum(v for v, _ in flags) - 5) > 3

    proc = subprocess.run(_distill_cmd(), capture_output=True, text=True, check=False)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["schema"] == "refinery.routing/1" and payload == expected
    assert len(payload["main"]) == 5 and len(payload["appendix"]) == 3
    assert len(payload["dropped"]) >= 1 and set(payload["dropped"]) <= set(payload["reasons"])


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


def _fact_sheet(
    facts: dict[str, Any],
    noise: dict[str, Any] | None = None,
    figures: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "schema": "refinery.facts/1",
        "id": "fs-1",
        "project": "example",
        "created": "2026-12-10T07:00:00Z",
        "source": "bench",
        "facts": facts,
        "noise": {} if noise is None else noise,
        "figures": [] if figures is None else figures,
    }


def _cand(
    cid: str,
    *,
    affects: list[str] | None = None,
    changes_decision: str = "yes",
    effect_key: str | None = None,
    evidence: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": cid,
        "text": f"Point {cid}.",
        "affects": ["perf"] if affects is None else affects,
        "changes_decision": changes_decision,
        "effect_key": effect_key,
        "evidence": ["fact:anchor"] if evidence is None else evidence,
    }


def test_distill_ranking_tiers_boundary_and_order_invariance() -> None:
    """All five ranking tiers, exact ties, huge ints, boundary == noise, and order invariance."""
    sheet = _fact_sheet(
        facts={
            "anchor": 1.0,
            "z_hi": -5,
            "z_lo": 2,
            "huge": 10**400,
            "tie_a": 0.3,
            "tie_b": 0.6,
            "boundary": 0.5,
            "n_hi": 4.0,
            "n_lo": 1.5,
            "n_omit": 2.5,
            "zero": 0.0,
            "flag": True,
            "label": "lu",
        },
        noise={
            "anchor": 0.1,
            "z_hi": 0,
            "z_lo": 0,
            "huge": 10**399,
            "tie_a": 0.1,
            "tie_b": 0.2,
            "boundary": 0.5,
            "n_hi": None,
            "n_lo": None,
            "zero": 0.0,
        },
    )
    cands = [
        _cand("t5-zero", effect_key="zero"),
        _cand("t5-bool", effect_key="flag"),
        _cand("t5-str", effect_key="label"),
        _cand("t5-missing", effect_key="not_in_facts"),
        _cand("t4-b", effect_key=None),
        _cand("t4-a", effect_key=None),
        _cand("t3-omit", effect_key="n_omit"),
        _cand("t3-hi", effect_key="n_hi"),
        _cand("t3-lo", effect_key="n_lo"),
        _cand("t2-boundary", effect_key="boundary"),
        _cand("t2-tie-b", effect_key="tie_b"),
        _cand("t2-tie-a", effect_key="tie_a"),
        _cand("t2-huge", effect_key="huge"),
        _cand("t1-lo", effect_key="z_lo"),
        _cand("t1-hi", effect_key="z_hi"),
    ]
    res = distill_candidates({"schema": "refinery.candidates/1", "candidates": cands}, [sheet])
    assert res["main"] == ["t1-hi", "t1-lo", "t2-huge", "t2-tie-a", "t2-tie-b"]
    assert res["appendix"] == ["t2-boundary", "t3-hi", "t3-omit"]
    assert res["dropped"] == ["t3-lo", "t4-a", "t4-b", "t5-bool", "t5-missing", "t5-str", "t5-zero"]
    assert all(r == "appendix capacity exceeded" for r in res["reasons"].values())

    rev = {"schema": "refinery.candidates/1", "candidates": list(reversed(cands))}
    assert distill_candidates(rev, [sheet]) == res

    tier45 = [
        _cand("z-missing", effect_key="not_in_facts"),
        _cand("a-zero", effect_key="zero"),
        _cand("m-none", changes_decision="no", effect_key=None),
    ]
    r45 = distill_candidates({"schema": "refinery.candidates/1", "candidates": tier45}, [sheet])
    assert r45["main"] == [] and r45["appendix"] == ["m-none", "a-zero", "z-missing"]
    assert distill_candidates({"schema": "refinery.candidates/1", "candidates": []}, [sheet]) == {
        "schema": "refinery.routing/1",
        "main": [],
        "appendix": [],
        "dropped": [],
        "reasons": {},
    }


def test_distill_evidence_handles_records_git_and_multi_facts(tmp_path: Path) -> None:
    """Resolves all handle kinds, multi-facts precedence, and combined drop reasons."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    for git_args in (
        ["init", "-q"],
        ["config", "user.email", "test@example.com"],
        ["config", "user.name", "Test"],
        ["add", "src.py"],
        ["commit", "-q", "-m", "init"],
    ):
        subprocess.run(["git", "-C", str(repo), *git_args], check=True)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--short=8", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    (repo / "untracked.py").write_text("z = 3\n", encoding="utf-8")

    fdir = tmp_path / "facts_dir"
    (fdir / "figs").mkdir(parents=True)
    (fdir / "figs" / "plot.svg").write_text("<svg/>", encoding="utf-8")

    s1 = _fact_sheet({"dup": 0.1, "anchor": 1.0}, {"dup": 0.5}, figures=["figs/plot.svg"])
    s2 = _fact_sheet({"dup": 10.0, "extra": 3.0}, {"dup": 0.1, "extra": 0.5})
    records = {
        "schema": "refinery.records/1",
        "project": "example",
        "milestones": [],
        "tasks": [{"id": "M2.T6", "issue": 44, "pr": {"number": 50}}],
        "explorations": [],
        "decisions": [{"issue": 10, "adr": "ADR-0001"}],
    }
    cands = [
        _cand(
            "ok-all",
            effect_key="extra",
            evidence=[
                "pr:50",
                "issue:44",
                "adr:0001",
                "fig:figs/plot.svg",
                f"commit:{sha}",
                "file:src.py:2",
                "run:run-1",
            ],
        ),
        _cand("dup-first-wins", effect_key="dup", evidence=["fact:dup"]),
        _cand("untracked", effect_key=None, evidence=["file:untracked.py", f"commit:{sha}"]),
        _cand("both-bad", affects=[], evidence=[]),
        _cand("multi-unres", affects=[], evidence=["pr:999", "fact:nope", "pr:999"]),
    ]
    res = distill_candidates(
        {"schema": "refinery.candidates/1", "candidates": cands},
        [s1, s2],
        records,
        base_dir=repo,
        runs={"run-1"},
        fact_dirs=[(s1, fdir)],
    )
    assert res["main"] == ["ok-all"] and res["appendix"] == ["dup-first-wins"]
    assert res["dropped"] == ["both-bad", "multi-unres", "untracked"]
    assert res["reasons"] == {
        "both-bad": "empty affects; no evidence",
        "multi-unres": "empty affects; unresolved evidence: fact:nope, pr:999",
        "untracked": "unresolved evidence: file:untracked.py",
    }


def test_load_and_validate_candidates_errors(tmp_path: Path) -> None:
    """Candidate loader and validator reject malformed JSON, bad schemas, and duplicate IDs."""
    c1 = _cand("c1")
    valid_doc = {"schema": "refinery.candidates/1", "candidates": [c1]}
    bom_file = tmp_path / "bom.json"
    bom_file.write_bytes(b"\xef\xbb\xbf" + json.dumps(valid_doc).encode("utf-8"))
    assert load_candidates(bom_file) == valid_doc

    def _wrap(items: Any) -> dict[str, Any]:
        return {"schema": "refinery.candidates/1", "candidates": items}

    bad_docs: list[Any] = [
        [],
        {"schema": "refinery.candidates/2", "candidates": []},
        {"schema": "refinery.candidates/1"},
        {**valid_doc, "extra": 1},
        _wrap("not-a-list"),
        _wrap(["not-an-object"]),
        _wrap([{k: v for k, v in c1.items() if k != "text"}]),
        _wrap([{**c1, "extra": 1}]),
        _wrap([c1, c1]),
        _wrap([{**c1, "id": " c1 "}]),
        _wrap([{**c1, "id": ""}]),
        _wrap([{**c1, "text": "   "}]),
        _wrap([{**c1, "affects": [""]}]),
        _wrap([{**c1, "changes_decision": "maybe"}]),
        _wrap([{**c1, "changes_decision": True}]),
        _wrap([{**c1, "effect_key": ""}]),
        _wrap([{**c1, "effect_key": "a b"}]),
        _wrap([{**c1, "evidence": ["  "]}]),
    ]
    for bad in bad_docs:
        with pytest.raises(DistillInputError):
            validate_candidates(bad)

    for name, raw in (
        ("dup.json", '{"schema":"refinery.candidates/1","schema":"x","candidates":[]}'),
        ("nan.json", '{"schema":"refinery.candidates/1","candidates":NaN}'),
    ):
        p = tmp_path / name
        p.write_text(raw, encoding="utf-8")
        with pytest.raises(DistillInputError):
            load_candidates(p)
    with pytest.raises(DistillInputError):
        load_candidates(tmp_path / "missing.json")


def test_distill_cli_records_multiple_facts_and_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLI supports --records and --facts, exits 2 on bad inputs, and exits 1 if git missing."""
    bin_path = tf_refinery_bin()
    f1, f2 = tmp_path / "f1.json", tmp_path / "f2.json"
    recs, cands = tmp_path / "records.json", tmp_path / "candidates.json"

    f1.write_text(json.dumps(_fact_sheet({"a": 2.0}, {"a": 0.5})), encoding="utf-8")
    f2.write_text(json.dumps(_fact_sheet({"b": 4.0}, {"b": 0.5})), encoding="utf-8")
    recs.write_text(
        json.dumps(
            {
                "schema": "refinery.records/1",
                "project": "example",
                "milestones": [],
                "tasks": [{"id": "M2.T6", "issue": 44, "pr": {"number": 51}}],
                "explorations": [],
                "decisions": [],
            }
        ),
        encoding="utf-8",
    )
    cands.write_text(
        json.dumps(
            {
                "schema": "refinery.candidates/1",
                "candidates": [
                    _cand("c-a", effect_key="a", evidence=["fact:a", "pr:51"]),
                    _cand("c-b", effect_key="b", evidence=["fact:b", "issue:44"]),
                ],
            }
        ),
        encoding="utf-8",
    )

    cmd = [bin_path, "distill", str(cands), "--facts", str(f1), "--facts", str(f2)]
    proc = subprocess.run([*cmd, "--records", str(recs)], capture_output=True, text=True)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    assert json.loads(proc.stdout) == {
        "schema": "refinery.routing/1",
        "main": ["c-b", "c-a"],
        "appendix": [],
        "dropped": [],
        "reasons": {},
    }

    bad = subprocess.run(
        [bin_path, "distill", str(tmp_path / "nope.json"), "--facts", str(f1)],
        capture_output=True,
        text=True,
    )
    assert bad.returncode == 2 and "tf-refinery distill:" in bad.stderr

    commit_cands = tmp_path / "commit_cands.json"
    commit_cands.write_text(
        json.dumps(
            {
                "schema": "refinery.candidates/1",
                "candidates": [_cand("c-g", evidence=["commit:abcdef12"])],
            }
        ),
        encoding="utf-8",
    )
    no_git = subprocess.run(
        [bin_path, "distill", str(commit_cands), "--facts", str(f1)],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": ""},
    )
    assert no_git.returncode == 1 and "git" in no_git.stderr

    monkeypatch.setattr("shutil.which", lambda _name: None)
    with pytest.raises(ClaimsToolError, match="git"):
        distill_candidates(load_candidates(commit_cands), [_fact_sheet({})], base_dir=tmp_path)
