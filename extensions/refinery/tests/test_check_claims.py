"""Acceptance tests for tf-refinery check-claims (M2 A6)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from refinery.claims import ClaimsInputError, check_claims, load_fact_sheet, resolve_handle

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "check_claims"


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


def _sample_facts() -> dict[str, object]:
    return json.loads((FIXTURES_DIR / "facts.json").read_text(encoding="utf-8"))


def _sample_records() -> dict[str, object]:
    return json.loads((FIXTURES_DIR / "records.json").read_text(encoding="utf-8"))


def test_load_fact_sheet_valid_and_invalid(tmp_path: Path) -> None:
    """Fact sheet loader validates schema, types, noise keys, and non-finite numbers."""
    loaded = load_fact_sheet(FIXTURES_DIR / "facts.json")
    assert loaded["schema"] == "refinery.facts/1" and loaded["id"] == "bench-2026-12-10"

    bad_cases = [
        {**_sample_facts(), "schema": "refinery.facts/2"},
        {k: v for k, v in _sample_facts().items() if k != "figures"},
        {**_sample_facts(), "extra": 1},
        {**_sample_facts(), "created": "not-a-timestamp"},
        {**_sample_facts(), "facts": {"ok": [1, 2]}},
        {**_sample_facts(), "noise": {"missing_key": 0.1}},
        {**_sample_facts(), "noise": {"speedup.n2048": -0.1}},
        {**_sample_facts(), "noise": {"speedup.n2048": True}},
        {**_sample_facts(), "noise": {"solver_name": 0.1}},
        {**_sample_facts(), "figures": [123]},
    ]
    for i, doc in enumerate(bad_cases):
        p = tmp_path / f"bad_{i}.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ClaimsInputError):
            load_fact_sheet(p)

    nan_file = tmp_path / "nan.json"
    nan_file.write_text(
        '{"schema":"refinery.facts/1","id":"x","project":"example","created":"2026-12-10T00:00:00Z",'
        '"source":"s","facts":{"a":NaN},"noise":{},"figures":[]}',
        encoding="utf-8",
    )
    with pytest.raises(ClaimsInputError):
        load_fact_sheet(nan_file)

    dup_file = tmp_path / "dup.json"
    dup_file.write_text(
        '{"schema":"refinery.facts/1","id":"x","id":"y","project":"example",'
        '"created":"2026-12-10T00:00:00Z","source":"s","facts":{},"noise":{},"figures":[]}',
        encoding="utf-8",
    )
    with pytest.raises(ClaimsInputError):
        load_fact_sheet(dup_file)


def test_significant_digit_rounding_and_number_formats() -> None:
    """Numbers resolve only when a fact matches at the draft's significant digits."""
    facts = [
        {
            "schema": "refinery.facts/1",
            "id": "f1",
            "project": "example",
            "created": "2026-12-10T00:00:00Z",
            "source": "bench",
            "facts": {
                "speedup": 2.0937,
                "eps": 0.048,
                "ratio": 0.152,
                "count": 1024,
                "hundred_three": 103,
                "zero_exact": 0,
                "tiny": 0.001,
                "small": 0.04,
                "delta": -3.14,
                "sci": 1.24e-4,
            },
            "noise": {},
            "figures": [],
        }
    ]
    draft = (
        "Good: 2.1x, 2.09x, 0.05, 15%, 1,024, 0, 0.0, -3.1, 1.2e-4.\n"
        "Bad: 2.10x, 2.3x, 0.050, 100, 1.3e-4, -3.5.\n"
    )
    res = check_claims(draft, facts)
    by_text = {c["text"]: c["resolved"] for c in res["claims"] if c["kind"] == "number"}
    for tok in ("2.1x", "2.09x", "0.05", "15%", "1,024", "0", "0.0", "-3.1", "1.2e-4"):
        assert by_text[tok] is True, tok
    for tok in ("2.10x", "2.3x", "0.050", "100", "1.3e-4", "-3.5"):
        assert by_text[tok] is False, tok

    # Exact 0 must not match 0.001 when zero_exact is removed; huge floats must not crash 0.0.
    facts_edge = [{**facts[0], "facts": {"tiny": 0.001, "huge": 1e35}}]
    zero_res = check_claims("Residual is 0 and 0.0.", facts_edge)["claims"]
    assert [(c["text"], c["resolved"]) for c in zero_res] == [("0", False), ("0.0", True)]


def test_exclusions_and_records_id_isolation() -> None:
    """Dates, versions, identifiers, code, comments, URLs, and list ordinals are excluded."""
    draft = (
        "<!-- refinery:begin digest v1 sha=0123456789ab -->\n"
        "Date 2026-12-10, 2026-12-10T07:00:00Z, 12/10/2026, 10 December 2026, Dec 10, 2026.\n"
        "Versions v0.2.0, 1.2.3-rc.1, version 2.1, refinery.facts/1.\n"
        "Identifiers M2.T4, ADR-0001, SHA-256, UTF-8, ELI5, https://example.com:8080/v2/3.5.\n"
        "1. First item with `42.5x faster pr:999` and ``88.8 slower``.\n"
        "  2) Nested item.\n"
        "~~~text\n"
        "77.7 faster issue:888\n"
        "~~~\n"
        "<!-- refinery:end digest -->\n"
    )
    assert check_claims(draft, [_sample_facts()], _sample_records())["claims"] == []

    # Inline code containing comment delimiters must not hide prose between them.
    comment_span = check_claims("Start `<!--` middle 2.3x end `-->`.", [_sample_facts()])["claims"]
    assert [(c["text"], c["resolved"]) for c in comment_span] == [("2.3x", False)]

    # Issue/PR IDs (issue=2, issue=5, pr=10) must not resolve numeric claims in prose.
    id_res = check_claims("Speedup was 10x over 2 runs and 5 steps.", [], _sample_records())
    assert [c["resolved"] for c in id_res["claims"]] == [False, False, False]


def test_comparison_words_and_sentence_boundaries() -> None:
    """Comparison words resolve only with a resolved number or fact: handle in the same sentence."""
    facts = [_sample_facts()]
    records = _sample_records()
    draft = (
        "The solver is faster\n"
        "by 2.1x on the benchmark.\n\n"
        "Memory is smaller (fact:memory_reduction_pct).\n"
        "Runtime is slower. It ran at 2.1x.\n"
        "Throughput improves in pr:10.\n"
        "Accuracy regresses with fact:missing and 2.3x.\n"
        "Grid is larger (fact:speedup.n2048).\n"
    )
    comps = [c for c in check_claims(draft, facts, records)["claims"] if c["kind"] == "comparison"]
    assert [(c["text"], c["resolved"]) for c in comps] == [
        ("faster", True),
        ("smaller", True),
        ("slower", False),
        ("improves", False),
        ("regresses", False),
        ("larger", True),
    ]


def test_handle_resolution_and_path_containment(tmp_path: Path) -> None:
    """Handles resolve against facts, records, on-disk paths (contained), and git commits."""
    outside = tmp_path / "outside.svg"
    outside.write_text("<svg/>", encoding="utf-8")
    work = tmp_path / "work"
    (work / "figs").mkdir(parents=True)
    (work / "figs" / "ok.svg").write_text("<svg/>", encoding="utf-8")
    (work / "a.py").write_text("line1\nline2\n", encoding="utf-8")

    facts = [_sample_facts()]
    records = _sample_records()
    assert (
        resolve_handle("fact:speedup.n2048", facts, records, base_dir=work) == "fact:speedup.n2048"
    )
    assert resolve_handle("pr:10", facts, records, base_dir=work) == "records:pr:10"
    assert resolve_handle("issue:5", facts, records, base_dir=work) == "records:issue:5"
    assert resolve_handle("adr:0001", facts, records, base_dir=work) == "records:adr:ADR-0001"
    assert resolve_handle("fig:figs/ok.svg", facts, records, base_dir=work) == "fig:figs/ok.svg"
    assert resolve_handle("fig:../outside.svg", facts, records, base_dir=work) is None
    assert resolve_handle(f"fig:{outside}", facts, records, base_dir=work) is None
    assert resolve_handle("file:a.py:2", facts, records, base_dir=work) == "file:a.py:2"
    assert resolve_handle("file:a.py:3", facts, records, base_dir=work) is None
    assert resolve_handle("file:../outside.svg", facts, records, base_dir=work) is None
    assert resolve_handle("run:exp-1", facts, records, base_dir=work) is None
    assert resolve_handle("commit:deadbeef", facts, records, base_dir=work) is None


def test_commit_and_file_at_cited_commit(tmp_path: Path) -> None:
    """commit:<sha> and file:<path>[:<line>] resolve at the cited commit in a git repo."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def _git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
        )

    _git("init")
    _git("config", "user.email", "test@example.com")
    _git("config", "user.name", "Test")
    (repo / "old.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    _git("add", "old.py")
    _git("commit", "-m", "initial")
    sha = _git("rev-parse", "--short", "HEAD").stdout.strip()
    (repo / "old.py").unlink()
    (repo / "untracked.py").write_text("x = 1\n", encoding="utf-8")

    draft = (
        f"Present at commit:{sha}: file:old.py:2.\n"
        f"Missing at commit:{sha}: file:untracked.py and file:old.py:9.\n"
    )
    claims = {(c["text"], c["resolved"]) for c in check_claims(draft, [], base_dir=repo)["claims"]}
    assert (f"commit:{sha}", True) in claims
    assert ("file:old.py:2", True) in claims
    assert ("file:untracked.py", False) in claims
    assert ("file:old.py:9", False) in claims


def test_cli_exit_codes_and_multiple_fact_sheets(tmp_path: Path) -> None:
    """CLI exits 0 when all claims resolve, 1 when unresolved, and 2 on invalid inputs."""
    f2 = tmp_path / "extra_facts.json"
    f2.write_text(
        json.dumps(
            {
                "schema": "refinery.facts/1",
                "id": "extra",
                "project": "example",
                "created": "2026-12-10T08:00:00Z",
                "source": "extra",
                "facts": {"extra_val": 42.0},
                "noise": {},
                "figures": [],
            }
        ),
        encoding="utf-8",
    )
    clean_draft = tmp_path / "clean.md"
    clean_draft.write_text("Speedup 2.1x (fact:speedup.n2048) and 42 (fact:extra_val).\n", "utf-8")

    ok = subprocess.run(
        [
            tf_refinery_bin(),
            "check-claims",
            str(clean_draft),
            "--facts",
            str(FIXTURES_DIR / "facts.json"),
            str(f2),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok.returncode == 0 and ok.stderr == ""
    assert all(c["resolved"] for c in json.loads(ok.stdout)["claims"])

    bad_records = tmp_path / "bad_records.json"
    bad_records.write_text('{"schema": "wrong/1"}', encoding="utf-8")
    err = subprocess.run(
        [
            tf_refinery_bin(),
            "check-claims",
            str(clean_draft),
            "--facts",
            str(FIXTURES_DIR / "facts.json"),
            "--records",
            str(bad_records),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert err.returncode == 2 and err.stderr != ""
