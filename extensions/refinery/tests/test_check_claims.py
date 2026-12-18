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


def test_exact_decimal_zero_sci_and_round_half_even(tmp_path: Path) -> None:
    """GR1/GA2 exact Decimal loading, GR2 zero scientific notation, and GR13 ROUND_HALF_EVEN."""
    facts_file = tmp_path / "exact_facts.json"
    facts_file.write_text(
        '{"schema":"refinery.facts/1","id":"exact","project":"example",'
        '"created":"2026-12-10T00:00:00Z","source":"bench","facts":{'
        '"near_half":2.14999999999999999,"tiny_exp":1e-400,'
        '"high_prec":1.0000000000000001,"milli":0.001,"nano":1e-8,'
        '"tie_even":2.45,"tie_odd":2.55,"neg_even":-2.45,"neg_odd":-2.55'
        '},"noise":{},"figures":[]}',
        encoding="utf-8",
    )
    loaded = load_fact_sheet(facts_file)
    # Exact Decimal preserved for high-precision JSON numbers (GR1/GA2).
    res_exact = check_claims(
        "Values: 2.1x, 2.2x, 0, 0.0, 1.0000000000000001, 1.0000000000000000.",
        [loaded],
    )["claims"]
    assert [(c["text"], c["resolved"]) for c in res_exact] == [
        ("2.1x", True),
        ("2.2x", False),
        ("0", False),
        ("0.0", True),
        ("1.0000000000000001", True),
        ("1.0000000000000000", False),
    ]

    # Zero-valued scientific notation uses exponent in quantum (GR2).
    milli_only = [{**loaded, "facts": {"milli": loaded["facts"]["milli"]}}]
    sci_bad = check_claims("Residuals: 0.0e-6, 0e-6, 0.0e-6%.", milli_only)["claims"]
    assert [(c["text"], c["resolved"]) for c in sci_bad] == [
        ("0.0e-6", False),
        ("0e-6", False),
        ("0.0e-6%", False),
    ]
    nano_only = [{**loaded, "facts": {"nano": loaded["facts"]["nano"]}}]
    sci_good = check_claims("Residuals: 0.0e-6, 0.0e-8, 0.0e-5%, 0.0e-8%.", nano_only)["claims"]
    assert [(c["text"], c["resolved"]) for c in sci_good] == [
        ("0.0e-6", True),
        ("0.0e-8", False),
        ("0.0e-5%", True),
        ("0.0e-8%", False),
    ]

    # Single rounding tie policy: ROUND_HALF_EVEN for positive and negative ties (GR13).
    ties_only = [
        {
            **loaded,
            "facts": {
                k: loaded["facts"][k] for k in ("tie_even", "tie_odd", "neg_even", "neg_odd")
            },
        }
    ]
    tie_res = check_claims("Ties: 2.4, 2.5, 2.6, -2.4, -2.5, -2.6.", ties_only)["claims"]
    assert [(c["text"], c["resolved"]) for c in tie_res] == [
        ("2.4", True),
        ("2.5", False),
        ("2.6", True),
        ("-2.4", True),
        ("-2.5", False),
        ("-2.6", True),
    ]

    # A-F1/F-F7 (>28-digit exact percentage shift) and A-F2/F-F8 (extreme Decimal exponents).
    from decimal import Decimal

    hi_prec_facts = [
        {
            **loaded,
            "facts": {
                "exact_ratio": Decimal("0.012345678901234567890123456789"),
                "one": Decimal("1"),
                "huge_exp": Decimal("1e1000000"),
                "tiny_exp2": Decimal("1e-1000000"),
                "subnormal_exp": Decimal("1e-1000000000000000000"),
                "benchmark_solver_throughput_hz": Decimal("42"),
            },
        }
    ]
    hi_res = check_claims(
        "Checks: 1.2345678901234567890123456789%, 100.00000000000000000000000001%, "
        "1e1000000, 1e-1000000, 1e-1000000000000000000.",
        hi_prec_facts,
    )["claims"]
    assert [(c["text"], c["resolved"]) for c in hi_res] == [
        ("1.2345678901234567890123456789%", True),
        ("100.00000000000000000000000001%", False),
        ("1e1000000", True),
        ("1e-1000000", True),
        ("1e-1000000000000000000", True),
    ]
    rounded_ratio_facts = [
        {**loaded, "facts": {"rounded_ratio": Decimal("0.01234567890123456789012345679")}}
    ]
    assert (
        check_claims("1.2345678901234567890123456789%.", rounded_ratio_facts)["claims"][0][
            "resolved"
        ]
        is False
    )


def test_contextual_year_url_sentence_wrap_fact_grammar_and_multicommit(tmp_path: Path) -> None:
    """GR3 years, GR4/GA3/GA7 sentences & URLs, GR5/GA9 fact keys, and GA8 multi-commit files."""
    facts = [_sample_facts()]

    # GR3 + A-F3/A-F4/F-F5 + A2-F1..F3: quantities/ranges/soft wraps checked; temporal masked.
    qty_draft = (
        "The mesh grew by 2048 cells and increased by 2048.5 units.\n"
        "The mesh grew by 2048.\n"
        "The mesh grew\nby 2048. Multiply by 2048.\n"
        "The cell count increased from 2000 to 2048. The count rose from 2000 to 2048.\n"
        "Converged in 2048 to 4096 iterations and fits in 2048 bytes.\n"
        "Ran in 2026. Since 2024, performance held steady.\n"
        "In 2026\nwe shipped. We ran in 2026\nand improved. The sample is from 2024.\n"
        "We shipped by 2026. The project ran from 2024 until 2026.\n"
    )
    qty_claims = check_claims(qty_draft, facts)["claims"]
    assert [(c["text"], c["resolved"]) for c in qty_claims] == [
        ("2048", False),
        ("2048.5", False),
        ("2048", False),
        ("2048", False),
        ("2048", False),
        ("2000", False),
        ("2048", False),
        ("2000", False),
        ("2048", False),
        ("2048", False),
        ("4096", False),
        ("2048", False),
    ]

    # GR4/GA7/F-F6/A2-F6/A2-F4: URL punctuation before ** and ~~, table URLs, and wrapped numbers.
    sent_draft = (
        "The solver is faster at https://example.com. Speedup is 2.1x.\n\n"
        "**The solver is faster at https://example.org.** Speedup is 2.1x.\n\n"
        "~~The solver is faster at https://example.org.~~ Speedup is 2.1x.\n\n"
        "The solver is faster\n"
        "2.1x\n"
        "on the benchmark.\n"
    )
    comps = [c for c in check_claims(sent_draft, facts)["claims"] if c["kind"] == "comparison"]
    assert [(c["text"], c["resolved"]) for c in comps] == [
        ("faster", False),
        ("faster", False),
        ("faster", False),
        ("faster", True),
    ]
    tbl_url = check_claims("|https://example.org|fact:missing|2.3x|\n", facts)["claims"]
    assert [(c["kind"], c["text"], c["resolved"]) for c in tbl_url] == [
        ("handle", "fact:missing", False),
        ("number", "2.3x", False),
    ]

    # GR5/GA9/A-F5..F9/A2-F5/A2-F8: invalid & secret-shaped keys, phrase emphasis, tables.
    secret_key = "ghp_1234567890abcdefghij"
    for bad_key in ("k+extra", "time:avg", ".leading", "k.", "k/", secret_key):
        bad_doc = {**_sample_facts(), "facts": {bad_key: 1.0}, "noise": {}}
        with pytest.raises(ClaimsInputError) as k_exc:
            check_claims("x", [bad_doc])
        assert secret_key not in str(k_exc.value)
    prefix_draft = (
        "See fact:speedup.n2048+extra, fact:speedup.n2048:avg, and (fact:speedup.n2048*extra).\n"
        "|fact:speedup.n2048|2.3x|\n"
        "Faster fact:token=example.\n\n"
        "**Faster with fact:speedup.n2048**.\n\n"
        "_fact:speedup.n2048__ is faster.\n"
    )
    prefix_claims = check_claims(prefix_draft, facts)["claims"]
    assert [(c["kind"], c["text"], c["resolved"]) for c in prefix_claims] == [
        ("handle", "fact:speedup.n2048+extra", False),
        ("handle", "fact:speedup.n2048:avg", False),
        ("handle", "fact:speedup.n2048*extra", False),
        ("handle", "fact:speedup.n2048", True),
        ("number", "2.3x", False),
        ("comparison", "Faster", False),
        ("handle", "fact:<redacted>", False),
        ("comparison", "Faster", True),
        ("handle", "fact:speedup.n2048", True),
        ("handle", "fact:speedup.n2048_", False),
        ("comparison", "faster", False),
    ]

    # GA3 + GA8: soft-wrapped file: keeps commit: context, and multi-commit file: is order-free.
    repo = tmp_path / "repo"
    repo.mkdir()

    def _git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
        )

    _git("init")
    _git("config", "user.email", "test@example.com")
    _git("config", "user.name", "Test")
    _git("config", "commit.gpgsign", "false")
    _git("config", "core.hooksPath", "/dev/null")
    (repo / "first.py").write_text("a = 1\n", encoding="utf-8")
    _git("add", "first.py")
    _git("commit", "-m", "c1")
    sha1 = _git("rev-parse", "--short=8", "HEAD").stdout.strip()
    (repo / "second.py").write_text("b = 2\n", encoding="utf-8")
    _git("add", "second.py")
    _git("commit", "-m", "c2")
    sha2 = _git("rev-parse", "--short=8", "HEAD").stdout.strip()
    (repo / "untracked.py").write_text("u = 3\n", encoding="utf-8")

    wrapped_draft = f"At commit:{sha1} see\nfile:untracked.py\nfor details.\n"
    wrapped_claims = check_claims(wrapped_draft, [], base_dir=repo)["claims"]
    assert [(c["text"], c["resolved"]) for c in wrapped_claims] == [
        (f"commit:{sha1}", True),
        ("file:untracked.py", False),
    ]

    mc_a = check_claims(
        f"Between commit:{sha1} and commit:{sha2}, see file:second.py.\n", [], base_dir=repo
    )["claims"]
    mc_b = check_claims(
        f"Between commit:{sha2} and commit:{sha1}, see file:second.py.\n", [], base_dir=repo
    )["claims"]
    assert ("file:second.py", True) in {(c["text"], c["resolved"]) for c in mc_a}
    assert ("file:second.py", True) in {(c["text"], c["resolved"]) for c in mc_b}

    # F2-F6: malformed commit:invalid prevents file: from falling back to disk.
    bad_c = check_claims("At commit:invalid see file:untracked.py.\n", [], base_dir=repo)["claims"]
    assert [(c["text"], c["resolved"]) for c in bad_c] == [
        ("commit:invalid", False),
        ("file:untracked.py", False),
    ]

    # A2-F9/F2-F9: CLI missing draft error does not disclose absolute path.
    missing_draft = tmp_path / "missing_draft.md"
    miss_proc = subprocess.run(
        [
            tf_refinery_bin(),
            "check-claims",
            str(missing_draft),
            "--facts",
            str(FIXTURES_DIR / "facts.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert miss_proc.returncode == 2 and str(tmp_path) not in miss_proc.stderr
