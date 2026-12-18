"""Acceptance tests for tf-refinery distill (M2 A11, A12)."""

from __future__ import annotations

import json
import os
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import refinery.distill as distill_mod
from refinery.claims import ClaimsInputError, ClaimsToolError
from refinery.distill import (
    DistillInputError,
    distill_candidates,
    load_candidates,
    load_fact_sheet_exact,
    validate_candidates,
)

from tests._helpers import run_git, tf_refinery_bin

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

    # Isolated strict boundary: effect == noise (positive and negative) must NOT enter main.
    eq_sheet = _fact_sheet({"pos": 0.5, "neg": -0.5}, {"pos": 0.5, "neg": 0.5})
    eq_doc = {
        "schema": "refinery.candidates/1",
        "candidates": [
            _cand("eq-pos", effect_key="pos", evidence=["fact:pos"]),
            _cand("eq-neg", effect_key="neg", evidence=["fact:neg"]),
        ],
    }
    eq_res = distill_candidates(eq_doc, [eq_sheet])
    assert eq_res["main"] == [] and eq_res["appendix"] == ["eq-neg", "eq-pos"]

    # Isolated null and omitted noise: any |v| > 0 enters main; zero stays in appendix.
    unmeasured_sheet = _fact_sheet(
        {"null_nz": -0.25, "omit_nz": 0.25, "null_z": 0.0, "omit_z": 0.0},
        {"null_nz": None, "null_z": None},
    )
    unmeasured_res = distill_candidates(
        {
            "schema": "refinery.candidates/1",
            "candidates": [
                _cand("c-null-nz", effect_key="null_nz", evidence=["fact:null_nz"]),
                _cand("c-omit-nz", effect_key="omit_nz", evidence=["fact:omit_nz"]),
                _cand("c-null-z", effect_key="null_z", evidence=["fact:null_z"]),
                _cand("c-omit-z", effect_key="omit_z", evidence=["fact:omit_z"]),
            ],
        },
        [unmeasured_sheet],
    )
    assert unmeasured_res["main"] == ["c-null-nz", "c-omit-nz"]
    assert unmeasured_res["appendix"] == ["c-null-z", "c-omit-z"]

    assert distill_candidates({"schema": "refinery.candidates/1", "candidates": []}, [sheet]) == {
        "schema": "refinery.routing/1",
        "main": [],
        "appendix": [],
        "dropped": [],
        "reasons": {},
    }


def test_distill_evidence_handles_records_git_and_multi_facts(tmp_path: Path) -> None:
    """Resolves all handle kinds, duplicate-fact conflict checks, and safe drop reasons."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "src.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    run_git(repo, "init", "-q")
    run_git(repo, "config", "user.email", "test@example.com")
    run_git(repo, "config", "user.name", "Test")
    run_git(repo, "add", "src.py")
    run_git(
        repo,
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-q",
        "-m",
        "init",
    )
    sha1 = run_git(repo, "rev-parse", "--short=8", "HEAD").stdout.strip()
    (repo / "only_c2.py").write_text("k = 9\n", encoding="utf-8")
    run_git(repo, "add", "only_c2.py")
    run_git(
        repo,
        "-c",
        "commit.gpgsign=false",
        "-c",
        "core.hooksPath=/dev/null",
        "commit",
        "-q",
        "-m",
        "second",
    )
    sha2 = run_git(repo, "rev-parse", "--short=8", "HEAD").stdout.strip()
    (repo / "untracked.py").write_text("z = 3\n", encoding="utf-8")

    fdir = tmp_path / "facts_dir"
    (fdir / "figs").mkdir(parents=True)
    (fdir / "figs" / "plot.svg").write_text("<svg/>", encoding="utf-8")

    # Identical duplicate key ("shared": 1 vs 1.0, null vs omitted noise) is allowed & order-free.
    s1 = _fact_sheet({"shared": 1, "anchor": 1.0}, {"shared": None}, figures=["figs/plot.svg"])
    s2 = _fact_sheet({"shared": Decimal("1.0"), "extra": 3.0}, {"extra": 0.5})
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
                f"commit:{sha1}",
                "file:src.py:2",
                "run:run-1",
            ],
        ),
        _cand(
            "multi-commit-a",
            effect_key=None,
            evidence=[f"commit:{sha1}", f"commit:{sha2}", "file:only_c2.py"],
        ),
        _cand(
            "multi-commit-b",
            effect_key=None,
            evidence=[f"commit:{sha2}", f"commit:{sha1}", "file:only_c2.py"],
        ),
        _cand("shared-ok", effect_key="shared", evidence=["fact:shared"]),
        _cand("untracked", effect_key=None, evidence=["file:untracked.py", f"commit:{sha1}"]),
        _cand("both-bad", affects=[], evidence=[]),
        _cand("multi-unres", affects=[], evidence=["pr:999", "fact:nope", "pr:999"]),
        _cand("bad-digits", evidence=["pr:²", "issue:²", "file:src.py:²", "file:src.py:١\n"]),
        _cand(
            "unsafe-reasons",
            evidence=[
                "file:/home/example/private.txt",
                "file:/Users/example/secret.md",
                "token=EXAMPLE",
                "fact:ghp_1234567890abcdefghij",
                f"fact:metric_ghp_{'a' * 36}",
                f"fact:prefix_sk-{'a' * 20}",
                "fact:prefix_AKIAIOSFODNN7EXAMPLE",
                "fact:aK9xP2mQ7vL4nR8wZ1cB5tY",
            ],
        ),
    ]
    doc = {"schema": "refinery.candidates/1", "candidates": cands}
    res = distill_candidates(
        doc, [s1, s2], records, base_dir=repo, runs={"run-1"}, fact_dirs=[(s1, fdir)]
    )
    res_rev = distill_candidates(
        doc, [s2, s1], records, base_dir=repo, runs={"run-1"}, fact_dirs=[(s1, fdir)]
    )
    assert res == res_rev
    assert res["main"] == ["ok-all", "shared-ok", "multi-commit-a", "multi-commit-b"]
    assert res["appendix"] == []
    assert res["dropped"] == [
        "bad-digits",
        "both-bad",
        "multi-unres",
        "unsafe-reasons",
        "untracked",
    ]
    assert res["reasons"] == {
        "bad-digits": "unresolved evidence: file:<redacted>, issue:<redacted>, pr:<redacted>",
        "both-bad": "empty affects; no evidence",
        "multi-unres": "empty affects; unresolved evidence: fact:nope, pr:999",
        "unsafe-reasons": "unresolved evidence: <redacted>, fact:<redacted>, file:<redacted>",
        "untracked": "unresolved evidence: file:untracked.py",
    }

    # Conflicting duplicate keys across fact sheets (value, noise, null-vs-0, or type) raise.
    conflict_pairs = [
        (_fact_sheet({"k": 1.0}, {"k": 0.1}), _fact_sheet({"k": 2.0}, {"k": 0.1})),
        (_fact_sheet({"k": 1.0}, {"k": 0.1}), _fact_sheet({"k": 1.0}, {"k": 0.2})),
        (_fact_sheet({"k": 1.0}, {"k": 0}), _fact_sheet({"k": 1.0}, {"k": None})),
        (_fact_sheet({"k": 1}, {}), _fact_sheet({"k": True}, {})),
    ]
    for a, b in conflict_pairs:
        with pytest.raises(DistillInputError, match="conflicting duplicate fact key"):
            distill_candidates({"schema": "refinery.candidates/1", "candidates": []}, [a, b])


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
        _wrap([{**c1, "evidence": ["file:\ud800"]}]),
        _wrap([{**c1, "id": "bad\ud800"}]),
        _wrap([{**c1, "id": "/home/example/secret"}]),
        _wrap([{**c1, "id": "token=SECRET"}]),
        _wrap([{**c1, "id": f"id_ghp_{'a' * 20}"}]),
    ]
    for bad in bad_docs:
        with pytest.raises(DistillInputError) as exc_info:
            validate_candidates(bad)
        assert "/home/example/secret" not in str(exc_info.value)
        assert "token=SECRET" not in str(exc_info.value)

    dup_cand = tmp_path / "dup.json"
    dup_cand.write_text(
        '{"schema":"refinery.candidates/1","schema":"refinery.candidates/1","candidates":[]}',
        encoding="utf-8",
    )
    with pytest.raises(DistillInputError, match="duplicate JSON key"):
        load_candidates(dup_cand)

    nan_cand = tmp_path / "nan.json"
    nan_cand.write_text('{"schema":"refinery.candidates/1","candidates":[NaN]}', encoding="utf-8")
    with pytest.raises(DistillInputError, match="non-finite JSON constant"):
        load_candidates(nan_cand)

    with pytest.raises(DistillInputError) as missing_exc:
        load_candidates(tmp_path / "missing.json")
    assert str(tmp_path) not in str(missing_exc.value)

    bad_fact = tmp_path / "bad_fact.json"
    bad_fact.write_text(
        '{"schema":"refinery.facts/1","id":"x","project":"example",'
        '"created":"2026-12-10T00:00:00Z","source":"s","facts":{"a":-1e-500},'
        '"noise":{"a":-1e-500},"figures":[]}',
        encoding="utf-8",
    )
    with pytest.raises(ClaimsInputError):
        load_fact_sheet_exact(bad_fact)

    nan_fact = tmp_path / "nan_fact.json"
    nan_fact.write_text(
        '{"schema":"refinery.facts/1","id":"x","project":"example",'
        '"created":"2026-12-10T00:00:00Z","source":"s","facts":{"a":NaN},"noise":{},"figures":[]}',
        encoding="utf-8",
    )
    with pytest.raises(ClaimsInputError, match="non-finite JSON constant"):
        load_fact_sheet_exact(nan_fact)


def test_distill_hostname_invariance_and_handle_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Routing is independent of machine hostname and caches repeated handle lookups."""
    cands_doc = json.loads((FIXTURES_DIR / "candidates.json").read_text(encoding="utf-8"))
    facts_doc = load_fact_sheet_exact(FIXTURES_DIR / "facts.json")
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))

    for fake_host in ("laptop", "nonexistent", "existent", "xyz"):
        monkeypatch.setattr("socket.gethostname", lambda h=fake_host: h)
        assert distill_candidates(cands_doc, [facts_doc]) == expected

    # Twenty candidates sharing one evidence handle invoke EvidenceContext.resolve_handle once.
    calls = 0
    real_resolve = distill_mod.EvidenceContext.resolve_handle

    def _counting_resolve(self: Any, *args: Any, **kwargs: Any) -> str | None:
        nonlocal calls
        calls += 1
        return real_resolve(self, *args, **kwargs)

    monkeypatch.setattr(distill_mod.EvidenceContext, "resolve_handle", _counting_resolve)
    many = {"schema": "refinery.candidates/1", "candidates": [_cand(f"c-{i}") for i in range(20)]}
    distill_candidates(many, [_fact_sheet({"anchor": 1.0})])
    assert calls == 1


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

    for bad_args in (
        [str(tmp_path / "nope.json"), "--facts", str(f1)],
        [str(cands), "--facts", str(tmp_path / "missing_facts.json")],
        [str(cands), "--facts", str(f1), "--records", str(tmp_path / "missing_records.json")],
    ):
        bad = subprocess.run([bin_path, "distill", *bad_args], capture_output=True, text=True)
        assert bad.returncode == 2 and "tf-refinery distill:" in bad.stderr
        assert str(tmp_path) not in bad.stderr

    # Exact JSON decimal precision: 1.0000000000000001 > 1 routes to main end-to-end.
    prec_facts = tmp_path / "prec_facts.json"
    prec_facts.write_text(
        '{"schema":"refinery.facts/1","id":"p","project":"example",'
        '"created":"2026-12-10T07:00:00Z","source":"bench",'
        '"facts":{"tiny_delta":1.0000000000000001},"noise":{"tiny_delta":1},"figures":[]}',
        encoding="utf-8",
    )
    prec_cands = tmp_path / "prec_cands.json"
    prec_cands.write_text(
        json.dumps(
            {
                "schema": "refinery.candidates/1",
                "candidates": [
                    _cand("c-prec", effect_key="tiny_delta", evidence=["fact:tiny_delta"]),
                    _cand("c-super", effect_key=None, evidence=["pr:²"]),
                ],
            }
        ),
        encoding="utf-8",
    )
    prec_proc = subprocess.run(
        [bin_path, "distill", str(prec_cands), "--facts", str(prec_facts), "--records", str(recs)],
        capture_output=True,
        text=True,
    )
    assert prec_proc.returncode == 0 and prec_proc.stderr == "", prec_proc.stderr
    assert json.loads(prec_proc.stdout) == {
        "schema": "refinery.routing/1",
        "main": ["c-prec"],
        "appendix": [],
        "dropped": ["c-super"],
        "reasons": {"c-super": "unresolved evidence: pr:<redacted>"},
    }

    # Unpaired JSON surrogate in evidence exits 2 cleanly (no uncaught UnicodeEncodeError).
    surr_cands = tmp_path / "surr_cands.json"
    surr_cands.write_text(
        '{"schema":"refinery.candidates/1","candidates":[{"id":"s","text":"t","affects":["a"],'
        '"changes_decision":"yes","effect_key":null,"evidence":["file:\\ud800"]}]}',
        encoding="utf-8",
    )
    surr_proc = subprocess.run(
        [bin_path, "distill", str(surr_cands), "--facts", str(f1)],
        capture_output=True,
        text=True,
    )
    assert surr_proc.returncode == 2 and "tf-refinery distill:" in surr_proc.stderr

    # Conflicting duplicate fact key across --facts exits 2.
    f_conflict = tmp_path / "f_conflict.json"
    f_conflict.write_text(json.dumps(_fact_sheet({"a": 9.0}, {"a": 0.5})), encoding="utf-8")
    conf_proc = subprocess.run(
        [bin_path, "distill", str(cands), "--facts", str(f1), "--facts", str(f_conflict)],
        capture_output=True,
        text=True,
    )
    assert conf_proc.returncode == 2 and "conflicting duplicate fact key" in conf_proc.stderr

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


def test_distill_redaction_single_validation_and_fact_key_grammar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GR15 diagnostic redaction, GA13 single validation per call, and GR5/GA9 fact grammar."""
    import refinery.claims as claims_mod

    # GR15 + A-F8/F-F2/F2-F7: private/non-home/embedded absolute paths and secret names redacted.
    secret_tok = "ghp_1234567890abcdefghij"
    priv_path = "/Users/alice/private/secret.json"
    tmp_abs = "/tmp/private.json"
    emb_abs = "input=/data/private.json"
    c1 = _cand("c1")
    redacted_docs: list[dict[str, Any]] = [
        {"schema": priv_path, "candidates": []},
        {"schema": tmp_abs, "candidates": []},
        {"schema": "refinery.candidates/1", "candidates": [], secret_tok: 1},
        {"schema": "refinery.candidates/1", "candidates": [{**c1, priv_path: 1}]},
        {"schema": "refinery.candidates/1", "candidates": [{**c1, "changes_decision": secret_tok}]},
        {"schema": "refinery.candidates/1", "candidates": [{**c1, "changes_decision": priv_path}]},
        {"schema": "refinery.candidates/1", "candidates": [{**c1, "changes_decision": emb_abs}]},
    ]
    for bad in redacted_docs:
        with pytest.raises(DistillInputError) as exc_info:
            validate_candidates(bad)
        msg = str(exc_info.value)
        assert secret_tok not in msg and priv_path not in msg and tmp_abs not in msg
        assert "/data/private.json" not in msg

    with pytest.raises(ClaimsInputError) as rec_exc:
        claims_mod.validate_records({"schema": tmp_abs})
    assert tmp_abs not in str(rec_exc.value)

    secret_file = tmp_path / f"{secret_tok}.json"
    secret_file.write_text("{", encoding="utf-8")
    with pytest.raises(DistillInputError) as sf_exc:
        load_candidates(secret_file)
    assert secret_tok not in str(sf_exc.value)

    # Secret-shaped fact key is rejected during validation with redaction (A2-F8/F2-F8/GR15),
    # and _merge_facts also redacts unsafe conflicting keys directly.
    s_sec1 = _fact_sheet({secret_tok: 1.0}, {secret_tok: 0.1})
    s_sec2 = _fact_sheet({secret_tok: 2.0}, {secret_tok: 0.1})
    with pytest.raises(ClaimsInputError) as val_sec_exc:
        distill_candidates({"schema": "refinery.candidates/1", "candidates": []}, [s_sec1, s_sec2])
    assert secret_tok not in str(val_sec_exc.value)
    with pytest.raises(DistillInputError) as conf_exc:
        distill_mod._merge_facts([s_sec1, s_sec2])
    assert secret_tok not in str(conf_exc.value)

    # Duplicate JSON key carrying a private path is redacted (GR15).
    dup_priv = tmp_path / "dup_priv.json"
    dup_priv.write_text(
        f'{{"{priv_path}": 1, "{priv_path}": 2}}',
        encoding="utf-8",
    )
    with pytest.raises(DistillInputError) as dup_exc:
        load_candidates(dup_priv)
    assert priv_path not in str(dup_exc.value)

    # GR5/GA9: invalid fact keys in effect_key rejected; invalid fact: handles stay unresolved.
    for bad_ek in ("k+extra", "time:avg"):
        with pytest.raises(DistillInputError):
            validate_candidates(
                {"schema": "refinery.candidates/1", "candidates": [_cand("c1", effect_key=bad_ek)]}
            )
    bad_ev = distill_candidates(
        {
            "schema": "refinery.candidates/1",
            "candidates": [_cand("c-bad", evidence=["fact:anchor+extra", "fact:anchor:avg"])],
        },
        [_fact_sheet({"anchor": 1.0})],
    )
    assert bad_ev["dropped"] == ["c-bad"]

    # GA13: validate_fact_sheet and validate_records run once per distill_candidates invocation
    # regardless of how many distinct evidence handles are resolved.
    val_fact_calls = 0
    val_rec_calls = 0
    real_val_fact = claims_mod.validate_fact_sheet
    real_val_rec = claims_mod.validate_records

    def _count_fact(*a: Any, **kw: Any) -> dict[str, Any]:
        nonlocal val_fact_calls
        val_fact_calls += 1
        return real_val_fact(*a, **kw)

    def _count_rec(*a: Any, **kw: Any) -> dict[str, Any]:
        nonlocal val_rec_calls
        val_rec_calls += 1
        return real_val_rec(*a, **kw)

    monkeypatch.setattr(claims_mod, "validate_fact_sheet", _count_fact)
    monkeypatch.setattr(claims_mod, "validate_records", _count_rec)
    sheet = _fact_sheet({f"k{i}": float(i + 1) for i in range(15)})
    recs = {
        "schema": "refinery.records/1",
        "project": "example",
        "milestones": [],
        "tasks": [{"id": f"M2.T{i}", "issue": i + 1, "pr": {"number": i + 100}} for i in range(5)],
        "explorations": [],
        "decisions": [],
    }
    distinct_cands = [
        _cand(f"c-{i}", effect_key=f"k{i}", evidence=[f"fact:k{i}", f"pr:{100 + (i % 5)}"])
        for i in range(15)
    ]
    distill_candidates(
        {"schema": "refinery.candidates/1", "candidates": distinct_cands}, [sheet], recs
    )
    assert val_fact_calls == 1 and val_rec_calls == 1

    # A2-F15: CLI invocations of check-claims and distill validate each input once end-to-end.
    import refinery.cli as cli_mod

    f_path, r_path = tmp_path / "once_f.json", tmp_path / "once_r.json"
    c_path, d_path = tmp_path / "once_c.json", tmp_path / "once_d.md"
    f_path.write_text(json.dumps(_fact_sheet({"k": 2.0})), encoding="utf-8")
    r_path.write_text(json.dumps(recs), encoding="utf-8")
    c_path.write_text(
        json.dumps(
            {"schema": "refinery.candidates/1", "candidates": [_cand("c1", evidence=["fact:k"])]}
        ),
        encoding="utf-8",
    )
    d_path.write_text("Speedup is 2 (fact:k).\n", encoding="utf-8")

    val_fact_calls = val_rec_calls = 0
    assert (
        cli_mod.main(["distill", str(c_path), "--facts", str(f_path), "--records", str(r_path)])
        == 0
    )
    assert val_fact_calls == 1 and val_rec_calls == 1

    val_fact_calls = val_rec_calls = 0
    assert (
        cli_mod.main(
            ["check-claims", str(d_path), "--facts", str(f_path), "--records", str(r_path)]
        )
        == 0
    )
    assert val_fact_calls == 1 and val_rec_calls == 1
