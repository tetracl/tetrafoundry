"""Acceptance tests for tf-refinery collect github (M2 A3, A4, A5)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from refinery import __version__
from refinery.collect import (
    _GH_LIST_LIMIT,
    CACHE_SCHEMA,
    _merge_pr_reviews,
    _parse_deviations,
    default_cache_dir,
    parse_review_comment,
)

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


def test_m2_collect_github_records(tmp_path: Path) -> None:
    """A3: tf-refinery collect github prints expected refinery.records/1 on recorded fixtures."""
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))
    payload = _collect_json(tmp_path / "cache", tmp_path / "gh.jsonl")
    assert payload["schema"] == "refinery.records/1"
    assert isinstance(payload.get("collected"), str) and UTC_RE.match(payload["collected"])
    assert _strip_collected(payload) == _strip_collected(expected)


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


def _run_cli(
    tmp_path: Path,
    *args: str,
    fixtures: Path = FIXTURES_DIR,
    include_fake_gh: bool = True,
    vault: Path | None = FIXTURES_DIR / "vault",
    cache_dir: Path | None = None,
    use_default_cache: bool = False,
    log_path: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    fake_bin = FIXTURES_DIR / "bin"
    gh_cfg = tmp_path / "gh_config"
    gh_cfg.mkdir(parents=True, exist_ok=True)
    skip = {
        "GITHUB_TOKEN",
        "REFINERY_MACHINE",
        "REFINERY_VAULT",
        "REFINERY_CACHE_DIR",
        "XDG_CACHE_HOME",
        "FAKE_GH_LOG",
    }
    env = {k: v for k, v in os.environ.items() if not k.startswith("GH_") and k not in skip}
    env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}" if include_fake_gh else ""
    env["GH_CONFIG_DIR"] = str(gh_cfg)
    env["FAKE_GH_FIXTURES"] = str(fixtures)
    if not use_default_cache:
        env["REFINERY_CACHE_DIR"] = str(cache_dir if cache_dir is not None else tmp_path / "cache")
    if log_path is not None:
        env["FAKE_GH_LOG"] = str(log_path)
    if vault is not None:
        env["REFINERY_VAULT"] = str(vault)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [tf_refinery_bin(), "collect", "github", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_parse_review_comment_formats_and_unparsed() -> None:
    body = "\n".join(
        [
            "## Review Round 1",
            "- **Reviewer model:** Claude Opus",
            "- Reviewer model: Claude Opus",
            "- Commit: 1234abc",
            "Use `a | b` in shell.",
            "<!-- - `IGNORED` | blocking | a.py:1 | comment | confirmed -->",
            "```markdown",
            "- `FENCED` | blocking | a.py:1 | inside fence | confirmed",
            "```",
            "| ID | Severity | Location | What | Status |",
            "| --- | --- | --- | --- | --- |",
            "| `F1` | blocking | `a.py:1` | Uses `a | b` | **fixed** in `1234abc` |",
            "- `F2` | should-fix | confirmed (verified)",
            "- F3 | note | `b.py:2` | Minor | withdrawn: already handled",
            "- `BAD1` | critical | `c.py:3` | Bad severity | confirmed",
            "- `BAD2` | blocking | `c.py:4` | fixed typo in docs",
            "- `BAD3`, `BAD4` | note | `c.py:5` | Multi-id | confirmed",
            "- `BAD5` | note | `c.py:6` | Wrong status | deferred",
            "- malformed bullet without pipes",
            "No blocking findings remain.",
            "*Posted by an agent session.*",
        ]
    )
    findings, unparsed = parse_review_comment(body)
    assert findings == [
        {"id": "F1", "severity": "blocking", "status": "fixed"},
        {"id": "F2", "severity": "should-fix", "status": "confirmed"},
        {"id": "F3", "severity": "note", "status": "withdrawn"},
    ]
    assert unparsed == 5


def test_merge_reviews_unheaded_updates_and_deviations_parsing() -> None:
    reviews, unparsed = _merge_pr_reviews(
        [
            {
                "submittedAt": "2026-12-10T01:00:00Z",
                "body": "**Review round 1**\n- `F1` | blocking | a.py:1 | Bug | confirmed",
            },
            {
                "submittedAt": "2026-12-10T01:10:00Z",
                "body": "## Status update\n- `F1` | blocking | a.py:1 | Fixed | fixed in `abc`",
            },
            {
                "submittedAt": "2026-12-10T01:15:00Z",
                "body": "Round 2 looks fine to me.\n- nit: rename foo",
            },
            {
                "submittedAt": "2026-12-10T01:20:00Z",
                "body": "## Task review — round 2\n- `BAD` | critical | a.py:2 | x | confirmed",
            },
            {
                "submittedAt": "2026-12-10T01:25:00Z",
                "body": "Unheaded bad finding:\n`BAD2` | critical | confirmed",
            },
        ]
    )
    assert reviews == [
        {"round": 1, "findings": [{"id": "F1", "severity": "blocking", "status": "fixed"}]},
        {"round": 2, "findings": []},
    ]
    assert unparsed == 2

    pr_body = (
        "## Deviations from the plan\n\n"
        "Approved by the maintainer in session:\n\n"
        "- Kept as one PR.\n\n"
        "| What | Why |\n| --- | --- |\n| Extra row | Needed |\n"
        "## What was achieved\nDone.\n"
    )
    assert _parse_deviations(pr_body) == ["Kept as one PR.", "| Extra row | Needed |"]


def test_collect_github_since_preserves_milestone_counts(tmp_path: Path) -> None:
    proc = _run_cli(tmp_path, "--project", "example", "--since", "2026-12-09T00:00:00Z")
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    data = json.loads(proc.stdout)
    assert data["milestones"] == [
        {
            "id": "M1",
            "issue": 1,
            "title": "M1: Core solver",
            "state": "open",
            "tasks_total": 2,
            "tasks_closed": 1,
        }
    ]
    assert [t["id"] for t in data["tasks"]] == ["M1.T1"]
    assert data["unparsed_review_lines"] == 0
    assert [e["issue"] for e in data["explorations"]] == [4]
    summary = data["decisions"][0]["pr"].pop("summary")  # ADR-0009
    assert summary["sections"]["achieved"] == "Proposed one default tolerance."
    assert data["decisions"] == [
        {
            "issue": 5,
            "issue_state": "open",
            "adr": "ADR-0001",
            "pr": {"number": 12, "state": "open", "draft": False},
            "title": "ADR-0001: pivot tolerance default",
            "state": "open",
        }
    ]
    assert [p["number"] for p in data["pulls"]] == [15]


def test_collect_github_missing_gh_and_error_exit_1(tmp_path: Path) -> None:
    missing = _run_cli(tmp_path / "no_gh", "--project", "example", include_fake_gh=False)
    assert missing.returncode == 1 and missing.stdout == "" and "gh" in missing.stderr.lower()

    bad_dir = tmp_path / "bad_fix"
    bad_dir.mkdir()
    (bad_dir / "issues.json").write_text("not-json", encoding="utf-8")
    failing = _run_cli(tmp_path / "fail", "--project", "example", fixtures=bad_dir)
    assert failing.returncode == 1 and failing.stdout == "" and failing.stderr.strip()


@pytest.mark.parametrize(
    ("cli_args", "vault", "token"),
    [
        (("--project", "nosuch-proj"), FIXTURES_DIR / "vault", "nosuch-proj"),
        (("--project", "example"), None, "refinery_vault"),
        (("--project", "example", "--since", "2026-12-09"), FIXTURES_DIR / "vault", "since"),
        (
            ("--project", "example", "--since", "2026-12-09T00:00:00"),
            FIXTURES_DIR / "vault",
            "since",
        ),
        (("--project", "example", "--since", "not-a-time"), FIXTURES_DIR / "vault", "since"),
    ],
)
def test_collect_github_invalid_inputs_exit_2(
    tmp_path: Path, cli_args: tuple[str, ...], vault: Path | None, token: str
) -> None:
    proc = _run_cli(tmp_path, *cli_args, vault=vault)
    assert proc.returncode == 2 and proc.stdout == "" and token in proc.stderr.lower()


def test_collect_github_edge_cases(tmp_path: Path) -> None:
    """Covers absent AGENTS.md, draft PR, StatusContext fail, PR ranking, and open exploration."""
    fx = tmp_path / "fx"
    fx.mkdir()
    k1 = (
        "## What was achieved\nDone.\n## Approach and why\nFast.\n"
        "## Tried and dropped\nNone.\n## Known issues and risks\nNone.\n"
    )
    (fx / "issues.json").write_text(
        json.dumps(
            [
                {
                    "number": 1,
                    "title": "M2.T0: draft task",
                    "state": "OPEN",
                    "labels": [{"name": "task"}],
                    "updatedAt": "2026-12-10T01:00:00Z",
                },
                {
                    "number": 2,
                    "title": "M2.T1: no pr task",
                    "state": "OPEN",
                    "labels": [{"name": "task"}],
                    "updatedAt": "2026-12-10T02:00:00Z",
                },
                {
                    "number": 3,
                    "title": "Explore: open question",
                    "state": "OPEN",
                    "labels": [{"name": "exploration"}],
                    "updatedAt": "2026-12-10T03:00:00Z",
                },
                {
                    "number": 4,
                    "title": "Explore: trailing comment",
                    "state": "CLOSED",
                    "labels": [{"name": "exploration"}],
                    "updatedAt": "2026-12-10T04:00:00Z",
                },
            ]
        ),
        encoding="utf-8",
    )
    (fx / "issue_details.json").write_text(
        json.dumps(
            {
                "1": {"number": 1, "blockedBy": {"nodes": []}, "comments": []},
                "2": {"number": 2, "blockedBy": {"nodes": []}, "comments": []},
                "4": {
                    "number": 4,
                    "blockedBy": {"nodes": []},
                    "comments": [
                        {
                            "url": "https://github.com/owner/example/issues/4#issuecomment-1",
                            "createdAt": "2026-12-10T03:50:00Z",
                            "body": k1,
                        },
                        {
                            "url": "https://github.com/owner/example/issues/4#issuecomment-2",
                            "createdAt": "2026-12-10T04:00:00Z",
                            "body": "Thanks!",
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    (fx / "pulls.json").write_text(
        json.dumps(
            [
                {
                    "number": 8,
                    "title": "M2.T0: dropped",
                    "state": "CLOSED",
                    "isDraft": False,
                    "mergedAt": None,
                    "updatedAt": "2026-12-10T00:30:00Z",
                    "closingIssuesReferences": [{"number": 1}],
                },
                {
                    "number": 9,
                    "title": "M2.T0: draft pr",
                    "state": "OPEN",
                    "isDraft": True,
                    "mergedAt": None,
                    "updatedAt": "2026-12-10T01:30:00Z",
                    "closingIssuesReferences": [{"number": 1}],
                    "statusCheckRollup": [{"__typename": "StatusContext", "state": "FAILURE"}],
                },
            ]
        ),
        encoding="utf-8",
    )
    (fx / "pr_details.json").write_text(
        json.dumps(
            {
                "9": {
                    "number": 9,
                    "body": "Closes #1",
                    "reviews": [{"submittedAt": "2026-12-10T01:20:00Z", "body": "LGTM!"}],
                    "comments": [],
                }
            }
        ),
        encoding="utf-8",
    )
    proc = _run_cli(tmp_path / "run", "--project", "example", fixtures=fx)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    data = json.loads(proc.stdout)
    assert data["kit_version"] is None
    t0, t1 = data["tasks"]
    assert t0["pr"]["number"] == 9 and t0["pr"]["draft"] is True and t0["pr"]["ready"] is False
    assert t0["pr"]["checks"] == "fail" and t0["reviews"] == [] and t0["deviations"] == []
    assert t1["pr"] is None
    e3, e4 = data["explorations"]
    assert e3["summary"] is None and e4["summary"]["sections"]["achieved"] == "Done."

    # Reaching --limit must fail rather than silently truncating milestone counts.
    trunc = tmp_path / "trunc"
    trunc.mkdir()
    (trunc / "issues.json").write_text(
        json.dumps([{"number": i, "title": f"I{i}"} for i in range(1, _GH_LIST_LIMIT + 1)]),
        encoding="utf-8",
    )
    (trunc / "pulls.json").write_text("[]", encoding="utf-8")
    hit_limit = _run_cli(tmp_path / "trunc_run", "--project", "example", fixtures=trunc)
    assert hit_limit.returncode == 1 and "limit" in hit_limit.stderr.lower()


def _read_calls(log_path: Path) -> list[dict[str, Any]]:
    return [json.loads(x) for x in log_path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj), encoding="utf-8")


def _cache_bytes(**kw: Any) -> bytes:
    base: dict[str, Any] = {
        "schema": CACHE_SCHEMA,
        "refinery_version": __version__,
        "project": "example",
        "repo": "owner/example",
        "issues": {},
        "pulls": {},
    }
    base.update(kw)
    return json.dumps(base).encode()


def _poisoned_issue_3() -> dict[str, Any]:
    return {
        "3": {
            "updated_at": "2026-12-09T09:00:00+00:00",
            "task": {"stop_notes": []},
        }
    }


def test_cache_partial_invalidation_and_blocker_refresh(tmp_path: Path) -> None:
    fx, cache_dir = tmp_path / "fx", tmp_path / "cache"
    fx.mkdir()
    for name in ("agents_md", "issues", "issue_details", "pulls", "pr_details"):
        shutil.copy2(FIXTURES_DIR / f"{name}.json", fx / f"{name}.json")

    # Local #2 and #6 are CLOSED; only same-repo #5 (matching URL) tracks local state.
    issue_details = json.loads((fx / "issue_details.json").read_text(encoding="utf-8"))
    issue_details["3"]["blockedBy"]["nodes"] = [
        {"number": 5, "state": "OPEN", "url": "https://github.com/owner/example/issues/5"},
        {"number": 6, "state": "OPEN", "url": "https://github.com/other/repo/issues/6"},
        {"number": 2, "state": "OPEN"},
    ]
    _write_json(fx / "issue_details.json", issue_details)

    def _collect(log: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[tuple[str, int]]]:
        lp = tmp_path / log
        p = _run_cli(
            tmp_path, "--project", "example", fixtures=fx, cache_dir=cache_dir, log_path=lp
        )
        assert p.returncode == 0 and p.stderr == "", p.stderr
        calls = _read_calls(lp)
        det = [(c["object_type"], c["number"]) for c in calls if c["kind"] == "detail"]
        return json.loads(p.stdout), calls, det

    # Run 1: cold fetch populates minimal normalized cache; pr list requests statusCheckRollup.
    data1, calls1, det1 = _collect("r1.jsonl")
    assert len(det1) == 5
    pr_list = next(c for c in calls1 if c["kind"] == "list" and c["object_type"] == "pulls")
    assert "statusCheckRollup" in " ".join(pr_list["args"])
    assert next(t for t in data1["tasks"] if t["issue"] == 3)["blocked_by"] == [2, 5, 6]
    cache_text = (cache_dir / "github" / "example.json").read_text(encoding="utf-8")
    assert "github.com" not in cache_text and "Stopped awaiting" not in cache_text

    # CI check transition on PR #11 without bumping updatedAt refreshes checks with 0 detail calls.
    pulls = json.loads((fx / "pulls.json").read_text(encoding="utf-8"))
    next(pr for pr in pulls if pr["number"] == 11)["statusCheckRollup"] = [
        {"__typename": "CheckRun", "status": "COMPLETED", "conclusion": "SUCCESS"}
    ]
    _write_json(fx / "pulls.json", pulls)
    data_ci, _, det_ci = _collect("r_ci.jsonl")
    assert (
        det_ci == []
        and next(t for t in data_ci["tasks"] if t["issue"] == 3)["pr"]["checks"] == "pass"
    )

    # Bump updatedAt on task #3 -> only issue #3 detail is refetched.
    issues = json.loads((fx / "issues.json").read_text(encoding="utf-8"))
    next(i for i in issues if i["number"] == 3)["updatedAt"] = "2026-12-10T09:00:00Z"
    _write_json(fx / "issues.json", issues)
    issue_details["3"]["comments"].append(
        {
            "url": "https://github.com/owner/example/issues/3#issuecomment-9004",
            "createdAt": "2026-12-10T08:55:00Z",
            "body": "Second stop note.\n\n*Posted by an agent session.*",
        }
    )
    _write_json(fx / "issue_details.json", issue_details)
    data2, _, det2 = _collect("r2.jsonl")
    assert det2 == [("issue", 3)]
    t3_notes = next(t for t in data2["tasks"] if t["issue"] == 3)["stop_notes"]
    assert [n["comment"] for n in t3_notes] == [9001, 9004]

    # Bump updatedAt on PR #11 -> only PR #11 detail is refetched.
    next(pr for pr in pulls if pr["number"] == 11)["updatedAt"] = "2026-12-10T10:00:00Z"
    _write_json(fx / "pulls.json", pulls)
    pr_details = json.loads((fx / "pr_details.json").read_text(encoding="utf-8"))
    pr_details["11"]["reviews"] = [
        {
            "submittedAt": "2026-12-10T09:50:00Z",
            "body": "## Review Round 1\n- `R1` | note | a.py:1 | Nit | confirmed",
        }
    ]
    _write_json(fx / "pr_details.json", pr_details)
    data3, _, det3 = _collect("r3.jsonl")
    assert det3 == [("pull", 11)]
    assert next(t for t in data3["tasks"] if t["issue"] == 3)["reviews"] == [
        {"round": 1, "findings": [{"id": "R1", "severity": "note", "status": "confirmed"}]}
    ]

    # Bump updatedAt on closed exploration #4 -> only issue #4 detail is refetched.
    next(i for i in issues if i["number"] == 4)["updatedAt"] = "2026-12-10T11:00:00Z"
    _write_json(fx / "issues.json", issues)
    issue_details["4"]["comments"][0]["body"] = (
        "## What was achieved\nUpdated ordering.\n## Approach and why\nSparse.\n"
        "## Tried and dropped\nNone.\n## Known issues and risks\nNone.\n"
    )
    _write_json(fx / "issue_details.json", issue_details)
    data4, _, det4 = _collect("r4.jsonl")
    assert det4 == [("issue", 4)]
    assert data4["explorations"][0]["summary"]["sections"]["achieved"] == "Updated ordering."

    # Closing same-repo blocker #5 refreshes blocked_by with 0 detail calls; #2 and #6 stay open.
    it5 = next(i for i in issues if i["number"] == 5)
    it5["state"], it5["updatedAt"] = "CLOSED", "2026-12-10T12:00:00Z"
    _write_json(fx / "issues.json", issues)
    data5, _, det5 = _collect("r5.jsonl")
    assert det5 == [] and next(t for t in data5["tasks"] if t["issue"] == 3)["blocked_by"] == [2, 6]

    # So does closing #6 of the other repository, although issue #3 itself does not change.
    issue_details["3"]["blockedBy"]["nodes"][1]["state"] = "CLOSED"
    _write_json(fx / "issue_details.json", issue_details)
    data6, _, det6 = _collect("r6.jsonl")
    assert det6 == [] and next(t for t in data6["tasks"] if t["issue"] == 3)["blocked_by"] == [2]


@pytest.mark.parametrize(
    "corrupt_payload",
    [
        b"{not valid json",
        b"\xff\xfe\x00invalid-utf8",
        b"[" * 5000 + b"]" * 5000,
        _cache_bytes(schema="refinery.github_cache/999", issues=_poisoned_issue_3()),
        _cache_bytes(refinery_version="0.0.0-old", issues=_poisoned_issue_3()),
        _cache_bytes(project="other-proj", issues=_poisoned_issue_3()),
        _cache_bytes(repo="other/repo", issues=_poisoned_issue_3()),
        _cache_bytes(issues={"2": "not-an-entry"}),
        _cache_bytes(
            issues={
                "3": {
                    "updated_at": "2026-12-09T09:00:00+00:00",
                    "task": {
                        "stop_notes": [{"comment": 1, "created": "2026-12-09T08:30:00+05:00"}],
                    },
                }
            }
        ),
        _cache_bytes(
            pulls={
                "11": {
                    "updated_at": "2026-12-09T10:00:00+00:00",
                    "summary": {"schema": "refinery.summary/1", "sections": {}, "problems": []},
                    "reviews": [],
                    "unparsed_review_lines": 0,
                    "deviations": ["poison"],
                }
            }
        ),
        _cache_bytes(
            issues={
                "3": {
                    "updated_at": "2026-12-09T09:00:00+00:00",
                    "task": {
                        "stop_notes": {},
                    },
                }
            }
        ),
        _cache_bytes(
            pulls={
                "11": {
                    "updated_at": "2026-12-09T10:00:00+00:00",
                    "summary": {
                        "schema": "refinery.summary/1",
                        "sections": {
                            "achieved": "a",
                            "approach": "b",
                            "tried": "c",
                            "issues": "d",
                        },
                        "problems": [{"section": [], "kind": "empty"}],
                    },
                    "reviews": [],
                    "unparsed_review_lines": 0,
                    "deviations": [],
                }
            }
        ),
        _cache_bytes(
            pulls={
                "11": {
                    "updated_at": "2026-12-09T10:00:00+00:00",
                    "summary": {
                        "schema": "refinery.summary/1",
                        "sections": {
                            "achieved": "a",
                            "approach": "b",
                            "tried": "c",
                            "issues": "d",
                        },
                        "problems": [],
                    },
                    "reviews": [
                        {
                            "round": 1,
                            "findings": [{"id": "F1", "severity": {}, "status": "confirmed"}],
                        }
                    ],
                    "unparsed_review_lines": 0,
                    "deviations": [],
                }
            }
        ),
    ],
)
def test_corrupt_cache_falls_back_and_heals(tmp_path: Path, corrupt_payload: bytes) -> None:
    expected = json.loads((FIXTURES_DIR / "expected.json").read_text(encoding="utf-8"))
    cache_dir = tmp_path / "cache"
    cache_file = cache_dir / "github" / "example.json"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(corrupt_payload)

    log1, log2 = tmp_path / "heal1.jsonl", tmp_path / "heal2.jsonl"
    p1 = _run_cli(tmp_path, "--project", "example", cache_dir=cache_dir, log_path=log1)
    assert p1.returncode == 0 and p1.stderr == "", p1.stderr
    assert _strip_collected(json.loads(p1.stdout)) == _strip_collected(expected)
    assert any(c["kind"] == "detail" for c in _read_calls(log1))

    p2 = _run_cli(tmp_path, "--project", "example", cache_dir=cache_dir, log_path=log2)
    assert p2.returncode == 0 and p2.stderr == "", p2.stderr
    assert _strip_collected(json.loads(p2.stdout)) == _strip_collected(expected)
    assert {c["kind"] for c in _read_calls(log2)} == {"list"}


def test_cache_since_preserves_older_entries_and_xdg_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REFINERY_CACHE_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert default_cache_dir() == tmp_path / "xdg" / "tetrafoundry-refinery"
    monkeypatch.setenv("XDG_CACHE_HOME", "relative/cache")
    assert default_cache_dir() == Path.home() / ".cache" / "tetrafoundry-refinery"
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    assert default_cache_dir() == Path.home() / ".cache" / "tetrafoundry-refinery"

    xdg_dir, vault_copy = tmp_path / "xdg_cli", tmp_path / "vault"
    shutil.copytree(FIXTURES_DIR / "vault", vault_copy)
    before_vault = sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*"))

    def _run_xdg(log_name: str, *extra_args: str) -> subprocess.CompletedProcess[str]:
        return _run_cli(
            tmp_path,
            "--project",
            "example",
            *extra_args,
            vault=vault_copy,
            use_default_cache=True,
            log_path=tmp_path / log_name,
            extra_env={"XDG_CACHE_HOME": str(xdg_dir)},
        )

    r1 = _run_xdg("s1.jsonl")
    assert r1.returncode == 0 and r1.stderr == "", r1.stderr
    cache_file = xdg_dir / "tetrafoundry-refinery" / "github" / "example.json"
    assert cache_file.is_file()
    assert sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*")) == before_vault

    # Cache inside REFINERY_VAULT (including case-variant on case-insensitive FS) exits 2.
    in_vault = _run_cli(
        tmp_path, "--project", "example", vault=vault_copy, cache_dir=vault_copy / "cache"
    )
    assert in_vault.returncode == 2 and "refinery_vault" in in_vault.stderr.lower()
    upper_vault = vault_copy.parent / "VAULT"
    if upper_vault.exists() and os.path.samefile(upper_vault, vault_copy):
        ci_vault = _run_cli(
            tmp_path, "--project", "example", vault=vault_copy, cache_dir=upper_vault / "cache"
        )
        assert ci_vault.returncode == 2 and "refinery_vault" in ci_vault.stderr.lower()
    assert sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*")) == before_vault

    # --since hits cache without evicting unchanged older items (#2, PR #10).
    r2 = _run_xdg("s2.jsonl", "--since", "2026-12-09T00:00:00Z")
    assert r2.returncode == 0 and {c["kind"] for c in _read_calls(tmp_path / "s2.jsonl")} == {
        "list"
    }
    r3 = _run_xdg("s3.jsonl")
    assert r3.returncode == 0 and {c["kind"] for c in _read_calls(tmp_path / "s3.jsonl")} == {
        "list"
    }
    assert _strip_collected(json.loads(r1.stdout)) == _strip_collected(json.loads(r3.stdout))

    # Symlink and symlink-loop cache files fall back cleanly and are atomically replaced.
    target = tmp_path / "outside.json"
    target.write_text('{"sentinel": true}', encoding="utf-8")
    for link_target in (target, cache_file):
        cache_file.unlink()
        cache_file.symlink_to(link_target)
        res = _run_xdg(f"s_sym_{link_target.name}.jsonl")
        assert res.returncode == 0 and not cache_file.is_symlink()
        assert any(
            c["kind"] == "detail" for c in _read_calls(tmp_path / f"s_sym_{link_target.name}.jsonl")
        )
    assert target.read_text(encoding="utf-8") == '{"sentinel": true}'

    # Unwritable cache path warns on stderr while still printing valid records.
    not_a_dir = tmp_path / "not_a_dir"
    not_a_dir.write_text("file", encoding="utf-8")
    r5 = _run_cli(tmp_path, "--project", "example", cache_dir=not_a_dir)
    assert r5.returncode == 0 and "warning" in r5.stderr.lower() and "cache" in r5.stderr.lower()
    assert _strip_collected(json.loads(r5.stdout)) == _strip_collected(json.loads(r1.stdout))


def test_collect_github_adr_0002_trailing_attribution_and_fake_gh_field_projection(
    tmp_path: Path,
) -> None:
    """PR/exploration summaries drop trailing attribution (ADR-0002) and fake gh projects --json."""
    fx = tmp_path / "fx"
    shutil.copytree(FIXTURES_DIR, fx)
    pr_details = json.loads((fx / "pr_details.json").read_text(encoding="utf-8"))
    pr_details["11"]["body"] += "\nGenerated by External CLI\n"
    _write_json(fx / "pr_details.json", pr_details)
    issue_details = json.loads((fx / "issue_details.json").read_text(encoding="utf-8"))
    issue_details["4"]["comments"][0]["body"] += (
        "\n*Posted by an agent session.*\n\nCo-Authored-By: Tool <tool@example.invalid>\n"
    )
    _write_json(fx / "issue_details.json", issue_details)

    proc = _run_cli(tmp_path, "--project", "example", fixtures=fx, cache_dir=tmp_path / "cache")
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    task3 = next(t for t in data["tasks"] if t["issue"] == 3)
    assert task3["pr"]["summary"]["sections"]["issues"] == "Blocked on pivot tolerance."
    assert task3["pr"]["summary"]["problems"] == []
    assert data["explorations"][0]["summary"]["sections"]["issues"] == "None."
    assert data["explorations"][0]["summary"]["problems"] == []

    # Fake gh projects only requested --json fields and rejects missing --json.
    fake_gh = FIXTURES_DIR / "bin" / "gh"
    env = {**os.environ, "FAKE_GH_FIXTURES": str(FIXTURES_DIR)}
    proj = subprocess.run(
        [str(fake_gh), "issue", "list", "--repo", "owner/example", "--json", "number,state"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proj.returncode == 0, proj.stderr
    items = json.loads(proj.stdout)
    assert items and all(set(item) == {"number", "state"} for item in items)
    missing_json = subprocess.run(
        [str(fake_gh), "issue", "list", "--repo", "owner/example"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert missing_json.returncode == 1


def test_collect_github_cache_symlink_anchoring_and_review_parser_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """GA6 O_NOFOLLOW cache anchoring / vault revalidation and GA11 container fences & 1-pipe."""
    import refinery.collect as collect_mod
    from refinery.collect import collect_github, parse_review_comment

    # GA11 + A-F12 + A2-F10: list/blockquote fences (6-space inner + under-indented next fence).
    fenced_body = (
        "## Review Round 1\n"
        "- ```markdown\n"
        "  F0 | blocking | a.py:1 | Example only | confirmed\n"
        "  ```\n"
        "- ~~~markdown\n"
        "      ~~~\n"
        "  F8 | blocking | x.py:1 | Inner over-indented fence | confirmed\n"
        "  ~~~\n"
        "- ~~~markdown\n"
        "  example inside unclosed list fence\n"
        "~~~\n"
        "F7 | blocking | y.py:1 | Top-level fenced after dedent | confirmed\n"
        "~~~\n"
        "> ```text\n"
        "> F9 | blocking | b.py:2 | Quoted example | confirmed\n"
        "> ```\n"
        "- `F1` | should-fix | c.py:3 | Real bug | confirmed\n"
    )
    findings, unparsed = parse_review_comment(fenced_body)
    assert findings == [{"id": "F1", "severity": "should-fix", "status": "confirmed"}]
    assert unparsed == 0

    # GA11 + A-F13/F-F9 + A2-F11/F2-F12: malformed 1-pipe counts in both headed & unheaded merges.
    malformed_body = (
        "## Review Round 1\n"
        "F1 | blocking\n"
        "`A-F2` | should-fix\n"
        "F3 | blocking: wrong answer\n"
        "F4 | **fixed** in abc\n"
        "F5 | critical\n"
        "F6 |\n"
        "Use a | b in Python.\n"
        "foo | bar\n"
    )
    m_findings, m_unparsed = parse_review_comment(malformed_body)
    assert m_findings == [] and m_unparsed == 6
    merged_rounds, merged_unparsed = collect_mod._merge_pr_reviews(
        [{"submittedAt": "2026-12-10T00:00:00Z", "body": "F5 | critical\nF6 |\nfoo | bar\n"}]
    )
    assert merged_rounds == [] and merged_unparsed == 2

    # A-F11/F-F10 + A2-F14: pre-fix v1 cache invalidates PR #11 specifically and upgrades to /2.
    old_cache_dir = tmp_path / "old_cache"
    old_cache_file = old_cache_dir / "github" / "example.json"
    old_cache_file.parent.mkdir(parents=True)
    old_cache_file.write_bytes(
        _cache_bytes(
            schema="refinery.github_cache/1",
            pulls={
                "11": {
                    "updated_at": "2026-12-09T10:00:00+00:00",
                    "summary": {
                        "schema": "refinery.summary/1",
                        "sections": {
                            "achieved": "stale",
                            "approach": "stale",
                            "tried": "stale",
                            "issues": "stale",
                        },
                        "problems": [],
                    },
                    "reviews": [{"round": 1, "findings": []}],
                    "unparsed_review_lines": 99,
                    "deviations": [],
                }
            },
        )
    )
    log_upg = tmp_path / "upg.jsonl"
    upg = _run_cli(tmp_path, "--project", "example", cache_dir=old_cache_dir, log_path=log_upg)
    assert upg.returncode == 0 and upg.stderr == "", upg.stderr
    upg_details = [
        (c["object_type"], c["number"]) for c in _read_calls(log_upg) if c["kind"] == "detail"
    ]
    assert ("pull", 11) in upg_details
    upg_data = json.loads(upg.stdout)
    assert upg_data["unparsed_review_lines"] != 99
    pr11 = next(t["pr"] for t in upg_data["tasks"] if t["pr"] and t["pr"]["number"] == 11)
    assert pr11["summary"]["sections"]["achieved"] != "stale"
    assert json.loads(old_cache_file.read_text("utf-8"))["schema"] == "refinery.github_cache/3"

    # GA6: swapping cache_dir/github to a symlink inside REFINERY_VAULT mid-run must not write
    # into the vault and must warn cleanly while returning valid records.
    vault_copy = tmp_path / "vault"
    shutil.copytree(FIXTURES_DIR / "vault", vault_copy)
    (vault_copy / "Private").mkdir()
    before_vault = sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*"))

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setenv("PATH", f"{FIXTURES_DIR / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(FIXTURES_DIR))

    real_gh_list = collect_mod._gh_list
    swapped = False

    def _swap_github_subdir(*args: Any, **kwargs: Any) -> list[Any]:
        nonlocal swapped
        if not swapped:
            swapped = True
            (cache_dir / "github").symlink_to(vault_copy / "Private", target_is_directory=True)
        return real_gh_list(*args, **kwargs)

    monkeypatch.setattr(collect_mod, "_gh_list", _swap_github_subdir)
    res = collect_github(vault_copy, "example", cache_dir=cache_dir)
    err = capsys.readouterr().err
    assert res["schema"] == "refinery.records/1"
    assert "warning" in err.lower() and "cache" in err.lower()
    assert sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*")) == before_vault
    assert list((vault_copy / "Private").iterdir()) == []

    # GA6: swapping cache_dir itself to a symlink into REFINERY_VAULT mid-run is also caught.
    cache_dir2 = tmp_path / "cache2"
    cache_dir2.mkdir()
    swapped2 = False

    def _swap_cache_root(*args: Any, **kwargs: Any) -> list[Any]:
        nonlocal swapped2
        if not swapped2:
            swapped2 = True
            cache_dir2.rmdir()
            cache_dir2.symlink_to(vault_copy / "Private", target_is_directory=True)
        return real_gh_list(*args, **kwargs)

    monkeypatch.setattr(collect_mod, "_gh_list", _swap_cache_root)
    res2 = collect_github(vault_copy, "example", cache_dir=cache_dir2)
    err2 = capsys.readouterr().err
    assert res2["schema"] == "refinery.records/1"
    assert "warning" in err2.lower() and "cache" in err2.lower()
    assert sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*")) == before_vault
    assert list((vault_copy / "Private").iterdir()) == []

    # A-F10/F-F1: swapping an ancestor of a non-existent cache dir to a vault symlink right before
    # directory creation must not create any directory inside REFINERY_VAULT.
    parent_dir = tmp_path / "anc_parent"
    parent_dir.mkdir()
    nested_cache = parent_dir / "nested" / "cache"
    real_open = collect_mod.os.open
    swapped_anc = False

    def _swap_before_walk(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        nonlocal swapped_anc
        if not swapped_anc and path == parent_dir.resolve() and kwargs.get("dir_fd") is None:
            swapped_anc = True
            parent_dir.rmdir()
            parent_dir.symlink_to(vault_copy / "Private", target_is_directory=True)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(collect_mod, "_gh_list", real_gh_list)
    monkeypatch.setattr(collect_mod.os, "open", _swap_before_walk)
    res3 = collect_github(vault_copy, "example", cache_dir=nested_cache)
    monkeypatch.undo()
    err3 = capsys.readouterr().err
    assert res3["schema"] == "refinery.records/1" and swapped_anc is True
    assert "warning" in err3.lower() and "cache" in err3.lower()
    assert sorted(p.relative_to(vault_copy) for p in vault_copy.rglob("*")) == before_vault
    assert list((vault_copy / "Private").iterdir()) == []

    # A2-F12/F2-F10: moving the verified anchor into REFINERY_VAULT right before mkdir must not
    # create any child directory inside the vault.
    move_parent = tmp_path / "move_parent"
    move_parent.mkdir()
    moved_dest = vault_copy / "Private" / "moved_anchor"
    real_open2 = collect_mod.os.open
    moved_flag = False

    def _move_before_mkdir(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        nonlocal moved_flag
        if not moved_flag and path == "nested" and kwargs.get("dir_fd") is not None:
            moved_flag = True
            move_parent.rename(moved_dest)
        return real_open2(path, flags, *args, **kwargs)

    monkeypatch.setenv("PATH", f"{FIXTURES_DIR / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(FIXTURES_DIR))
    monkeypatch.setattr(collect_mod.os, "open", _move_before_mkdir)
    res4 = collect_github(vault_copy, "example", cache_dir=move_parent / "nested" / "cache")
    monkeypatch.undo()
    err4 = capsys.readouterr().err
    assert res4["schema"] == "refinery.records/1" and moved_flag is True
    assert "warning" in err4.lower() and "cache" in err4.lower()
    assert list(moved_dest.iterdir()) == []
