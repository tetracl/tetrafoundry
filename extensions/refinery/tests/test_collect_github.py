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
from refinery.collect import (
    _GH_LIST_LIMIT,
    _merge_pr_reviews,
    _parse_deviations,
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
) -> subprocess.CompletedProcess[str]:
    fake_bin = FIXTURES_DIR / "bin"
    gh_cfg = tmp_path / "gh_config"
    gh_cfg.mkdir(parents=True, exist_ok=True)
    skip = {"GITHUB_TOKEN", "REFINERY_MACHINE", "REFINERY_VAULT"}
    env = {k: v for k, v in os.environ.items() if not k.startswith("GH_") and k not in skip}
    env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}" if include_fake_gh else ""
    env["GH_CONFIG_DIR"] = str(gh_cfg)
    env["FAKE_GH_FIXTURES"] = str(fixtures)
    if vault is not None:
        env["REFINERY_VAULT"] = str(vault)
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
    assert data["decisions"] == [
        {
            "issue": 5,
            "adr": "ADR-0001",
            "title": "ADR-0001: pivot tolerance default",
            "state": "open",
        }
    ]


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
                    "statusCheckRollup": [{"__typename": "StatusContext", "state": "FAILURE"}],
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
