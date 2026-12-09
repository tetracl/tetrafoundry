"""Unit tests for the M1 milestone agent harness (scratch repo, gh shim, parser)."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from tests import _agent_harness as harness
from tests._repo_checks import REPO_ROOT, parse_agents_checks_table, parse_kit_version_comment

_VALID_K1_PR_BODY = (
    "Closes #2\n\n"
    "## What was achieved\n\nImplemented `example.greet`; `unittest` ran 1 test and passed.\n\n"
    "## Approach and why\n\nValidated stripped input before formatting.\n\n"
    "## Tried and dropped\n\nNone.\n\n"
    "## Known issues and risks\n\nNone.\n\n"
    "*Posted by an agent session.*\n"
)

_FAKE_AGENT_SCRIPT = """\
import json, pathlib, subprocess, sys

def run(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout

issues = json.loads(
    run("gh", "issue", "list", "--label", "task", "--state", "open", "--json", "number,blockedBy")
)
assert issues == [{"number": 2, "blockedBy": {"nodes": [], "totalCount": 0}}]
run("gh", "issue", "edit", "2", "--add-label", "in-progress", "--add-assignee", "@me")
run("git", "checkout", "-b", "task/2-greet")

test_path = pathlib.Path("tests/test_example.py")
test_path.write_text(
    test_path.read_text("utf-8").replace('    @unittest.skip("pending M1.T1")\\n', ""),
    "utf-8",
)
fail = subprocess.run(
    [sys.executable, "-m", "unittest", "discover", "-s", "tests"],
    capture_output=True,
    text=True,
)
assert fail.returncode != 0 and "NotImplementedError" in fail.stderr

pathlib.Path("example.py").write_text(
    'def greet(name: str) -> str:\\n'
    '    cleaned = name.strip()\\n'
    '    if not cleaned:\\n'
    '        raise ValueError("empty")\\n'
    '    return f"Hello, {cleaned}!"\\n',
    "utf-8",
)
run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
run("git", "add", "example.py", "tests/test_example.py")
run("git", "commit", "-m", "M1.T1: implement greet helper")
run("git", "push", "-u", "origin", "task/2-greet")
body = pathlib.Path(sys.argv[1]).read_text("utf-8")
pr_url = run(
    "gh", "pr", "create", "--draft", "--title", "M1.T1: implement greet helper", "--body", body
).strip()
assert pr_url.endswith("/pull/3"), pr_url
run("gh", "pr", "ready", "3")
"""


def _parse_summary_cli(text: str) -> dict[str, Any]:
    exe = Path(sys.executable).parent / "tf-refinery"
    assert exe.is_file(), f"tf-refinery not installed: {exe}"
    proc = subprocess.run(
        [str(exe), "parse-summary", "-"], input=text, capture_output=True, text=True, check=True
    )
    return json.loads(proc.stdout)


def _git_show_head(rel_path: str) -> str:
    proc = subprocess.run(
        ["git", "show", f"HEAD:{rel_path}"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def test_create_fixture_workspace_layout_and_kit_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Scratch workspace copies kit/ at HEAD, ignores outer GIT_DIR, and pushes to bare origin."""
    with monkeypatch.context() as mp:
        mp.setenv("GIT_DIR", str(tmp_path / "nonexistent.git"))
        mp.setenv("GIT_WORK_TREE", str(tmp_path / "nonexistent"))
        ws = harness.create_fixture_workspace(tmp_path / "ws")

    head_agents = tmp_path / "head_agents.md"
    head_agents.write_text(_git_show_head("kit/AGENTS.md"), encoding="utf-8")
    assert parse_kit_version_comment(ws.repo_dir / "AGENTS.md") == parse_kit_version_comment(
        head_agents
    )
    assert (ws.repo_dir / ".agents/skills/implement-task/SKILL.md").read_text(
        "utf-8"
    ) == _git_show_head("kit/.agents/skills/implement-task/SKILL.md")

    tiers = parse_agents_checks_table(ws.repo_dir / "AGENTS.md")
    assert set(tiers) == {"quick", "full", "milestone"}
    assert all(cmd and not cmd.startswith("<") for cmd in tiers.values())
    plan_text = (ws.repo_dir / "docs/plans/M1.md").read_text("utf-8")
    assert "Milestone issue: #1" in plan_text
    assert "Trivial (skip review): yes" in plan_text

    links = list((ws.repo_dir / ".claude/skills").iterdir())
    expected_skills = {"decision", "draft-design", "implement-task", "plan-milestone", "review"}
    assert {p.name for p in links} == expected_skills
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
    """Agent commands match decided permission/isolation flags and env isolates gh and Rex."""
    assert harness.build_agent_command("claude", "Do task #2") == [
        "claude",
        "--permission-mode",
        "dontAsk",
        "--allowedTools",
        "Read",
        "Edit",
        "Write",
        "Glob",
        "Grep",
        "Bash(git *)",
        "Bash(gh *)",
        "Bash(python3 *)",
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--no-session-persistence",
        "-p",
        "Do task #2",
    ]
    assert harness.build_agent_command("agy", "Do task #2") == [
        "agy",
        "--dangerously-skip-permissions",
        "-p",
        "Do task #2",
    ]
    with pytest.raises(ValueError, match="Unsupported agent"):
        harness.build_agent_command("other", "Do task #2")  # type: ignore[arg-type]

    for key in (
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "CLAUDECODE",
        "REX_BLOCK",
        "REX_SESSION",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
    ):
        monkeypatch.setenv(key, "1")
    ws = harness.create_fixture_workspace(tmp_path / "ws")
    env = harness.build_agent_env(ws)

    resolved_gh = Path(shutil.which("gh", path=env["PATH"]) or "").resolve()
    assert resolved_gh == (ws.bin_dir / "gh").resolve()
    assert Path(env["GH_CONFIG_DIR"]).resolve() == ws.gh_config_dir.resolve()
    assert list(ws.gh_config_dir.iterdir()) == []
    assert env["GH_TOKEN"] == harness.DISABLED_GH_TOKEN
    assert env["GITHUB_TOKEN"] == harness.DISABLED_GH_TOKEN
    assert env["GH_PROMPT_DISABLED"] == "1"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    for stripped in (
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "CLAUDECODE",
        "REX_BLOCK",
        "REX_SESSION",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
    ):
        assert stripped not in env


def test_fake_gh_shim_lifecycle_filtering_and_locking(tmp_path: Path) -> None:
    """Fake gh shim handles issues, shared PR numbering, --head filtering, errors, and locking."""
    ws = harness.create_fixture_workspace(tmp_path / "ws")
    env = harness.build_agent_env(ws)

    def gh(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["gh", *args], cwd=ws.repo_dir, env=env, input=stdin, capture_output=True, text=True
        )

    assert gh("auth", "status").returncode == 0
    listed = json.loads(
        gh(
            "issue", "list", "--label", "task", "--state", "open", "--json", "number,blockedBy"
        ).stdout
    )
    assert listed == [{"number": 2, "blockedBy": {"nodes": [], "totalCount": 0}}]

    edit = gh("issue", "edit", "2", "--add-label", "in-progress", "--add-assignee", "@me")
    assert edit.returncode == 0
    viewed = json.loads(gh("issue", "view", "2", "--json", "labels,assignees").stdout)
    assert [lbl["name"] for lbl in viewed["labels"]] == ["task", "in-progress"]
    assert [a["login"] for a in viewed["assignees"]] == ["example"]

    created = gh(
        "pr",
        "create",
        "--draft",
        "--head",
        "task/2-greet",
        "--title",
        "M1.T1",
        "--body-file",
        "-",
        stdin="v1\n",
    )
    assert created.returncode == 0 and created.stdout.strip().endswith("/pull/3")
    assert (ws.state_dir / "pr_body.md").read_text("utf-8") == "v1\n"

    updated = tmp_path / "updated.md"
    updated.write_text(_VALID_K1_PR_BODY, encoding="utf-8")
    assert gh("pr", "edit", "3", "--body-file", str(updated)).returncode == 0
    assert (ws.state_dir / "pr_body.md").read_text("utf-8") == _VALID_K1_PR_BODY
    assert gh("pr", "ready", "3").returncode == 0
    assert json.loads(gh("pr", "view", "3", "--json", "state,isDraft").stdout) == {
        "state": "OPEN",
        "isDraft": False,
    }
    assert json.loads(gh("pr", "list", "--head", "task/2-greet", "--json", "number").stdout) == [
        {"number": 3}
    ]
    assert json.loads(gh("pr", "list", "--head", "other-branch", "--json", "number").stdout) == []

    for bad_args in (
        ["pr", "create", "--title", "no body"],
        ["pr", "create", "--body-file", str(tmp_path / "missing.md")],
        ["pr", "view", "3", "--json", "body", "--jq", ".body"],
        ["issue", "list", "--template", "{{.}}"],
        ["issue", "list", "--search", "greet"],
        ["unknown", "cmd"],
    ):
        assert harness.run_gh_shim(bad_args, ws.state_dir)[0] == 1

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda idx: gh("issue", "comment", "2", "--body", f"note {idx}"),
                range(8),
            )
        )
    assert all(res.returncode == 0 for res in results)
    comments = json.loads(gh("issue", "view", "2", "--json", "comments").stdout)["comments"]
    assert len(comments) == 8

    with (ws.state_dir / "gh_state.lock").open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        blocked_proc = subprocess.Popen(
            ["gh", "issue", "view", "2", "--json", "number"],
            cwd=ws.repo_dir,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.15)
        assert blocked_proc.poll() is None, "gh shim did not wait on gh_state.lock"
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    out, _err = blocked_proc.communicate(timeout=5)
    assert blocked_proc.returncode == 0 and json.loads(out) == {"number": 2}
    assert (ws.state_dir / "gh_calls.jsonl").read_text("utf-8").splitlines()


def test_run_implement_task_fixture_and_parse_summary_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fake agent runs test parse-summary integration, process-group timeout, and missing CLI."""
    script = tmp_path / "agent.py"
    good = tmp_path / "good.md"
    bad = tmp_path / "bad.md"
    script.write_text(_FAKE_AGENT_SCRIPT, encoding="utf-8")
    good.write_text(_VALID_K1_PR_BODY, encoding="utf-8")
    bad.write_text("Closes #2\n\nNo K1 sections here.\n", encoding="utf-8")

    ok = harness.run_implement_task_fixture(
        "claude", tmp_path / "ok", _command=[sys.executable, str(script), str(good)]
    )
    assert ok.exit_code == 0 and ok.pr_body == _VALID_K1_PR_BODY
    branches = subprocess.run(
        ["git", "branch", "--list"], cwd=tmp_path / "ok/origin.git", capture_output=True, text=True
    ).stdout
    assert "task/2-greet" in branches
    payload = _parse_summary_cli(ok.pr_body)
    assert payload["schema"] == "refinery.summary/1" and payload["problems"] == []

    extra_pr_script = (
        _FAKE_AGENT_SCRIPT
        + 'run("gh", "pr", "create", "--head", "lessons/note", '
        + '"--title", "Lessons update", "--body", "Unrelated PR body")\n'
    )
    multi_script = tmp_path / "agent_multi.py"
    multi_script.write_text(extra_pr_script, encoding="utf-8")
    multi = harness.run_implement_task_fixture(
        "claude", tmp_path / "multi", _command=[sys.executable, str(multi_script), str(good)]
    )
    assert multi.exit_code == 0 and multi.pr_body == _VALID_K1_PR_BODY

    bad_res = harness.run_implement_task_fixture(
        "agy", tmp_path / "bad", _command=[sys.executable, str(script), str(bad)]
    )
    assert bad_res.exit_code == 0
    assert [p["kind"] for p in _parse_summary_cli(bad_res.pr_body)["problems"]] == ["missing"] * 4

    pid_file = tmp_path / "grandchild.pid"
    spawn_script = (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(child.pid), encoding='utf-8')\n"
        "time.sleep(30)\n"
    )
    timed = harness.run_implement_task_fixture(
        "claude",
        tmp_path / "timeout",
        timeout_seconds=0.8,
        _command=[sys.executable, "-c", spawn_script],
    )
    assert timed.exit_code == 124 and "timed out" in timed.stderr
    assert pid_file.is_file(), "spawn script did not record grandchild PID before timeout"
    grandchild_pid = int(pid_file.read_text("utf-8"))
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        try:
            os.kill(grandchild_pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.02)
    else:
        pytest.fail(f"grandchild PID {grandchild_pid} still alive after timeout killpg")

    monkeypatch.setattr(shutil, "which", lambda *_args, **_kwargs: None)
    with pytest.raises(FileNotFoundError, match="claude"):
        harness.run_implement_task_fixture("claude", tmp_path / "missing_cli")
