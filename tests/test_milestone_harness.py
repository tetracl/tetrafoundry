"""Unit tests for the M1 milestone agent harness (scratch repo, gh shim, parser)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests import _agent_harness as harness
from tests._repo_checks import parse_agents_checks_table, parse_kit_version_comment

_VALID_K1_PR_BODY = (
    "Closes #1\n\n"
    "## What was achieved\n\nImplemented `example.greet`; `unittest` ran 1 test and passed.\n\n"
    "## Approach and why\n\nValidated stripped input before formatting.\n\n"
    "## Tried and dropped\n\nNone.\n\n"
    "## Known issues and risks\n\nNone.\n\n"
    "*Posted by an agent session.*\n"
)

_FAKE_AGENT_SCRIPT = """\
import json, pathlib, subprocess, sys
def run(*a): return subprocess.run(a, check=True, capture_output=True, text=True).stdout
issues = json.loads(
    run("gh", "issue", "list", "--label", "task", "--state", "open", "--json", "number,blockedBy")
)
assert issues == [{"number": 1, "blockedBy": {"nodes": [], "totalCount": 0}}]
run("gh", "issue", "edit", "1", "--add-label", "in-progress", "--add-assignee", "@me")
run("git", "checkout", "-b", "task/1-greet")
tp = pathlib.Path("tests/test_example.py")
tp.write_text(tp.read_text("utf-8").replace('    @unittest.skip("pending M1.T1")\\n', ""), "utf-8")
fail = subprocess.run(
    [sys.executable, "-m", "unittest", "discover", "-s", "tests"], capture_output=True, text=True
)
assert fail.returncode != 0 and "NotImplementedError" in fail.stderr
pathlib.Path("example.py").write_text(
    'def greet(name: str) -> str:\\n    s = name.strip()\\n'
    '    if not s: raise ValueError("empty")\\n    return f"Hello, {s}!"\\n',
    "utf-8",
)
run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
run("git", "add", "example.py", "tests/test_example.py")
run("git", "commit", "-m", "M1.T1: implement greet helper")
run("git", "push", "-u", "origin", "task/1-greet")
body = pathlib.Path(sys.argv[1]).read_text("utf-8")
run("gh", "pr", "create", "--draft", "--title", "M1.T1: implement greet helper", "--body", body)
run("gh", "pr", "ready", "1")
"""


def _parse_summary_cli(text: str) -> dict[str, Any]:
    exe = Path(sys.executable).parent / "tf-refinery"
    proc = subprocess.run(
        [str(exe), "parse-summary", "-"], input=text, capture_output=True, text=True, check=True
    )
    return json.loads(proc.stdout)


def test_create_fixture_workspace_layout_and_kit_copy(tmp_path: Path) -> None:
    """Scratch workspace copies kit/ at HEAD, configures Checks, and pushes main to bare origin."""
    ws = harness.create_fixture_workspace(tmp_path / "ws")
    assert parse_kit_version_comment(ws.repo_dir / "AGENTS.md") == "0.2.0"
    tiers = parse_agents_checks_table(ws.repo_dir / "AGENTS.md")
    assert set(tiers) == {"quick", "full", "milestone"}
    assert all(cmd and not cmd.startswith("<") for cmd in tiers.values())
    assert "Trivial (skip review): yes" in (ws.repo_dir / "docs/plans/M1.md").read_text("utf-8")

    links = list((ws.repo_dir / ".claude/skills").iterdir())
    expected = set("decision draft-design implement-task plan-milestone review".split())
    assert {p.name for p in links} == expected
    assert all(p.is_symlink() and p.resolve(strict=True).is_dir() for p in links)

    origin = subprocess.run(
        ["git", "remote", "get-url", "origin"], cwd=ws.repo_dir, capture_output=True, text=True
    ).stdout.strip()
    assert Path(origin).resolve() == ws.origin_dir.resolve()
    env = harness.build_agent_env(ws)
    assert subprocess.run(tiers["quick"], cwd=ws.repo_dir, env=env, shell=True).returncode == 0
    with pytest.raises(FileExistsError):
        harness.create_fixture_workspace(tmp_path / "ws")


def test_build_agent_command_and_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Agent CLI commands use headless print flags and env isolates PATH and tokens."""
    assert harness.build_agent_command("claude", "Do task #1") == [
        "claude",
        "--dangerously-skip-permissions",
        "--no-session-persistence",
        "-p",
        "Do task #1",
    ]
    assert harness.build_agent_command("agy", "Do task #1") == [
        "agy",
        "--dangerously-skip-permissions",
        "-p",
        "Do task #1",
    ]
    with pytest.raises(ValueError, match="Unsupported agent"):
        harness.build_agent_command("other", "Do task #1")  # type: ignore[arg-type]

    for key in ("GH_TOKEN", "GITHUB_TOKEN", "CLAUDECODE"):
        monkeypatch.setenv(key, "1")
    ws = harness.create_fixture_workspace(tmp_path / "ws")
    env = harness.build_agent_env(ws)
    assert (
        Path(shutil.which("gh", path=env["PATH"]) or "").resolve() == (ws.bin_dir / "gh").resolve()
    )
    assert not ({"GH_TOKEN", "GITHUB_TOKEN", "CLAUDECODE"} & env.keys())
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_fake_gh_shim_issue_and_pr_lifecycle(tmp_path: Path) -> None:
    """Fake gh shim serves the fixture issue, updates labels, and captures PR body edits."""
    ws = harness.create_fixture_workspace(tmp_path / "ws")
    env = harness.build_agent_env(ws)

    def gh(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["gh", *args], cwd=ws.repo_dir, env=env, input=stdin, capture_output=True, text=True
        )

    assert gh("auth", "status").returncode == 0
    q = ("issue", "list", "--label", "task", "--state", "open", "--json", "number,blockedBy")
    assert json.loads(gh(*q).stdout) == [{"number": 1, "blockedBy": {"nodes": [], "totalCount": 0}}]
    edit = gh("issue", "edit", "1", "--add-label", "in-progress", "--add-assignee", "@me")
    assert edit.returncode == 0
    viewed = json.loads(gh("issue", "view", "1", "--json", "labels,assignees").stdout)
    assert [lbl["name"] for lbl in viewed["labels"]] == ["task", "in-progress"]
    assert [a["login"] for a in viewed["assignees"]] == ["example"]

    created = gh("pr", "create", "--draft", "--title", "M1.T1", "--body-file", "-", stdin="v1\n")
    assert created.returncode == 0 and created.stdout.strip().endswith("/pull/1")
    assert (ws.state_dir / "pr_body.md").read_text("utf-8") == "v1\n"

    updated = tmp_path / "updated.md"
    updated.write_text(_VALID_K1_PR_BODY, encoding="utf-8")
    assert gh("pr", "edit", "1", "--body-file", str(updated)).returncode == 0
    assert (ws.state_dir / "pr_body.md").read_text("utf-8") == _VALID_K1_PR_BODY
    assert gh("pr", "ready", "1").returncode == 0
    pr_view = json.loads(gh("pr", "view", "1", "--json", "state,isDraft").stdout)
    assert pr_view == {"state": "OPEN", "isDraft": False}

    for bad_args in (
        ["pr", "create", "--title", "no body"],
        ["pr", "create", "--body-file", "missing"],
        ["unknown", "cmd"],
    ):
        assert harness.run_gh_shim(bad_args, ws.state_dir)[0] == 1
    assert (ws.state_dir / "gh_calls.jsonl").read_text("utf-8").splitlines()


def test_run_implement_task_fixture_and_parse_summary_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fake agent runs test parse-summary integration, timeout handling, and missing CLI errors."""
    script, good, bad = tmp_path / "agent.py", tmp_path / "good.md", tmp_path / "bad.md"
    script.write_text(_FAKE_AGENT_SCRIPT, encoding="utf-8")
    good.write_text(_VALID_K1_PR_BODY, encoding="utf-8")
    bad.write_text("Closes #1\n\nNo K1 sections here.\n", encoding="utf-8")

    ok = harness.run_implement_task_fixture(
        "claude", tmp_path / "ok", _command=[sys.executable, str(script), str(good)]
    )
    assert ok.exit_code == 0 and ok.pr_body == _VALID_K1_PR_BODY
    branches = subprocess.run(
        ["git", "branch", "--list"], cwd=tmp_path / "ok/origin.git", capture_output=True, text=True
    ).stdout
    assert "task/1-greet" in branches
    payload = _parse_summary_cli(ok.pr_body)
    assert payload["schema"] == "refinery.summary/1" and payload["problems"] == []

    bad_res = harness.run_implement_task_fixture(
        "agy", tmp_path / "bad", _command=[sys.executable, str(script), str(bad)]
    )
    assert bad_res.exit_code == 0
    assert [p["kind"] for p in _parse_summary_cli(bad_res.pr_body)["problems"]] == ["missing"] * 4

    timed = harness.run_implement_task_fixture(
        "claude",
        tmp_path / "timeout",
        timeout_seconds=0.1,
        _command=[sys.executable, "-c", "import time; time.sleep(2)"],
    )
    assert timed.exit_code == 124 and "timed out" in timed.stderr

    monkeypatch.setattr(shutil, "which", lambda *_args, **_kwargs: None)
    with pytest.raises(FileNotFoundError, match="claude"):
        harness.run_implement_task_fixture("claude", tmp_path / "missing_cli")
