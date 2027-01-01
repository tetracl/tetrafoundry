"""Tests for --repo, tracked files, and pull request handles (ADR-0006, ADR-0008)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from refinery.claims import ClaimsInputError, check_claims, resolve_handle, validate_records
from refinery.cli import main

from tests._helpers import run_git

FACTS = {
    "schema": "refinery.facts/1",
    "id": "f",
    "project": "example",
    "created": "2026-12-10T00:00:00Z",
    "source": "test",
    "facts": {},
    "noise": {},
    "figures": [],
}


def _records(**sections: Any) -> dict[str, Any]:
    base = {"milestones": [], "tasks": [], "explorations": [], "decisions": []}
    return {"schema": "refinery.records/1", "project": "example", **base, **sections}


def _pull(**fields: Any) -> dict[str, Any]:
    sections = dict.fromkeys(("achieved", "approach", "tried", "issues"), "None.")
    return {
        "number": 1,
        "title": "t",
        "bot": False,
        "state": "merged",
        "draft": False,
        "ready": False,
        "merged_at": "2026-12-10T00:00:00Z",
        "checks": "none",
        "summary": {"schema": "refinery.summary/1", "sections": sections, "problems": []},
        "updated": "2026-12-10T00:00:00Z",
        **fields,
    }


def _decision(**fields: Any) -> dict[str, Any]:
    pull = {"number": 7, "state": "open", "draft": False}
    base = {"issue": None, "issue_state": None, "adr": "ADR-0001", "pr": pull}
    return {**base, "title": "t", "state": "open", **fields}


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str]:
    """A repository with a tracked and an untracked file; return it and its commit."""
    root = tmp_path / "repo"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "kept.py").write_text("a\nb\n", "utf-8")
    run_git(root, "init", "-q")
    run_git(root, "add", ".")
    identity = ("-c", "user.name=Test", "-c", "user.email=test@example.com")
    options = ("-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null")
    run_git(root, *identity, *options, "commit", "-q", "-m", "first")
    (root / "sub" / "new.py").write_text("a\n", "utf-8")
    return root, run_git(root, "rev-parse", "--short=8", "HEAD").stdout.strip()


def test_uncited_file_inside_a_repository_must_be_tracked(repo: tuple[Path, str]) -> None:
    root, _ = repo
    for base, prefix in ((root, "sub/"), (root / "sub", "")):
        assert resolve_handle(f"file:{prefix}kept.py:2", [], base_dir=base) is not None
        assert resolve_handle(f"file:{prefix}new.py", [], base_dir=base) is None
    # A name with pathspec characters is compared literally.
    (root / "sub" / "*.py").write_text("x\n", "utf-8")
    assert resolve_handle("file:sub/*.py", [], base_dir=root) is None
    # Git's own files are never evidence, also where a tracked file has the same name.
    (root / "config").write_text("x\n", "utf-8")
    run_git(root, "add", "config")
    assert resolve_handle("file:config", [], base_dir=root) is not None
    assert resolve_handle("file:.git/config", [], base_dir=root) is None
    assert resolve_handle("file:config", [], base_dir=root / ".git") is None
    # An untracked file in the place of a tracked directory is still untracked.
    (root / "dir").mkdir()
    (root / "dir" / "x.py").write_text("x\n", "utf-8")
    run_git(root, "add", "dir/x.py")
    (root / "dir" / "x.py").unlink()
    (root / "dir").rmdir()
    (root / "dir").write_text("x\n", "utf-8")
    assert resolve_handle("file:dir", [], base_dir=root) is None
    (root / "sub" / "link.py").symlink_to("new.py")
    run_git(root, "add", "sub/link.py")
    assert resolve_handle("file:sub/link.py", [], base_dir=root) is None


def test_repo_option_resolves_commits_from_elsewhere(
    repo: tuple[Path, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root, sha = repo
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    facts, draft, cands = (drafts / n for n in ("facts.json", "draft.md", "candidates.json"))
    facts.write_text(json.dumps(FACTS), "utf-8")
    draft.write_text(f"See file:sub/kept.py:2 at commit:{sha}.\n", "utf-8")
    evidence = [f"commit:{sha}", "file:sub/kept.py:2"]
    cand = {"id": "a", "text": "t", "affects": ["x"], "changes_decision": "yes"}
    doc = {
        "schema": "refinery.candidates/1",
        "candidates": [{**cand, "effect_key": None, "evidence": evidence}],
    }
    cands.write_text(json.dumps(doc), "utf-8")
    check, distill = ["check-claims", str(draft)], ["distill", str(cands)]
    tail = ["--facts", str(facts)]

    assert main([*check, *tail]) == 1
    capsys.readouterr()
    assert main([*check, *tail, "--repo", str(root)]) == 0
    capsys.readouterr()
    assert main([*distill, *tail]) == 0
    assert json.loads(capsys.readouterr().out)["dropped"] == ["a"]
    assert main([*distill, *tail, "--repo", str(root)]) == 0
    assert json.loads(capsys.readouterr().out)["main"] == ["a"]
    for command in (check, distill):
        for bad in (str(drafts), str(drafts / "missing"), "", " "):
            assert main([*command, *tail, "--repo", bad]) == 2
            assert "--repo" in capsys.readouterr().err

    # Without a cited commit, --repo never supplies a file, tracked or not.
    for name in ("kept.py", "new.py"):
        claims = check_claims(f"See file:sub/{name}.", [], base_dir=drafts, repo_dir=root)
        assert [c["resolved"] for c in claims["claims"]] == [False]


def test_repo_option_ignores_git_environment_and_checks_the_root(
    repo: tuple[Path, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, sha = repo
    other = tmp_path / "other"
    other.mkdir()
    run_git(other, "init", "-q")
    # Not a repository of its own: git would fall back to the one around it.
    nested = root / "nested"
    (nested / ".git").mkdir(parents=True)
    with pytest.raises(ClaimsInputError, match="--repo"):
        resolve_handle(f"commit:{sha}", [], repo_dir=nested)
    for handle in (f"commit:{sha}", "file:sub/kept.py"):
        assert resolve_handle(handle, [], base_dir=root, cited_commit=sha) is not None
        assert resolve_handle(handle, [], base_dir=nested, cited_commit=sha) is None
    monkeypatch.setenv("GIT_DIR", str(root / ".git"))
    assert resolve_handle(f"commit:{sha}", [], repo_dir=root) == f"git:{sha}"
    assert resolve_handle(f"commit:{sha}", [], repo_dir=other) is None


def test_pr_handles_resolve_in_pulls_and_decisions() -> None:
    records = _records(decisions=[_decision()], pulls=[_pull(number=8)])
    assert resolve_handle("pr:7", [], records) == "records:pr:7"
    assert resolve_handle("pr:8", [], records) == "records:pr:8"
    assert resolve_handle("pr:9", [], records) is None
    assert resolve_handle("issue:8", [], records) is None


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"number": "1"}, "number"),
        ({"title": None}, "title"),
        ({"bot": 1}, "bot"),
        ({"state": "ready"}, "state"),
        ({"draft": "false"}, "draft"),
        ({"ready": None}, "ready"),
        ({"merged_at": "yesterday"}, "merged_at"),
        ({"checks": "bogus"}, "checks"),
        ({"checks": []}, "checks"),
        ({"summary": None}, "summary"),
        ({"summary": {"schema": "no", "sections": {"achieved": 3}, "problems": []}}, "summary"),
        ({"updated": None}, "updated"),
    ],
)
def test_validate_records_checks_every_field_of_pulls(fields: dict[str, Any], named: str) -> None:
    validate_records(_records(pulls=[_pull(), _pull(merged_at=None, state="open")]))
    with pytest.raises(ClaimsInputError, match=rf"pulls\[0\]\.{named}"):
        validate_records(_records(pulls=[_pull(**fields)]))
    missing = {key: value for key, value in _pull().items() if key != named}
    with pytest.raises(ClaimsInputError, match=rf"pulls\[0\].*{named}"):
        validate_records(_records(pulls=[missing]))


@pytest.mark.parametrize(
    ("fields", "named"),
    [
        ({"issue": 1, "issue_state": "merged"}, "issue_state"),
        ({"issue": 1}, "issue_state"),
        ({"issue_state": "open"}, "issue_state"),
        ({"state": "closed"}, "state"),
        ({"issue": 1, "issue_state": "open", "pr": None, "state": "closed"}, "state"),
        ({"pr": {"number": 7, "state": "open"}}, "pr.*draft"),
        ({"pr": {"number": "7", "state": "open", "draft": False}}, "pr.number"),
        ({"pr": []}, "pr"),
        ({"pr": {"number": 7, "state": "open", "draft": False, "summary": {}}}, "pr.summary"),
        ({"pr": {"number": 7, "state": "open", "draft": False, "summary": None}}, "pr.summary"),
    ],
)
def test_validate_records_checks_decisions(fields: dict[str, Any], named: str) -> None:
    # Without a summary, as written before ADR-0009, and with one.
    validate_records(_records(decisions=[_decision()], pulls=[]))
    pull = {**_decision()["pr"], "summary": _pull()["summary"]}
    validate_records(_records(decisions=[_decision(pr=pull)], pulls=[]))
    with pytest.raises(ClaimsInputError, match=rf"decisions\[0\]\.{named}"):
        validate_records(_records(decisions=[_decision(**fields)], pulls=[]))


def test_validate_records_accepts_older_records() -> None:
    """Records from before ADR-0006 and ADR-0008 stay valid; newer ones must be complete."""
    old = {"issue": 1, "adr": None, "title": "t", "state": "open"}
    validate_records(_records(decisions=[old]))
    with pytest.raises(ClaimsInputError, match="issue_state"):
        validate_records(_records(decisions=[old], pulls=[]))
    # Either new field alone is half an upgrade.
    for half in ({"issue_state": "open"}, {"pr": None}):
        with pytest.raises(ClaimsInputError, match=r"decisions\[0\]"):
            validate_records(_records(decisions=[{**old, **half}]))
    for bad in ({}, None):
        with pytest.raises(ClaimsInputError, match="pulls"):
            validate_records(_records(pulls=bad))
