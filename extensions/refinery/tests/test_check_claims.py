"""Acceptance tests for tf-refinery check-claims (M2 A6)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from refinery.claims import (
    ClaimsInputError,
    ClaimsToolError,
    check_claims,
    load_fact_sheet,
    resolve_handle,
)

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
        {**_sample_facts(), "created": "2026-12-10T07:00:00+02:00"},
        {**_sample_facts(), "facts": {"ok": [1, 2]}},
        {**_sample_facts(), "noise": {"missing_key": 0.1}},
        {**_sample_facts(), "noise": {"speedup.n2048": -0.1}},
        {**_sample_facts(), "noise": {"speedup.n2048": True}},
        {**_sample_facts(), "noise": {"solver_name": 0.1}},
        {**_sample_facts(), "noise": {"solver_name": None}},
        {**_sample_facts(), "figures": [123]},
    ]
    for i, doc in enumerate(bad_cases):
        p = tmp_path / f"bad_{i}.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        with pytest.raises(ClaimsInputError):
            load_fact_sheet(p)

    # Large finite int (> 1e308) succeeds; >4300-digit JSON int raises ClaimsInputError.
    huge_int_file = tmp_path / "huge_int.json"
    huge_int_file.write_text(
        json.dumps({**_sample_facts(), "facts": {"big": 10**400}, "noise": {"big": None}}),
        encoding="utf-8",
    )
    assert load_fact_sheet(huge_int_file)["facts"]["big"] == 10**400

    too_long_int = tmp_path / "too_long_int.json"
    too_long_int.write_text(
        '{"schema":"refinery.facts/1","id":"x","project":"example","created":"2026-12-10T00:00:00Z",'
        f'"source":"s","facts":{{"a":{"9" * 4500}}},"noise":{{}},"figures":[]}}',
        encoding="utf-8",
    )
    with pytest.raises(ClaimsInputError):
        load_fact_sheet(too_long_int)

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
    facts_edge = [{**facts[0], "facts": {"tiny": 0.001, "huge": 1e35, "half": 0.52, "neg": -3.14}}]
    zero_res = check_claims("Residual is 0, 0.0, .5x, **-3.1**, and \u22123.1.", facts_edge)[
        "claims"
    ]
    assert [(c["text"], c["resolved"]) for c in zero_res] == [
        ("0", False),
        ("0.0", True),
        (".5x", True),
        ("-3.1", True),
        ("\u22123.1", True),
    ]


def test_unknown_units_and_emphasis_no_backtracking() -> None:
    """Unknown units, emphasis, and prefixed tokens must not backtrack to partial numbers."""
    facts = [_sample_facts()]
    records = _sample_records()

    emph = check_claims("The solver is _2.3x faster_ and _pr:999_.", facts, records)["claims"]
    assert [(c["kind"], c["text"], c["resolved"]) for c in emph] == [
        ("number", "2.3x", False),
        ("comparison", "faster", False),
        ("handle", "pr:999", False),
    ]

    units = (
        "Inputs: 2.5h, 1.5k, 2.5M, 3.2GFLOP/s, 0.5mm, 42min, 300K, 2048x2048, x2.1, x2.3, var_2.\n"
    )
    unit_claims = check_claims(units, facts, records)["claims"]
    assert [(c["text"], c["resolved"]) for c in unit_claims] == [
        ("2.5h", False),
        ("1.5k", False),
        ("2.5M", False),
        ("3.2GFLOP/s", False),
        ("0.5mm", False),
        ("42min", False),
        ("300K", False),
        ("2048x2048", False),
        ("x2.1", True),
        ("x2.3", False),
    ]


def test_exclusions_and_records_id_isolation() -> None:
    """Dates, versions, code, comments, URLs, and block-start list ordinals are excluded."""
    draft = (
        "<!-- refinery:begin digest v1 sha=0123456789ab -->\n"
        "Date 2026-12-10, 2026-12-10T07:00:00Z, 12/10/2026, 10 December 2026, Dec 10, 2026.\n"
        "Ran on Dec 10 at 07:00 UTC, in 2026.\n"
        "Versions v0.2.0, 1.2.3-rc.1, version 2.1, Python 3.11, CUDA 12.2, refinery.facts/1.\n"
        "Tokens M2.T4, ELI5, https://example.com:8080/v2/3.5, fig:.\n"
        "1. First item wraps\n"
        "   onto a second line with `42.5x faster pr:999` and ``88.8 slower``.\n"
        "2. Second item after wrap.\n\n"
        "   Indented continuation paragraph.\n\n"
        "3. Third item in loose list.\n"
        "  4) Nested item.\n\n"
        "After the list.\n\n"
        "    indented_code = 999.9  # faster pr:888\n\n"
        "~~~text\n"
        "77.7 faster issue:888\n"
        "~~~\n"
        "<!-- refinery:end digest -->\n"
    )
    assert check_claims(draft, [_sample_facts()], _sample_records())["claims"] == []

    # Inline code containing comment delimiters must not hide prose; unclosed ` stops at blank line.
    comment_span = check_claims("Start `<!--` middle 2.3x end `-->`.", [_sample_facts()])["claims"]
    assert [(c["text"], c["resolved"]) for c in comment_span] == [("2.3x", False)]

    stray_tick = "Press the ` key or \\`2.3x\\`.\n\nThe solver is 9.9x faster.\n\nCall `run`.\n"
    stray_claims = check_claims(stray_tick, [_sample_facts()])["claims"]
    assert [(c["text"], c["resolved"]) for c in stray_claims] == [
        ("2.3x", False),
        ("9.9x", False),
        ("faster", False),
    ]

    # Dropped _IDENT_RE: top-5 is checked; wrapped prose line starting with "3. " is checked.
    checked = check_claims("Keep top-5 points.\nThe count fell to\n9. Done.\n", [_sample_facts()])[
        "claims"
    ]
    assert [(c["text"], c["resolved"]) for c in checked] == [("5", False), ("9", False)]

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
        "**The solver is faster.** Memory was 15% lower.\n"
        "Runs are slower on GPUs, CPUs, etc. The speedup is 2.1x.\n"
        "Throughput improves\n<!-- refinery:end x -->\nSpeedup is 2.1x.\n"
    )
    comps = [c for c in check_claims(draft, facts, records)["claims"] if c["kind"] == "comparison"]
    assert [(c["text"], c["resolved"]) for c in comps] == [
        ("faster", True),
        ("smaller", True),
        ("slower", False),
        ("improves", False),
        ("regresses", False),
        ("larger", True),
        ("faster", False),
        ("slower", False),
        ("improves", False),
    ]


def test_handle_resolution_and_path_containment(tmp_path: Path) -> None:
    """Handles resolve against facts, records, on-disk paths (contained), and git commits."""
    outside = tmp_path / "outside.svg"
    outside.write_text("<svg/>", encoding="utf-8")
    work = tmp_path / "work"
    (work / "figs").mkdir(parents=True)
    (work / "figs" / "ok.svg").write_text("<svg/>", encoding="utf-8")
    (work / "a.py").write_text("line1\x0cstill1\nline2\n", encoding="utf-8")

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
    assert resolve_handle("run:exp-1", facts, records, base_dir=work, runs={"exp-1"}) == "run:exp-1"
    assert resolve_handle("commit:deadbeef", facts, records, base_dir=work) is None

    # Extreme digit strings and exponents must stay unresolved rather than raising.
    huge_draft = f"See file:a.py:{'9' * 5000}, pr:{'9' * 5000}, pr:10abc, and 1e999999999%."
    huge_claims = check_claims(huge_draft, facts, records, base_dir=work)["claims"]
    assert all(c["resolved"] is False for c in huge_claims)
    assert any(c["text"] == "1e999999999%" for c in huge_claims)
    assert not any(c["text"] == "pr:10" for c in huge_claims)

    # fig: fallback via fact_dirs resolves listed figures in fact_dir and rejects traversal.
    fdir = tmp_path / "facts_dir"
    (fdir / "figures").mkdir(parents=True)
    (fdir / "figures" / "speedup.svg").write_text("<svg/>", encoding="utf-8")
    f_list = [{**_sample_facts(), "figures": ["figures/speedup.svg", "../outside.svg"]}]
    assert (
        resolve_handle(
            "fig:figures/speedup.svg", f_list, base_dir=work, fact_dirs=[(f_list[0], fdir)]
        )
        == "fig:figures/speedup.svg"
    )
    assert (
        resolve_handle("fig:../outside.svg", f_list, base_dir=work, fact_dirs=[(f_list[0], fdir)])
        is None
    )

    # Unresolved commit: in a sentence must prevent file: from falling back to the working tree.
    bad_commit = check_claims("See commit:deadbeef and file:a.py.", [], base_dir=work)["claims"]
    assert [(c["text"], c["resolved"]) for c in bad_commit] == [
        ("commit:deadbeef", False),
        ("file:a.py", False),
    ]


def test_commit_and_file_at_cited_commit(tmp_path: Path) -> None:
    """commit:<sha> and file:<path>[:<line>] resolve at the cited commit in a git repo."""
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)

    def _git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
        )

    _git("init")
    _git("config", "user.email", "test@example.com")
    _git("config", "user.name", "Test")
    _git("config", "commit.gpgsign", "false")
    _git("config", "core.hooksPath", "/dev/null")
    (repo / "old.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
    (repo / "sub" / "bin.dat").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
    _git("add", "old.py", "sub/bin.dat")
    _git("commit", "-m", "initial")
    sha = _git("rev-parse", "--short", "HEAD").stdout.strip()
    _git("tag", "cafe")
    (repo / "old.py").unlink()
    (repo / "untracked.py").write_text("x = 1\n", encoding="utf-8")

    draft = (
        f"Present at commit:{sha}: file:old.py:2 and file:sub/bin.dat.\n"
        f"Missing at commit:{sha}: file:untracked.py, file:old.py:9, and file:sub.\n"
        "Tag name commit:cafe must not resolve as a commit hash.\n"
    )
    claims = {(c["text"], c["resolved"]) for c in check_claims(draft, [], base_dir=repo)["claims"]}
    assert (f"commit:{sha}", True) in claims
    assert ("file:old.py:2", True) in claims
    assert ("file:sub/bin.dat", True) in claims
    assert ("file:untracked.py", False) in claims
    assert ("file:old.py:9", False) in claims
    assert ("file:sub", False) in claims
    assert ("commit:cafe", False) in claims
    assert resolve_handle("file:old.py:2", [], base_dir=repo, cited_commit=sha) == "file:old.py:2"
    assert resolve_handle("file:untracked.py", [], base_dir=repo, cited_commit=sha) is None


def test_cli_exit_codes_and_multiple_fact_sheets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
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

    null_reviews = tmp_path / "null_reviews.json"
    bad_rec = _sample_records()
    bad_rec["tasks"][0]["reviews"] = None  # type: ignore[index]
    null_reviews.write_text(json.dumps(bad_rec), encoding="utf-8")
    err_rev = subprocess.run(
        [
            tf_refinery_bin(),
            "check-claims",
            str(clean_draft),
            "--facts",
            str(FIXTURES_DIR / "facts.json"),
            "--records",
            str(null_reviews),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert err_rev.returncode == 2 and err_rev.stderr != ""

    # Missing git on PATH exits 1 and names git on stderr (§3.13).
    commit_draft = tmp_path / "commit.md"
    commit_draft.write_text("See commit:deadbeef.\n", encoding="utf-8")
    no_git_env = {k: v for k, v in os.environ.items() if k != "PATH"}
    no_git_env["PATH"] = ""
    missing_git = subprocess.run(
        [
            tf_refinery_bin(),
            "check-claims",
            str(commit_draft),
            "--facts",
            str(FIXTURES_DIR / "facts.json"),
        ],
        capture_output=True,
        text=True,
        env=no_git_env,
        check=False,
    )
    assert missing_git.returncode == 1 and "git" in missing_git.stderr
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ClaimsToolError, match="git"):
        check_claims("See commit:deadbeef.", [])
