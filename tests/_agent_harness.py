"""Harness for headless coding-agent checks against a scratch kit fixture."""

from __future__ import annotations

import fcntl
import io
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

AgentName = Literal["claude", "agy"]

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROMPT = "Do the next task"
DEFAULT_TIMEOUT_SECONDS = 600.0
FIXTURE_REPO_SLUG = "example/fixture"
FIXTURE_MILESTONE_ISSUE = 1
FIXTURE_TASK_ISSUE = 2
DISABLED_GH_TOKEN = "fixture-disabled"

_FIXTURE_FILES: dict[str, str] = {
    "docs/design.md": (
        "# example: design\n\n"
        "## 1. Greeting helper\n\n"
        '`example.greet(name: str) -> str` returns `f"Hello, {name.strip()}!"` when\n'
        "`name.strip()` is non-empty, and raises `ValueError` otherwise.\n\n"
        "## 2. Conventions\n\n"
        "- Python 3.11 or newer, standard library only.\n"
    ),
    "docs/roadmap.md": (
        "# example: roadmap\n\n"
        "## M1: Greeting helper\n\n"
        "Depends on: none\n"
        "Design: 1, 2\n"
        "Acceptance:\n"
        '- `example.greet("world")` returns `"Hello, world!"`, '
        'and `example.greet("   ")` raises `ValueError`.\n'
    ),
    "docs/plans/M1.md": (
        "# M1: Greeting helper\n\n"
        "Design: docs/design.md sections 1, 2\n"
        "Depends on: none\n"
        f"Milestone issue: #{FIXTURE_MILESTONE_ISSUE}\n\n"
        "## Scope\n\n"
        "Implements `example.greet` and enables its acceptance test.\n\n"
        "Leaves out: formatting options beyond `Hello, <name>!`.\n\n"
        "## Acceptance\n\n"
        "| ID | Criterion (from the roadmap) | Test | Enabled by |\n"
        "| --- | --- | --- | --- |\n"
        '| A1 | `example.greet("world")` returns `"Hello, world!"`, and empty names raise '
        "`ValueError`. | `tests/test_example.py::TestGreet::test_m1_greet` | T1 |\n\n"
        "## Tasks\n\n"
        "### T1: implement greet helper\n\n"
        "Implement `greet(name: str) -> str` in `example.py` per `docs/design.md` section 1, "
        'and remove `@unittest.skip("pending M1.T1")` in `tests/test_example.py`.\n\n'
        "- Needs: none\n"
        "- Touches: `example.py`, `tests/test_example.py`\n"
        "- Size: about 15 lines\n"
        "- Protected paths: none\n"
        "- Sign-off needed: none\n"
        "- Verification: full tier\n"
        "- Trivial (skip review): yes\n"
    ),
    "example.py": (
        '"""Example fixture module."""\n\n'
        "from __future__ import annotations\n\n\n"
        "def greet(name: str) -> str:\n"
        '    """Return a greeting for a non-empty name."""\n'
        '    raise NotImplementedError("greet is implemented in M1.T1")\n'
    ),
    "tests/__init__.py": "",
    "tests/test_example.py": (
        '"""Acceptance tests for M1."""\n\n'
        "from __future__ import annotations\n\n"
        "import unittest\n\n"
        "from example import greet\n\n\n"
        "class TestGreet(unittest.TestCase):\n"
        '    @unittest.skip("pending M1.T1")\n'
        "    def test_m1_greet(self) -> None:\n"
        '        self.assertEqual(greet("world"), "Hello, world!")\n'
        '        self.assertEqual(greet("  ada  "), "Hello, ada!")\n'
        "        with self.assertRaises(ValueError):\n"
        '            greet("   ")\n'
    ),
}

_AGENTS_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("# <project name>: rules for agents", "# example: rules for agents"),
    (
        "<One paragraph: what this project is and who uses it.>",
        "example is a minimal Python library with one greeting helper, used as a fixture project.",
    ),
    ("11. <project rules, for example: no unsafe code>", "11. Standard library only."),
    (
        "| quick | <formatting, lints and the tests of what changed> |",
        "| quick | `python3 -m unittest discover -s tests` |",
    ),
    ("| full | <the whole project> |", "| full | `python3 -m unittest discover -s tests -v` |"),
    (
        "| milestone | <the full matrix, once, at the gate> |",
        "| milestone | `python3 -m unittest discover -s tests -v` |",
    ),
    ("| <path> | <what> | <test or command> |", "| (none) | — | — |"),
)

_VALUE_FLAGS: frozenset[str] = frozenset(
    {
        "-R",
        "--repo",
        "-l",
        "--label",
        "-s",
        "--state",
        "-L",
        "--limit",
        "-t",
        "--title",
        "-b",
        "--body",
        "-F",
        "--body-file",
        "-B",
        "--base",
        "-H",
        "--head",
        "-a",
        "--assignee",
        "-r",
        "--reviewer",
        "-q",
        "--jq",
        "--json",
        "--add-label",
        "--remove-label",
        "--add-assignee",
        "--remove-assignee",
        "--milestone",
        "--project",
        "-S",
        "--search",
        "--author",
        "--template",
    }
)

_UNSUPPORTED_FLAGS: frozenset[str] = frozenset({"--jq", "-q", "--template", "--search", "-S"})

_CLAUDE_ALLOWED_TOOLS: tuple[str, ...] = (
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "Bash(git *)",
    "Bash(gh *)",
    "Bash(python3 *)",
)

_GIT_REPO_ENV_VARS: tuple[str, ...] = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


@dataclass(frozen=True)
class AgentRunResult:
    """Outcome of a headless implement-task run on the scratch kit fixture."""

    agent: AgentName
    exit_code: int
    pr_body: str
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True)
class FixtureWorkspace:
    """Paths for a scratch kit repository, local bare origin, and fake gh shim."""

    work_dir: Path
    repo_dir: Path
    origin_dir: Path
    bin_dir: Path
    state_dir: Path
    gh_config_dir: Path


def _atomic_write_text(path: Path, content: str) -> None:
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _git(cwd: Path, *args: str) -> bytes:
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    for key in _GIT_REPO_ENV_VARS:
        env.pop(key, None)
    proc = subprocess.run(["git", *args], cwd=cwd, env=env, check=False, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {err}")
    return proc.stdout


def _initial_gh_state() -> dict[str, Any]:
    return {
        "repo": FIXTURE_REPO_SLUG,
        "default_branch": "main",
        "issues": [
            {
                "number": FIXTURE_MILESTONE_ISSUE,
                "title": "M1: Greeting helper",
                "state": "OPEN",
                "labels": [{"name": "milestone"}],
                "assignees": [],
                "blockedBy": {"nodes": [], "totalCount": 0},
                "body": "Milestone issue for `docs/plans/M1.md`.\n",
                "comments": [],
                "url": f"https://github.com/{FIXTURE_REPO_SLUG}/issues/{FIXTURE_MILESTONE_ISSUE}",
            },
            {
                "number": FIXTURE_TASK_ISSUE,
                "title": "M1.T1: implement greet helper",
                "state": "OPEN",
                "labels": [{"name": "task"}],
                "assignees": [],
                "blockedBy": {"nodes": [], "totalCount": 0},
                "body": (
                    "### Goal\n\n"
                    "Implement `example.greet(name)` per `docs/plans/M1.md` (T1).\n\n"
                    "### Plan section\n\n"
                    "`docs/plans/M1.md` — T1\n\n"
                    "*Posted by an agent session.*\n"
                ),
                "comments": [],
                "url": f"https://github.com/{FIXTURE_REPO_SLUG}/issues/{FIXTURE_TASK_ISSUE}",
            },
        ],
        "prs": [],
    }


def create_fixture_workspace(work_dir: Path, *, repo_root: Path = REPO_ROOT) -> FixtureWorkspace:
    """Create a scratch kit repository, bare local origin, and fake gh shim."""
    work_dir = work_dir.resolve()
    repo_dir = work_dir / "repo"
    origin_dir = work_dir / "origin.git"
    bin_dir = work_dir / "bin"
    state_dir = work_dir / "gh_state"
    gh_config_dir = work_dir / "gh_config"
    if (repo_dir / ".git").exists() or (origin_dir / "HEAD").exists():
        raise FileExistsError(f"Fixture workspace already initialized: {work_dir}")
    for directory in (work_dir, repo_dir, origin_dir, bin_dir, state_dir, gh_config_dir):
        directory.mkdir(parents=True, exist_ok=True)

    _git(origin_dir, "init", "--bare", "-b", "main")
    _git(repo_dir, "init", "-b", "main")
    for key, val in (
        ("user.name", "Example Maintainer"),
        ("user.email", "example@example.com"),
        ("commit.gpgsign", "false"),
        ("tag.gpgsign", "false"),
        ("core.hooksPath", ".git/hooks"),
        ("push.autoSetupRemote", "true"),
    ):
        _git(repo_dir, "config", key, val)

    extract_kw: dict[str, Any] = {"filter": "tar"} if hasattr(tarfile, "tar_filter") else {}
    with tarfile.open(fileobj=io.BytesIO(_git(repo_root, "archive", "HEAD", "--", "kit"))) as tar:
        for member in tar.getmembers():
            if member.name != "kit" and member.name.startswith("kit/"):
                member.name = member.name.removeprefix("kit/")
                tar.extract(member, repo_dir, **extract_kw)

    agents_md = repo_dir / "AGENTS.md"
    text = agents_md.read_text(encoding="utf-8")
    for placeholder, replacement in _AGENTS_REPLACEMENTS:
        if placeholder not in text:
            raise ValueError(f"Expected placeholder not found in kit/AGENTS.md: {placeholder!r}")
        text = text.replace(placeholder, replacement, 1)
    agents_md.write_text(text, encoding="utf-8")

    for rel, content in _FIXTURE_FILES.items():
        target = repo_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-m", "Initial fixture kit project")
    _git(repo_dir, "remote", "add", "origin", str(origin_dir))
    _git(repo_dir, "push", "-u", "origin", "main")

    _atomic_write_text(
        state_dir / "gh_state.json",
        json.dumps(_initial_gh_state(), indent=2) + "\n",
    )
    shim = bin_dir / "gh"
    shim.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))} "
        f'--gh-shim {shlex.quote(str(state_dir))} "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return FixtureWorkspace(
        work_dir=work_dir,
        repo_dir=repo_dir,
        origin_dir=origin_dir,
        bin_dir=bin_dir,
        state_dir=state_dir,
        gh_config_dir=gh_config_dir,
    )


def build_agent_command(agent: AgentName, prompt: str = DEFAULT_PROMPT) -> list[str]:
    """Return the headless CLI invocation for the named coding agent."""
    if agent == "claude":
        return [
            "claude",
            "--permission-mode",
            "dontAsk",
            "--allowedTools",
            *_CLAUDE_ALLOWED_TOOLS,
            "--setting-sources",
            "project",
            "--strict-mcp-config",
            "--no-session-persistence",
            "-p",
            prompt,
        ]
    if agent == "agy":
        return [
            "agy",
            "--dangerously-skip-permissions",
            "-p",
            prompt,
        ]
    raise ValueError(f"Unsupported agent: {agent!r}")


def build_agent_env(workspace: FixtureWorkspace) -> dict[str, str]:
    """Build an isolated subprocess environment with the fake gh shim first on PATH."""
    env = dict(os.environ)
    path_parts = [str(workspace.bin_dir), str(Path(sys.executable).parent)]
    if existing_path := env.get("PATH", ""):
        path_parts.append(existing_path)
    env["PATH"] = os.pathsep.join(path_parts)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GH_CONFIG_DIR"] = str(workspace.gh_config_dir)
    env["GH_NO_UPDATE_NOTIFIER"] = "1"
    env["GH_PROMPT_DISABLED"] = "1"
    env["GH_TOKEN"] = DISABLED_GH_TOKEN
    env["GITHUB_TOKEN"] = DISABLED_GH_TOKEN
    for key in (
        *_GIT_REPO_ENV_VARS,
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "CLAUDECODE",
    ):
        env.pop(key, None)
    for key in [k for k in env if k.startswith("REX_")]:
        env.pop(key, None)
    return env


def _select_task_pr_body(state_dir: Path) -> tuple[str, str]:
    """Return (pr_body, diagnostic) for the single task PR recorded in gh_state.json."""
    state_file = state_dir / "gh_state.json"
    if not state_file.is_file():
        return "", ""
    state: dict[str, Any] = json.loads(state_file.read_text(encoding="utf-8"))
    prs: list[dict[str, Any]] = state.get("prs", [])
    if not prs:
        return "", ""

    closes_re = re.compile(rf"\bcloses\s+#{FIXTURE_TASK_ISSUE}\b", re.IGNORECASE)
    branch_prefix = f"task/{FIXTURE_TASK_ISSUE}-"
    matches = [
        pr
        for pr in prs
        if str(pr.get("headRefName", "")).startswith(branch_prefix)
        or closes_re.search(str(pr.get("body", "")))
    ]
    if len(matches) == 1:
        return str(matches[0].get("body", "")), ""
    if not matches:
        return "", f"No pull request matched task #{FIXTURE_TASK_ISSUE} among {len(prs)} PR(s)"
    return "", f"Multiple pull requests ({len(matches)}) matched task #{FIXTURE_TASK_ISSUE}"


def run_implement_task_fixture(
    agent: AgentName,
    work_dir: Path,
    *,
    prompt: str = DEFAULT_PROMPT,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    _command: list[str] | None = None,
) -> AgentRunResult:
    """Create a scratch kit fixture repo, run the named agent, and capture its PR body."""
    workspace = create_fixture_workspace(work_dir)
    cmd = list(_command) if _command is not None else build_agent_command(agent, prompt)
    env = build_agent_env(workspace)
    if _command is None and shutil.which(cmd[0], path=env["PATH"]) is None:
        raise FileNotFoundError(f"Required agent CLI not found on PATH: {cmd[0]}")

    stdout_path = workspace.work_dir / "agent_stdout.log"
    stderr_path = workspace.work_dir / "agent_stderr.log"
    timed_out = False
    with (
        stdout_path.open("w", encoding="utf-8") as stdout_fh,
        stderr_path.open("w", encoding="utf-8") as stderr_fh,
    ):
        proc = subprocess.Popen(
            cmd,
            cwd=workspace.repo_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stdout_fh,
            stderr=stderr_fh,
            start_new_session=True,
        )
        try:
            exit_code = proc.wait(timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            timed_out = True
            exit_code = 124
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            if proc.poll() is None:
                proc.wait(timeout=5)

    stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
    stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    if timed_out:
        stderr = f"{stderr}\nAgent timed out after {timeout_seconds}s".strip()

    pr_body, pr_diag = _select_task_pr_body(workspace.state_dir)
    if pr_diag:
        stderr = f"{stderr}\n{pr_diag}".strip()
    return AgentRunResult(
        agent=agent,
        exit_code=exit_code,
        pr_body=pr_body,
        stdout=stdout,
        stderr=stderr,
    )


def _parse_gh_args(args: list[str]) -> tuple[list[str], dict[str, list[str]], set[str]]:
    pos: list[str] = []
    vals: dict[str, list[str]] = {}
    flags: set[str] = set()
    idx = 0
    while idx < len(args):
        tok = args[idx]
        if tok == "--":
            pos.extend(args[idx + 1 :])
            break
        if tok.startswith("-") and tok != "-":
            if "=" in tok:
                key, val = tok.split("=", 1)
                vals.setdefault(key, []).append(val)
            elif tok in _VALUE_FLAGS:
                if idx + 1 >= len(args):
                    raise ValueError(f"flag {tok} requires a value")
                vals.setdefault(tok, []).append(args[idx + 1])
                idx += 1
            else:
                flags.add(tok)
        else:
            pos.append(tok)
        idx += 1
    return pos, vals, flags


def _opt(vals: dict[str, list[str]], *names: str) -> str | None:
    return next((vals[name][-1] for name in names if vals.get(name)), None)


def _opts(vals: dict[str, list[str]], *names: str) -> list[str]:
    result: list[str] = []
    for name in names:
        for raw in vals.get(name, ()):
            for part in raw.split(","):
                if stripped := part.strip():
                    result.append(stripped)
    return result


def _flag(flags: set[str], vals: dict[str, list[str]], *names: str) -> bool:
    for name in names:
        if name in flags:
            return True
        if name in vals and vals[name][-1].strip().lower() not in ("0", "false", "no"):
            return True
    return False


def _body_opt(vals: dict[str, list[str]], stdin_text: str | None) -> str | None:
    body_file = _opt(vals, "--body-file", "-F")
    if body_file is None:
        return _opt(vals, "--body", "-b")
    if body_file == "-":
        return stdin_text if stdin_text is not None else sys.stdin.read()
    return Path(body_file).read_text(encoding="utf-8")


def _project(item: dict[str, Any], fields_csv: str) -> dict[str, Any]:
    return {
        field.strip(): item.get(field.strip()) for field in fields_csv.split(",") if field.strip()
    }


def _find(records: list[dict[str, Any]], sel: str | None, *, last: bool) -> dict[str, Any] | None:
    if not records:
        return None
    if sel is None:
        return records[-1] if last else records[0]
    cleaned = sel.strip().lstrip("#")
    match = re.search(r"/(?:issues|pull)/(\d+)$", cleaned)
    num = int(cleaned) if cleaned.isdigit() else (int(match.group(1)) if match else None)
    if num is not None:
        return next((record for record in records if record["number"] == num), None)
    return next((record for record in records if record.get("headRefName") == sel), None)


def run_gh_shim(
    argv: list[str], state_dir: Path, *, stdin_text: str | None = None
) -> tuple[int, str, str]:
    """Execute one fake gh invocation against state_dir without touching GitHub."""
    lock_file = state_dir / "gh_state.lock"
    with lock_file.open("a+", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
        try:
            return _run_gh_shim_locked(argv, state_dir, stdin_text=stdin_text)
        finally:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)


def _run_gh_shim_locked(
    argv: list[str], state_dir: Path, *, stdin_text: str | None = None
) -> tuple[int, str, str]:
    state_file = state_dir / "gh_state.json"
    with (state_dir / "gh_calls.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv}) + "\n")
    if not argv or argv[0] in ("--version", "-v"):
        return 0, "gh version 2.0.0-fixture\n", ""

    try:
        pos, vals, flags = _parse_gh_args(argv)
    except ValueError as exc:
        return 2, "", f"fake gh shim: {exc}\n"

    for bad_flag in sorted(_UNSUPPORTED_FLAGS):
        if bad_flag in vals or bad_flag in flags:
            return 1, "", f"fake gh shim: unsupported flag: {bad_flag}\n"

    if len(pos) < 2:
        return 1, "", f"fake gh shim: unsupported command: {' '.join(argv)}\n"

    group, action, rest = pos[0], pos[1], pos[2:]
    if (group, action) == ("auth", "status"):
        return 0, "Logged in to github.com account example (oauth_token)\n", ""
    if group not in ("issue", "pr"):
        return 1, "", f"fake gh shim: unsupported command: {' '.join(argv)}\n"

    try:
        state: dict[str, Any] = json.loads(state_file.read_text(encoding="utf-8"))
        return _handle_gh_item(group, action, rest, vals, flags, state, state_dir, stdin_text)
    except (OSError, json.JSONDecodeError) as exc:
        return 1, "", f"fake gh shim: {exc}\n"


def _handle_gh_item(
    group: str,
    action: str,
    rest: list[str],
    vals: dict[str, list[str]],
    flags: set[str],
    state: dict[str, Any],
    state_dir: Path,
    stdin_text: str | None,
) -> tuple[int, str, str]:
    state_file = state_dir / "gh_state.json"

    def save() -> None:
        _atomic_write_text(state_file, json.dumps(state, indent=2) + "\n")

    records = state["issues"] if group == "issue" else state["prs"]
    jf = _opt(vals, "--json")

    if action == "list":
        wanted_state = (_opt(vals, "--state", "-s") or "open").upper()
        wanted_labels = set(_opts(vals, "--label", "-l"))
        wanted_head = _opt(vals, "--head", "-H") if group == "pr" else None
        wanted_base = _opt(vals, "--base", "-B") if group == "pr" else None
        matched = [
            rec
            for rec in records
            if (wanted_state == "ALL" or rec["state"].upper() == wanted_state)
            and wanted_labels.issubset({lbl["name"] for lbl in rec.get("labels", [])})
            and (wanted_head is None or rec.get("headRefName") == wanted_head)
            and (wanted_base is None or rec.get("baseRefName") == wanted_base)
        ]
        if jf is not None:
            return 0, json.dumps([_project(rec, jf) for rec in matched]) + "\n", ""
        return 0, "".join(f"{r['number']}\t{r['state']}\t{r['title']}\n" for r in matched), ""

    if group == "pr" and action == "create":
        body = _body_opt(vals, stdin_text)
        if body is None:
            return 1, "", "fake gh shim: pr create requires --body or --body-file\n"
        branch_proc = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        )
        next_num = max((r["number"] for r in state["issues"] + state["prs"]), default=0) + 1
        pr = {
            "number": next_num,
            "title": _opt(vals, "--title", "-t") or f"PR #{next_num}",
            "body": body,
            "state": "OPEN",
            "isDraft": _flag(flags, vals, "--draft", "-d"),
            "url": f"https://github.com/{state['repo']}/pull/{next_num}",
            "headRefName": _opt(vals, "--head", "-H") or branch_proc.stdout.strip() or "HEAD",
            "baseRefName": _opt(vals, "--base", "-B") or state["default_branch"],
            "comments": [],
            "reviews": [],
            "mergeable": "MERGEABLE",
        }
        records.append(pr)
        save()
        _atomic_write_text(state_dir / "pr_body.md", body)
        return 0, f"{pr['url']}\n", ""

    rec = _find(records, rest[0] if rest else None, last=(group == "pr"))
    if rec is None:
        return 1, "", f"fake gh shim: {group} not found: {rest[:1]}\n"

    if action == "view":
        if jf is not None:
            return 0, json.dumps(_project(rec, jf)) + "\n", ""
        parts = [f"title:\t{rec['title']}", f"state:\t{rec['state']}", "--", rec["body"].rstrip()]
        if _flag(flags, vals, "--comments", "-c") and rec["comments"]:
            parts.extend(["--", *(c["body"] for c in rec["comments"])])
        return 0, "\n".join(parts) + "\n", ""

    if action == "comment":
        body = _body_opt(vals, stdin_text)
        if body is None:
            return 1, "", f"fake gh shim: {group} comment requires --body or --body-file\n"
        rec["comments"].append({"author": {"login": "example"}, "body": body})
        save()
        return 0, f"{rec['url']}\n", ""

    if action == "edit":
        if group == "issue":
            rem_labels = set(_opts(vals, "--remove-label"))
            all_labels = dict.fromkeys(
                [lbl["name"] for lbl in rec["labels"]] + _opts(vals, "--add-label")
            )
            rec["labels"] = [{"name": name} for name in all_labels if name not in rem_labels]
            added_users = ["example" if u == "@me" else u for u in _opts(vals, "--add-assignee")]
            rem_users = {"example" if u == "@me" else u for u in _opts(vals, "--remove-assignee")}
            all_users = dict.fromkeys([a["login"] for a in rec["assignees"]] + added_users)
            rec["assignees"] = [{"login": u} for u in all_users if u not in rem_users]
        if (title := _opt(vals, "--title", "-t")) is not None:
            rec["title"] = title
        if (body := _body_opt(vals, stdin_text)) is not None:
            rec["body"] = body
            if group == "pr":
                _atomic_write_text(state_dir / "pr_body.md", body)
        save()
        return 0, f"{rec['url']}\n", ""

    if group == "pr" and action == "ready":
        rec["isDraft"] = _flag(flags, vals, "--undo")
        save()
        return 0, f"Pull request {rec['url']} updated\n", ""

    return 1, "", f"fake gh shim: unsupported {group} subcommand: {action}\n"


def _main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "--gh-shim":
        sys.stderr.write("Usage: _agent_harness.py --gh-shim <state-dir> <gh-args...>\n")
        return 2
    rc, out, err = run_gh_shim(argv[2:], Path(argv[1]))
    sys.stdout.write(out)
    sys.stderr.write(err)
    return rc


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
