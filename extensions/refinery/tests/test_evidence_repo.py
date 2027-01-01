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
        assert main([*command, *tail, "--repo", str(drafts)]) == 2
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
    monkeypatch.setenv("GIT_DIR", str(root / ".git"))
    assert resolve_handle(f"commit:{sha}", [], repo_dir=root) == f"git:{sha}"
    assert resolve_handle(f"commit:{sha}", [], repo_dir=other) is None


def test_pr_handles_resolve_in_pulls_and_decisions() -> None:
    decision = {"issue": None, "adr": "ADR-0001", "pr": {"number": 7, "state": "open"}}
    records = _records(decisions=[decision], pulls=[{"number": 8, "state": "merged"}])
    assert resolve_handle("pr:7", [], records) == "records:pr:7"
    assert resolve_handle("pr:8", [], records) == "records:pr:8"
    assert resolve_handle("pr:9", [], records) is None
    assert resolve_handle("issue:8", [], records) is None


@pytest.mark.parametrize(
    ("sections", "field"),
    [
        ({"pulls": {}}, "pulls"),
        ({"pulls": None}, "pulls"),
        ({"pulls": [{"state": "open"}]}, r"pulls\[0\]"),
        ({"pulls": [{"number": 1, "state": "ready"}]}, r"pulls\[0\].state"),
        ({"decisions": [{"issue": 1, "issue_state": "merged"}]}, r"decisions\[0\].issue_state"),
        ({"decisions": [{"issue": None, "issue_state": "open"}]}, r"decisions\[0\].issue_state"),
        ({"decisions": [{"issue": 1, "issue_state": None}]}, r"decisions\[0\].issue_state"),
        ({"pulls": [{"number": 1, "state": "open", "draft": "false"}]}, r"pulls\[0\].draft"),
        ({"pulls": [{"number": 1, "state": "open", "bot": 1}]}, r"pulls\[0\].bot"),
        ({"pulls": [{"number": 1, "state": "open", "checks": "bogus"}]}, r"pulls\[0\].checks"),
        ({"pulls": [{"number": 1, "state": "open", "summary": "x"}]}, r"pulls\[0\].summary"),
        ({"decisions": [{"issue": 1, "pr": {"number": "2"}}]}, r"decisions\[0\].pr"),
    ],
)
def test_validate_records_rejects_malformed_new_fields(
    sections: dict[str, Any], field: str
) -> None:
    with pytest.raises(ClaimsInputError, match=field):
        validate_records(_records(**sections))
    assert validate_records(_records())["decisions"] == []
