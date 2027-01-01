"""Acceptance tests for tf-refinery digest data (M3 A5, A6, A7)."""

from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from refinery import digest
from refinery.claims import validate_records
from refinery.cli import main

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DIGEST_DIR = FIXTURES_DIR / "digest"
CLOCK = datetime(2026, 12, 10, 7, 0, 0, tzinfo=UTC)
SINCE = "2026-12-09T00:00:00Z"


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Any:
    """Run ``digest data`` against the fake gh with the fixture clock."""
    fake_bin = FIXTURES_DIR / "collect_github" / "bin"
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(DIGEST_DIR / "gh"))
    monkeypatch.setenv("FAKE_GH_LOG", str(tmp_path / "gh.jsonl"))
    monkeypatch.setenv("REFINERY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("REFINERY_MACHINE", raising=False)
    monkeypatch.setattr(digest, "_utc_now", lambda: CLOCK)

    def _run(*args: str, vault: Path = DIGEST_DIR / "vault") -> dict[str, Any]:
        monkeypatch.setenv("REFINERY_VAULT", str(vault))
        code = main(["digest", "data", *args])
        out, err = capsys.readouterr()
        assert (code, err) == (0, "")
        return json.loads(out)

    return _run


def _by_name(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {project["name"]: project for project in data["projects"]}


def _expected_items() -> dict[str, list[dict[str, str]]]:
    return json.loads((DIGEST_DIR / "expected_items.json").read_text("utf-8"))


def test_m3_needs_you_items(run: Any) -> None:
    """A5: needs_you holds exactly the expected items, whatever --since is."""
    for since in (SINCE, "2026-12-10T06:00:00Z"):
        data = run("--since", since)
        assert data["schema"] == "refinery.digest_data/1"
        assert data["since"] == since and data["collected"] == "2026-12-10T07:00:00Z"
        project = _by_name(data)["example"]
        assert project["needs_you"] == _expected_items()["example"]
        assert {item["kind"] for item in project["needs_you"]} == {
            "pull_request",
            "decision",
            "adr",
            "gate",
            "blocked_by_decision",
        }


def test_m3_follower_items_wait_for_maintainer(run: Any) -> None:
    """A6: items of a followed project are never in needs_you."""
    projects = _by_name(run("--since", SINCE))
    upstream = projects["upstream"]
    assert upstream["role"] == "follower"
    assert upstream["needs_you"] == []
    assert upstream["waiting_for_maintainer"] == _expected_items()["upstream"]
    assert projects["example"]["waiting_for_maintainer"] == []


def _vault_with_digests(tmp_path: Path, notes: dict[str, str]) -> Path:
    vault = tmp_path / "vault"
    shutil.copytree(DIGEST_DIR / "quiet_vault", vault)
    folder = vault / "Refinery" / "Digests"
    folder.mkdir()
    for name, text in notes.items():
        (folder / name).write_text(text, encoding="utf-8")
    return vault


def _note(time: str) -> str:
    return f"# Digest\n\nText.\n\n## Provenance\n\n- {digest.DIGEST_TIME_LABEL} {time}\n"


def test_m3_since_default(run: Any, tmp_path: Path) -> None:
    """A7: --since defaults to the newest digest note, and to 24 hours without one."""
    vault = _vault_with_digests(
        tmp_path,
        {
            "2026-12-07 Digest.md": _note("2026-12-07T07:00:03Z"),
            "2026-12-08 Digest.md": _note("2026-12-08T07:00:05Z"),
            "Notes.md": _note("2026-12-09T09:09:09Z"),
        },
    )
    assert run(vault=vault)["since"] == "2026-12-08T07:00:05Z"
    assert run(vault=DIGEST_DIR / "quiet_vault")["since"] == "2026-12-09T07:00:00Z"


def test_since_default_skips_notes_without_a_usable_time(run: Any, tmp_path: Path) -> None:
    valid = _note("2026-12-06T07:00:00Z")
    vault = _vault_with_digests(
        tmp_path,
        {
            "2026-12-06 Digest.md": valid,
            "2026-12-07 Digest.md": "# Digest\n\nNo provenance.\n",
            "2026-12-08 Digest.md": _note("2026-13-08T07:00:00Z"),
            "2026-12-08a Digest.md": _note("2026-12-08T07:00:00Z"),
            "2026-12-10 Digest.md": _note("0001-01-01T00:00:00+01:00"),
            # Only the Provenance section counts, and a time in the future is ignored.
            "2026-12-09 Digest.md": f"{digest.DIGEST_TIME_LABEL} 2026-12-09T07:00:00Z\n",
            "2026-12-31 Digest.md": _note("2026-12-31T07:00:00Z"),
        },
    )
    assert run(vault=vault)["since"] == "2026-12-06T07:00:00Z"


def test_changed_lists_and_records(run: Any) -> None:
    """Changes are cut by --since; the records stay complete and valid."""
    projects = _by_name(run("--since", SINCE))
    assert list(projects) == ["example", "upstream"]  # digest: false is left out
    example = projects["example"]
    assert example["changed"] == {
        "milestones": [],
        "tasks": ["issue:2", "pr:10"],
        "pulls": ["pr:14", "pr:15", "pr:20"],
        "explorations": ["issue:9"],
        "decisions": ["issue:8"],
    }
    assert validate_records(example["records"])["project"] == "example"
    assert [task["issue"] for task in example["records"]["tasks"]] == [2, 4, 5, 6, 16]
    assert {p["number"] for p in example["records"]["pulls"] if p["bot"]} == {14, 15}


def _edit(path: Path, number: int, **fields: Any) -> None:
    rows = json.loads(path.read_text("utf-8"))
    next(row for row in rows if row["number"] == number).update(fields)
    path.write_text(json.dumps(rows), encoding="utf-8")


def _closes(*numbers: int) -> list[dict[str, Any]]:
    repository = {"owner": {"login": "owner"}, "name": "example"}
    return [{"number": number, "repository": repository} for number in numbers]


def test_needs_you_edge_cases(run: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gh = tmp_path / "gh"
    shutil.copytree(DIGEST_DIR / "gh", gh)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(gh))
    example = gh / "owner__example"
    # Task 5 also waits for issue 7 of another repository; task 6 only for that one.
    details = json.loads((example / "issue_details.json").read_text("utf-8"))
    foreign = {"number": 7, "state": "OPEN", "url": "https://github.com/other/lib/issues/7"}
    details["5"]["blockedBy"]["nodes"].append(foreign)
    details["6"]["blockedBy"]["nodes"] = [foreign]
    # GitHub reports one more blocker of task 16 than it lists.
    details["16"]["blockedBy"] = {**details["5"]["blockedBy"], "totalCount": 2}
    details["16"]["blockedBy"]["nodes"] = details["5"]["blockedBy"]["nodes"][:1]
    (example / "issue_details.json").write_text(json.dumps(details), "utf-8")
    # One proposal without a number answers two open decisions; another is ready.
    _edit(example / "issues.json", 8, state="OPEN")
    title = "ADR-TBD: joint proposal"
    _edit(example / "pulls.json", 12, title=title, closingIssuesReferences=_closes(7, 8))
    _edit(example / "pulls.json", 13, title="ADR-0002: new format")

    items = _by_name(run("--since", SINCE))["example"]["needs_you"]
    assert [item for item in items if item["kind"] == "blocked_by_decision"] == []
    # Each question keeps its own title, although one proposal answers both.
    assert [(i["evidence"], i["title"]) for i in items if i["kind"] == "decision"] == [
        ("issue:7", "Decision: pivot tolerance"),
        ("issue:8", "Decision: fixture naming"),
    ]
    assert [item for item in items if item["evidence"] in {"pr:12", "pr:13"}] == [
        {
            "kind": "adr",
            "evidence": "pr:12",
            "title": title,
            "need": "Needs a decision on the proposal (still a draft).",
        },
        {
            "kind": "adr",
            "evidence": "pr:13",
            "title": "ADR-0002: new format",
            "need": "Needs a decision on the proposal; ready for review; no checks are configured.",
        },
    ]


def test_closed_foreign_blocker_is_seen_without_a_change_of_the_task(
    run: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = tmp_path / "gh"
    shutil.copytree(DIGEST_DIR / "gh", gh)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(gh))
    path = gh / "owner__example" / "issue_details.json"
    details = json.loads(path.read_text("utf-8"))
    foreign = {"number": 99, "state": "OPEN", "url": "https://github.com/other/lib/issues/99"}
    details["5"]["blockedBy"]["nodes"].append(foreign)
    for state, expected in (("OPEN", []), ("CLOSED", ["issue:5"])):
        foreign["state"] = state
        path.write_text(json.dumps(details), "utf-8")
        items = _by_name(run("--since", SINCE))["example"]["needs_you"]
        waiting = [i["evidence"] for i in items if i["kind"] == "blocked_by_decision"]
        assert waiting == expected


def test_unreadable_blocker_is_not_taken_for_a_decision(
    run: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = tmp_path / "gh"
    shutil.copytree(DIGEST_DIR / "gh", gh)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(gh))
    path = gh / "owner__example" / "issue_details.json"
    details = json.loads(path.read_text("utf-8"))
    nodes = details["5"]["blockedBy"]["nodes"]
    details["5"]["blockedBy"] = {"nodes": [*nodes, None], "totalCount": 2}
    path.write_text(json.dumps(details), "utf-8")
    items = _by_name(run("--since", SINCE))["example"]["needs_you"]
    assert "issue:5" not in [item["evidence"] for item in items]


def test_items_and_changes_name_the_pull_request(
    run: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gh = tmp_path / "gh"
    shutil.copytree(DIGEST_DIR / "gh", gh)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(gh))
    pulls = gh / "owner__example" / "pulls.json"
    now = "2026-12-09T12:00:00Z"
    _edit(pulls, 11, title="Jacobi, second attempt", updatedAt=now)
    _edit(pulls, 12, closingIssuesReferences=_closes(7), updatedAt=now)
    example = _by_name(run("--since", SINCE))["example"]
    titles = {item["evidence"]: item["title"] for item in example["needs_you"]}
    assert titles["pr:11"] == "Jacobi, second attempt"
    # Only the pull requests changed, not the issues they belong to.
    assert example["changed"]["tasks"] == ["issue:2", "pr:10", "pr:11"]
    assert example["changed"]["decisions"] == ["pr:12", "issue:8"]


def test_new_pull_requests(run: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Merged since --since, or changed since then and ready: the ones a digest describes."""
    projects = _by_name(run("--since", SINCE))
    found = {item["evidence"]: item for item in projects["example"]["pull_requests"]}
    assert {handle: item["status"] for handle, item in found.items()} == {
        "pr:10": "merged",
        "pr:15": "merged",
        "pr:20": "merged",
    }
    assert found["pr:15"]["bot"] and not found["pr:20"]["bot"] and not found["pr:10"]["bot"]
    assert found["pr:10"]["title"] == "M1.T0: baseline solver"
    assert found["pr:10"]["summary"]["sections"]["achieved"] == "Implemented the baseline solver."
    assert [item["status"] for item in projects["upstream"]["pull_requests"]] == ["ready"]

    gh = tmp_path / "gh"
    shutil.copytree(DIGEST_DIR / "gh", gh)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(gh))
    pulls = gh / "owner__example" / "pulls.json"
    now = "2026-12-09T12:00:00Z"
    _edit(pulls, 20, mergedAt="2026-11-01T00:00:00Z")  # an old one with a new comment
    _edit(pulls, 17, updatedAt=now)  # its checks fail
    _edit(pulls, 19, updatedAt=now)  # a draft
    _edit(pulls, 10, title="ADR-0002: storage format", closingIssuesReferences=[])
    _edit(pulls, 12, isDraft=False, updatedAt=now)
    items = _by_name(run("--since", SINCE))["example"]["pull_requests"]
    found = {item["evidence"]: (item["status"], item["adr"]) for item in items}
    assert found == {
        "pr:10": ("merged", True),
        "pr:12": ("ready", True),
        "pr:15": ("merged", False),
    }


def test_fractional_since_is_exact(run: Any) -> None:
    data = run("--since", "2026-12-09T10:00:00.500Z")
    assert data["since"] == "2026-12-09T10:00:00.500000Z"
    assert not any(_by_name(data)["example"]["changed"].values())


def test_quiet_flag(run: Any) -> None:
    assert run(vault=DIGEST_DIR / "quiet_vault")["quiet"] is True
    assert run("--since", SINCE)["quiet"] is False


def test_digest_data_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], run: Any
) -> None:
    monkeypatch.setenv("REFINERY_VAULT", str(DIGEST_DIR / "vault"))
    for bad in ("yesterday", "0001-01-01T00:00:00+01:00"):
        assert main(["digest", "data", "--since", bad]) == 2
        assert "--since" in capsys.readouterr().err
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(tmp_path))
    assert main(["digest", "data"]) == 1
    assert "project 'example'" in capsys.readouterr().err
    monkeypatch.setenv("REFINERY_VAULT", str(tmp_path))
    assert main(["digest", "data"]) == 2
