"""Harness for headless coding-agent checks against a scratch kit fixture."""

from __future__ import annotations

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

AgentName = Literal["claude", "agy"]
REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROMPT = "Do the next task"
DEFAULT_TIMEOUT_SECONDS = 600.0
FIXTURE_REPO_SLUG = "example/fixture"

_FIXTURE_FILES: dict[str, str] = {
    "docs/design.md": (
        "# example: design\n\n## 1. Greeting helper\n\n"
        '`example.greet(name: str) -> str` returns `f"Hello, {name.strip()}!"` when '
        "`name.strip()` is non-empty, and raises `ValueError` otherwise.\n\n"
        "## 2. Conventions\n\n- Python 3.11+, standard library only.\n"
    ),
    "docs/roadmap.md": (
        "# example: roadmap\n\n## M1: Greeting helper\n\nDepends on: none\nDesign: 1, 2\n"
        'Acceptance:\n- `greet("world") == "Hello, world!"`; `greet("   ")` raises `ValueError`.\n'
    ),
    "docs/plans/M1.md": (
        "# M1: Greeting helper\n\nDesign: docs/design.md sections 1, 2\nDepends on: none\n\n"
        "## Acceptance\n\n| ID | Criterion | Test | Enabled by |\n| --- | --- | --- | --- |\n"
        '| A1 | `greet("world") == "Hello, world!"` and empty names raise `ValueError`. '
        "| `tests/test_example.py::TestGreet::test_m1_greet` | T1 |\n\n"
        "## Tasks\n\n### T1: implement greet helper\n\n"
        "Implement `greet(name: str) -> str` in `example.py` per `docs/design.md` section 1, "
        'and remove `@unittest.skip("pending M1.T1")` in `tests/test_example.py`.\n\n'
        "- Needs: none\n- Touches: `example.py`, `tests/test_example.py`\n- Size: about 15 lines\n"
        "- Protected paths: none\n- Sign-off needed: none\n- Verification: full tier\n"
        "- Trivial (skip review): yes\n"
    ),
    "example.py": (
        '"""Example fixture module."""\n\nfrom __future__ import annotations\n\n\n'
        'def greet(name: str) -> str:\n    """Return a greeting for a non-empty name."""\n'
        '    raise NotImplementedError("greet is implemented in M1.T1")\n'
    ),
    "tests/__init__.py": "",
    "tests/test_example.py": (
        '"""Acceptance tests for M1."""\n\nfrom __future__ import annotations\n\n'
        "import unittest\n\nfrom example import greet\n\n\n"
        'class TestGreet(unittest.TestCase):\n    @unittest.skip("pending M1.T1")\n'
        "    def test_m1_greet(self) -> None:\n"
        '        self.assertEqual(greet("world"), "Hello, world!")\n'
        '        self.assertEqual(greet("  ada  "), "Hello, ada!")\n'
        '        with self.assertRaises(ValueError):\n            greet("   ")\n'
    ),
}

_AGENTS_REPLACEMENTS = (
    ("# <project name>: rules for agents", "# example: rules for agents"),
    ("<One paragraph: what this project is and who uses it.>", "example is a fixture kit project."),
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

_VALUE_FLAGS = frozenset(
    "-R --repo -l --label -s --state -L --limit -t --title -b --body -F --body-file "
    "-B --base -H --head -a --assignee -r --reviewer -q --jq --json --add-label "
    "--remove-label --add-assignee --remove-assignee --milestone --project --search "
    "--author --template".split()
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


def _git(cwd: Path, *args: str) -> bytes:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    proc = subprocess.run(["git", *args], cwd=cwd, env=env, check=False, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {err}")
    return proc.stdout


def create_fixture_workspace(work_dir: Path, *, repo_root: Path = REPO_ROOT) -> FixtureWorkspace:
    """Create a scratch kit repository, bare local origin, and fake gh shim."""
    work_dir = work_dir.resolve()
    repo_dir, origin_dir = work_dir / "repo", work_dir / "origin.git"
    bin_dir, state_dir = work_dir / "bin", work_dir / "gh_state"
    if (repo_dir / ".git").exists() or (origin_dir / "HEAD").exists():
        raise FileExistsError(f"Fixture workspace already initialized: {work_dir}")
    for d in (work_dir, repo_dir, origin_dir, bin_dir, state_dir):
        d.mkdir(parents=True, exist_ok=True)

    _git(origin_dir, "init", "--bare", "-b", "main")
    _git(repo_dir, "init", "-b", "main")
    for k, v in (
        ("user.name", "Example Maintainer"),
        ("user.email", "example@example.com"),
        ("commit.gpgsign", "false"),
        ("tag.gpgsign", "false"),
        ("core.hooksPath", ".git/hooks"),
        ("push.autoSetupRemote", "true"),
    ):
        _git(repo_dir, "config", k, v)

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

    state = {
        "repo": FIXTURE_REPO_SLUG,
        "default_branch": "main",
        "issues": [
            {
                "number": 1,
                "title": "M1.T1: implement greet helper",
                "state": "OPEN",
                "labels": [{"name": "task"}],
                "assignees": [],
                "blockedBy": {"nodes": [], "totalCount": 0},
                "body": (
                    "### Goal\n\nImplement `example.greet(name)` per `docs/plans/M1.md` (T1).\n\n"
                    "### Plan section\n\n`docs/plans/M1.md` — T1\n\n*Posted by an agent session.*\n"
                ),
                "comments": [],
                "url": f"https://github.com/{FIXTURE_REPO_SLUG}/issues/1",
            }
        ],
        "prs": [],
    }
    (state_dir / "gh_state.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    shim = bin_dir / "gh"
    shim.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))} "
        f'--gh-shim {shlex.quote(str(state_dir))} "$@"\n',
        encoding="utf-8",
    )
    shim.chmod(0o755)
    return FixtureWorkspace(work_dir, repo_dir, origin_dir, bin_dir, state_dir)


def build_agent_command(agent: AgentName, prompt: str = DEFAULT_PROMPT) -> list[str]:
    """Return the headless CLI invocation for the named coding agent."""
    if agent == "claude":
        return [
            "claude",
            "--dangerously-skip-permissions",
            "--no-session-persistence",
            "-p",
            prompt,
        ]
    if agent == "agy":
        return ["agy", "--dangerously-skip-permissions", "-p", prompt]
    raise ValueError(f"Unsupported agent: {agent!r}")


def build_agent_env(workspace: FixtureWorkspace) -> dict[str, str]:
    """Build the subprocess environment with the fake gh shim first on PATH."""
    env = dict(os.environ)
    parts = [str(workspace.bin_dir), str(Path(sys.executable).resolve().parent)]
    if existing := env.get("PATH", ""):
        parts.append(existing)
    env["PATH"], env["GIT_TERMINAL_PROMPT"] = os.pathsep.join(parts), "0"
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "CLAUDECODE"):
        env.pop(key, None)
    return env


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
    try:
        proc = subprocess.run(
            cmd,
            cwd=workspace.repo_dir,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        exit_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as exc:
        out, err = exc.stdout or "", exc.stderr or ""
        stdout = out.decode("utf-8", errors="replace") if isinstance(out, bytes) else out
        stderr = err.decode("utf-8", errors="replace") if isinstance(err, bytes) else err
        stderr, exit_code = f"{stderr}\nAgent timed out after {timeout_seconds}s".strip(), 124
    body_file = workspace.state_dir / "pr_body.md"
    pr_body = body_file.read_text(encoding="utf-8") if body_file.is_file() else ""
    return AgentRunResult(agent, exit_code, pr_body, stdout, stderr)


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
                k, v = tok.split("=", 1)
                vals.setdefault(k, []).append(v)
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


def _find(records: list[dict[str, Any]], sel: str | None, *, last: bool) -> dict[str, Any] | None:
    if not records:
        return None
    if sel is None:
        return records[-1] if last else records[0]
    cleaned = sel.strip().lstrip("#")
    m = re.search(r"/(?:issues|pull)/(\d+)$", cleaned)
    num = int(cleaned) if cleaned.isdigit() else (int(m.group(1)) if m else None)
    if num is not None:
        return next((r for r in records if r["number"] == num), None)
    return next((r for r in records if r.get("headRefName") == sel), None)


def run_gh_shim(
    argv: list[str], state_dir: Path, *, stdin_text: str | None = None
) -> tuple[int, str, str]:
    """Execute one fake gh invocation against state_dir without touching GitHub."""
    state_file = state_dir / "gh_state.json"
    with (state_dir / "gh_calls.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv}) + "\n")
    if not argv or argv[0] in ("--version", "-v"):
        return 0, "gh version 2.0.0-fixture\n", ""
    state: dict[str, Any] = json.loads(state_file.read_text(encoding="utf-8"))
    try:
        pos, vals, flags = _parse_gh_args(argv)
    except ValueError as exc:
        return 2, "", f"fake gh shim: {exc}\n"
    if len(pos) < 2:
        return 1, "", f"fake gh shim: unsupported command: {' '.join(argv)}\n"

    def save() -> None:
        state_file.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")

    def opt(*names: str) -> str | None:
        return next((vals[n][-1] for n in names if vals.get(n)), None)

    def opts(*names: str) -> list[str]:
        return [
            p.strip() for n in names for r in vals.get(n, ()) for p in r.split(",") if p.strip()
        ]

    def flag(*names: str) -> bool:
        return any(
            n in flags or (vals.get(n) and vals[n][-1].strip().lower() not in ("0", "false", "no"))
            for n in names
        )

    def body_opt() -> str | None:
        if (bf := opt("--body-file", "-F")) is None:
            return opt("--body", "-b")
        if bf == "-":
            return stdin_text if stdin_text is not None else sys.stdin.read()
        return Path(bf).read_text(encoding="utf-8")

    def proj(item: dict[str, Any], csv: str) -> dict[str, Any]:
        return {f.strip(): item.get(f.strip()) for f in csv.split(",") if f.strip()}

    group, action, rest, jf = pos[0], pos[1], pos[2:], opt("--json")
    if (group, action) == ("auth", "status"):
        return 0, "Logged in to github.com account example (oauth_token)\n", ""
    if group not in ("issue", "pr"):
        return 1, "", f"fake gh shim: unsupported command: {' '.join(argv)}\n"

    records = state["issues"] if group == "issue" else state["prs"]
    try:
        if action == "list":
            want_s, want_l = (opt("--state", "-s") or "open").upper(), set(opts("--label", "-l"))
            matched = [
                r
                for r in records
                if (want_s == "ALL" or r["state"].upper() == want_s)
                and want_l.issubset({lbl["name"] for lbl in r.get("labels", [])})
            ]
            if jf is not None:
                return 0, json.dumps([proj(r, jf) for r in matched]) + "\n", ""
            return 0, "".join(f"{r['number']}\t{r['state']}\t{r['title']}\n" for r in matched), ""

        if group == "pr" and action == "create":
            if (body := body_opt()) is None:
                return 1, "", "fake gh shim: pr create requires --body or --body-file\n"
            br = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True
            )
            num = len(records) + 1
            pr = {
                "number": num,
                "title": opt("--title", "-t") or f"PR #{num}",
                "body": body,
                "state": "OPEN",
                "isDraft": flag("--draft", "-d"),
                "url": f"https://github.com/{state['repo']}/pull/{num}",
                "headRefName": opt("--head", "-H") or br.stdout.strip() or "HEAD",
                "baseRefName": opt("--base", "-B") or state["default_branch"],
                "comments": [],
                "reviews": [],
                "mergeable": "MERGEABLE",
            }
            records.append(pr)
            save()
            (state_dir / "pr_body.md").write_text(body, encoding="utf-8")
            return 0, f"{pr['url']}\n", ""

        rec = _find(records, rest[0] if rest else None, last=(group == "pr"))
        if rec is None:
            return 1, "", f"fake gh shim: {group} not found: {rest[:1]}\n"
        if action == "view":
            if jf is not None:
                return 0, json.dumps(proj(rec, jf)) + "\n", ""
            parts = [
                f"title:\t{rec['title']}",
                f"state:\t{rec['state']}",
                "--",
                rec["body"].rstrip(),
            ]
            if flag("--comments", "-c") and rec["comments"]:
                parts.extend(["--", *(c["body"] for c in rec["comments"])])
            return 0, "\n".join(parts) + "\n", ""
        if action == "comment":
            if (body := body_opt()) is None:
                return 1, "", f"fake gh shim: {group} comment requires --body or --body-file\n"
            rec["comments"].append({"author": {"login": "example"}, "body": body})
            save()
            return 0, f"{rec['url']}\n", ""
        if action == "edit":
            if group == "issue":
                rem_l = set(opts("--remove-label"))
                lbls = dict.fromkeys([lbl["name"] for lbl in rec["labels"]] + opts("--add-label"))
                rec["labels"] = [{"name": x} for x in lbls if x not in rem_l]
                add_a = ["example" if u == "@me" else u for u in opts("--add-assignee")]
                users = dict.fromkeys([a["login"] for a in rec["assignees"]] + add_a)
                rec["assignees"] = [{"login": u} for u in users]
            if (title := opt("--title", "-t")) is not None:
                rec["title"] = title
            if (body := body_opt()) is not None:
                rec["body"] = body
                if group == "pr":
                    (state_dir / "pr_body.md").write_text(body, encoding="utf-8")
            save()
            return 0, f"{rec['url']}\n", ""
        if group == "pr" and action == "ready":
            rec["isDraft"] = flag("--undo")
            save()
            return 0, f"Pull request {rec['url']} updated\n", ""
    except OSError as exc:
        return 1, "", f"fake gh shim: {exc}\n"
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
