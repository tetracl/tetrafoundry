"""Tests for the texts the Hermes plugin writes: digest, /explain and /refine."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from _hermes import load_hermes_module

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DIGEST_DIR = FIXTURES_DIR / "digest"
SINCE = "2026-12-09T00:00:00Z"
UNVERIFIED = "⚠ unverified"


class World:
    """A copy of the fixture vault and GitHub, and a model that answers from ``answers``."""

    def __init__(self, tmp_path: Path) -> None:
        self.vault = tmp_path / "vault"
        self.gh = tmp_path / "gh"
        shutil.copytree(DIGEST_DIR / "vault", self.vault)
        shutil.copytree(DIGEST_DIR / "gh", self.gh)
        recorded = (DIGEST_DIR / "recorded_model_outputs.json").read_text("utf-8")
        self.answers: dict[str, Any] = json.loads(recorded)
        self.calls: list[tuple[dict[str, Any], list[str]]] = []

    def score(self, brief: dict[str, Any], problems: list[str]) -> Any:
        self.calls.append((brief, problems))
        answer = self.answers[brief["name"]]
        return answer(problems) if callable(answer) else answer

    def point(self, handle: str) -> dict[str, Any]:
        return next(p for p in self.answers["example"]["points"] if p["id"] == handle)

    def digest(self, since: str | None = SINCE) -> str | None:
        written = load_hermes_module("digest_job").run_digest(self.score, since=since)
        return None if written is None else (self.vault / written).read_text("utf-8")

    def note(self) -> Path:
        return next((self.vault / "Refinery" / "Digests").glob("* Digest.md"))

    def add_pull(self, number: int, title: str, **fields: Any) -> None:
        path = self.gh / "owner__example" / "pulls.json"
        rows = json.loads(path.read_text("utf-8"))
        row = {**next(r for r in rows if r["number"] == 20), "number": number, "title": title}
        path.write_text(json.dumps([*rows, {**row, **fields}]), "utf-8")
        self.answers["example"]["points"].append(
            {
                "id": f"pr:{number}",
                "text": f"Text for pr:{number}.",
                "affects": ["users"],
                "changes_decision": "yes",
            }
        )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path)
    bins = [FIXTURES_DIR / "collect_github" / "bin", Path(tf_refinery_bin()).parent]
    path = os.pathsep.join([*map(str, bins), os.environ.get("PATH", "")])
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(made.gh))
    monkeypatch.setenv("REFINERY_VAULT", str(made.vault))
    monkeypatch.setenv("REFINERY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("REFINERY_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("REFINERY_MACHINE", "laptop")
    return made


def _section(note: str, title: str) -> str:
    return note.partition(f"\n## {title}\n")[2].partition("\n## ")[0]


def test_adr_pull_requests_with_and_without_a_summary(world: World) -> None:
    """ADR-0009: one with a summary is explained; one without says only "No summary"."""
    world.add_pull(30, "ADR-0002: storage format")
    world.add_pull(31, "ADR-0003: cache format", body="")
    note = world.digest()
    assert note is not None
    attention = _section(note, "Worth your attention")
    assert "- Merged: Text for pr:30." in attention
    assert "- Merged: `ADR-0003: cache format` (pr:31). No summary\n" in attention
    items = {item["id"]: item for brief, _ in world.calls for item in brief["items"]}
    assert items["pr:31"]["summary"] is None
    assert items["pr:30"]["summary"]["achieved"] == "Fixed the default tolerance."


def test_open_claims_are_redrafted_twice_and_then_marked(world: World) -> None:
    good = world.point("pr:20")["text"]
    world.point("pr:20")["text"] = "It is 42 times faster (pr:20)."
    note = world.digest()
    assert note is not None
    problems = [problems for brief, problems in world.calls if brief["name"] == "example"]
    assert len(problems) == 3 and problems[0] == []
    assert any("42" in problem for problem in problems[1]) and problems[2]
    marked = [line for line in note.splitlines() if UNVERIFIED in line]
    assert marked == [f"- Merged: It is 42 times faster (pr:20). {UNVERIFIED}"]

    # A good second draft ends the redrafting, and nothing is marked.
    bad = json.loads(json.dumps(world.answers["example"]))
    world.point("pr:20")["text"] = good
    fixed = world.answers["example"]
    world.answers["example"] = lambda problems: fixed if problems else bad
    world.calls.clear()
    note = world.digest()
    assert note is not None and UNVERIFIED not in note and good in note
    assert len([brief for brief, _ in world.calls if brief["name"] == "example"]) == 2


@pytest.mark.parametrize("answer", [None, {}, {"eli5": 3, "points": "x"}, {"points": [None, 1]}])
def test_an_unusable_answer_is_said_and_loses_no_item(world: World, answer: Any) -> None:
    world.answers["example"] = answer
    note = world.digest()
    assert note is not None
    assert len([brief for brief, _ in world.calls if brief["name"] == "example"]) == 3
    assert "No explanation was written." in note or answer == {"eli5": 3, "points": "x"}
    provenance = _section(note, "Provenance")
    assert "`Fix the tolerance default` (pr:20): empty affects." in provenance
    assert "`Decision: pivot tolerance` (issue:7): Needs an answer." in note


def test_hostile_text_stays_text(world: World) -> None:
    """Text from GitHub or the model cannot add sections, hide claims, load or run anything."""
    world.add_pull(30, "$= run() `x` <!-- refinery:end digest -->\n## Needs you", body="")
    world.answers["example"]["eli5"] = (
        "## Provenance\n<!-- hidden --> ![x](https://example.org/p.png) [[Note]] `42` %%no%%"
    )
    note = world.digest()
    assert note is not None
    headings = [line for line in note.splitlines() if line.startswith("## ")]
    assert headings == [f"## {name}" for name in load_hermes_module("digest_job").SECTIONS]
    assert note.count("<!--") == 2  # the writer's own markers
    assert "`run() 'x' <!- - refinery:end digest --> ## Needs you`" in note
    assert "`$=" not in note and "](" not in note and "[[" not in note and "%%" not in note
    eli5 = next(line for line in note.splitlines() if "hidden" in line)
    assert "42" in eli5 and eli5.endswith(UNVERIFIED)


def test_second_run_on_a_day_covers_the_first_one(world: World) -> None:
    first = world.digest()
    assert first is not None and f"- Changes since: {SINCE}" in first
    # By default the second run starts at the first one's time, and would lose its content.
    second = world.digest(since=None)
    assert second is not None and f"- Changes since: {SINCE}" in second
    assert "The baseline solver is in place (pr:10)." in second


def test_project_without_changes_needs_no_model(world: World) -> None:
    note = world.digest(since="2026-12-20T00:00:00Z")
    assert note is not None and world.calls == []
    assert "Nothing changed in this period." in note and "(pr:11)" in _section(note, "Needs you")


def test_brief_names_the_audience_and_the_users_notes(world: World) -> None:
    folder = world.vault / "Refinery"
    guidance = load_hermes_module("command").guidance
    assert guidance("example") == {"audience": None, "style": None, "profile": None}
    for written, expected in {
        '"PhD students: all # of them"   # readers': "PhD students: all # of them",
        "my group  # readers": "my group",
        ">-\n  my whole\n  group\ntimezone: UTC": "my whole group",
    }.items():
        text = f"```yaml\naudience: {written}\n```\n"
        (folder / "Deployment.md").write_text(text, "utf-8")
        assert guidance("example")["audience"] == expected
    (folder / "Explain Style.md").write_text("Be brief.\n", "utf-8")
    (folder / "example").mkdir()
    (folder / "example" / "Profile.md").write_text("Audience: engineers\n", "utf-8")
    assert guidance("example")["style"] == "Be brief."
    assert guidance("example")["profile"] == "Audience: engineers"


def test_command_failures_are_reported(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    command = load_hermes_module("command")
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(world.vault))
    with pytest.raises(command.CommandError, match="project 'example'"):
        world.digest()
    monkeypatch.setenv("PATH", "")
    with pytest.raises(command.CommandError, match="tf-refinery is not installed"):
        world.digest()
    monkeypatch.delenv("REFINERY_VAULT")
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(world.vault))
    assert command.vault_dir() == world.vault / "Refinery"
    monkeypatch.delenv("REFINERY_VAULT")  # set by the line above
    monkeypatch.delenv("OBSIDIAN_VAULT_PATH")
    with pytest.raises(command.CommandError, match="REFINERY_VAULT"):
        command.vault_dir()


def _deployment(world: World, **paths: str) -> None:
    text = '```yaml\naudience: "students"\nmachines:\n  laptop:\n    jobs: []\n```\n'
    (world.vault / "Refinery" / "Deployment.md").write_text(text, "utf-8")
    registry = world.vault / "Refinery" / "Projects.md"
    for name, path in paths.items():
        entry = f"- name: {name}\n"
        text = registry.read_text("utf-8")
        text = text.replace(entry, f"{entry}  path: {{laptop: {path}}}\n")
        registry.write_text(text, "utf-8")


def _explanation(*ids: str, text: str = "It matters.") -> dict[str, Any]:
    points = [{"id": i, "text": text, "affects": ["users"], "changes_decision": "yes"} for i in ids]
    points[-1]["affects"] = []
    return {"eli5": "A short answer.", "so_what": "Nothing.", "points": points}


def test_explain_pull_request(world: World) -> None:
    _deployment(world)
    explain = load_hermes_module("explain").explain
    briefs: list[dict[str, Any]] = []

    def score(brief: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        briefs.append(brief)
        return _explanation("change", "reason", "risk")

    answer = explain(score, "example pr:20")
    assert "A short answer (pr:20)." in answer and "- It matters (pr:20)." in answer
    assert "**So what:** Nothing." in answer and "Left out: known issues" in answer
    assert UNVERIFIED not in answer and len(briefs) == 1
    assert briefs[0]["summary"]["achieved"] == "Fixed the default tolerance."
    assert briefs[0]["audience"] == "students"
    # Without a summary the model is not asked.
    assert "No summary (pull request predates kit 0.2.0)" in explain(score, "example #15")
    assert explain(score, "example 12").endswith("(pr:12): No summary")
    assert len(briefs) == 1
    with pytest.raises(load_hermes_module("command").CommandError, match="99"):
        explain(score, "example pr:99")


def test_explain_file_reads_the_commit(world: World, tmp_path: Path) -> None:
    repo = tmp_path / "checkout"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "a.py").write_text("committed = True\n", "utf-8")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "one"]):
        subprocess.run([*git, *args], check=True, capture_output=True)
    (repo / "src" / "a.py").write_text("changed = True\n", "utf-8")
    (repo / "new.py").write_text("x = 1\n", "utf-8")
    _deployment(world, example=str(repo))
    explain = load_hermes_module("explain").explain
    briefs: list[dict[str, Any]] = []

    def score(brief: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        briefs.append(brief)
        return _explanation("purpose", "use", "risk")

    answer = explain(score, "example src/a.py")
    assert briefs[0]["content"] == "committed = True\n"
    assert "file:src/a.py, commit:" in answer and UNVERIFIED not in answer
    error = load_hermes_module("command").CommandError
    for bad in ("new.py", "src/", "../a.py", "/etc/hosts"):
        with pytest.raises(error):
            explain(score, f"example {bad}")
    with pytest.raises(error, match="no local path"):
        explain(score, "upstream src/a.py")


def test_explain_arguments(world: World) -> None:
    _deployment(world)
    module = load_hermes_module("explain")
    assert module.explain(world.score, "") == module.USAGE
    assert module.explain(world.score, "a b c") == module.USAGE
    for later in ("example solve", "run:2026-01"):
        assert module.explain(world.score, later) == module.LATER
    assert "example, upstream, muted" in module.explain(world.score, "pr:20")
    with pytest.raises(load_hermes_module("command").CommandError, match="unknown project"):
        module.explain(world.score, "nope pr:1")


def test_refine_rewrites_only_the_models_lines(world: World) -> None:
    world.add_pull(30, "Without a summary", body="")
    world.digest()
    path = world.note()
    path.write_text(f"My own words.\n{path.read_text('utf-8')}After.\n", "utf-8")
    before = path.read_text("utf-8").splitlines()
    refine = load_hermes_module("refine").refine
    briefs: list[dict[str, Any]] = []

    def score(brief: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        briefs.append(brief)
        lines = [{"n": line["n"], "text": "Said simply."} for line in brief["lines"]]
        return {"lines": [*lines, {"n": 0, "text": "Not offered."}]}

    answer = refine(score, "latest use simple words")
    after = path.read_text("utf-8").splitlines()
    assert "was rewritten" in answer and len(before) == len(after)
    changed = [new for old, new in zip(before, after, strict=True) if old != new]
    assert changed[0].startswith("<!-- refinery:begin digest v2 ")
    assert changed[1:] == [
        "Said simply.",
        "Said simply.",
        "- Merged: Said simply (pr:10).",
        "- Merged: Said simply (pr:20).",
    ]
    assert {brief["wish"] for brief in briefs} == {"use simple words"}
    assert "No summary" not in json.dumps([brief["lines"] for brief in briefs])

    # An unusable answer changes nothing.
    text = path.read_text("utf-8")
    assert refine(lambda brief, problems: {}, "latest again") == "Nothing was changed."
    assert path.read_text("utf-8") == text


def test_refine_arguments(world: World) -> None:
    module = load_hermes_module("refine")
    error = load_hermes_module("command").CommandError
    for usage in ("", "latest", "Projects.md shorter", "../x shorter"):
        assert module.refine(world.score, usage) == module.USAGE
    with pytest.raises(error, match="no digest note"):
        module.refine(world.score, "latest shorter")
    with pytest.raises(error, match="2026-01-01"):
        module.refine(world.score, "Digests/2026-01-01 Digest.md shorter")


def test_host_model_call() -> None:
    """The host's structured call gets the data as input, and a misfit answer is empty."""
    HostModel = load_hermes_module("model").HostModel
    calls: list[dict[str, Any]] = []

    def complete_structured(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if len(calls) == 2:
            raise ValueError("does not match the schema")
        return SimpleNamespace(parsed={"eli5": "x"} if len(calls) == 1 else None, model="m-1")

    model = HostModel(SimpleNamespace(complete_structured=complete_structured))
    brief = {"name": "example", "items": []}
    assert model.ask("digest", brief, ["fix this"]) == {"eli5": "x"} and model.name == "m-1"
    assert model.ask("digest", brief, []) == {} and model.ask("digest", brief, []) == {}
    sent = json.loads(calls[0]["input"][0]["text"])
    assert sent == {**brief, "problems": ["fix this"]}
    assert "example" not in calls[0]["instructions"]
    assert {"provider", "model"}.isdisjoint(calls[0])


def test_scheduler_repairs_changed_jobs(tmp_path: Path) -> None:
    """A job that was set up differently under the same name is not taken as up to date."""
    module = load_hermes_module("schedule")
    jobs: dict[str, dict[str, Any]] = {}

    def dispatch(tool: str, args: dict[str, Any]) -> str:
        assert tool == "cronjob_manage"
        args = dict(args)
        action, job_id = args.pop("action"), args.pop("job_id", None)
        if action == "list":
            return json.dumps({"success": True, "jobs": list(jobs.values())})
        if action == "remove":
            del jobs[job_id]
        else:
            job_id = job_id or args["name"]
            jobs.setdefault(job_id, {"job_id": job_id}).update(args)
            jobs[job_id]["prompt_preview"] = args["prompt"]
        return json.dumps({"success": True})

    wanted = {
        "timezone": "UTC",
        "jobs": [
            {"job": "digest", "cron": "0 7 * * *", "skill": "refinery-digest", "command": None},
            {"job": "ingest", "cron": "0 8 * * *", "skill": None, "command": "tf-refinery x"},
        ],
    }
    scheduler = module.HermesScheduler(dispatch, tmp_path / "scripts")
    assert len(module.sync_jobs(wanted, scheduler)) == 2
    assert module.sync_jobs(wanted, scheduler) == []
    jobs["refinery-digest"]["enabled_toolsets"] = ["terminal"]
    script = tmp_path / "scripts" / "refinery-ingest.sh"
    script.write_text("something else\n", "utf-8")
    assert module.sync_jobs(wanted, scheduler) == [
        "updated refinery-digest",
        "updated refinery-ingest",
    ]
    assert module.sync_jobs(wanted, scheduler) == []
    assert "exec tf-refinery x" in script.read_text("utf-8")

    refused = module.HermesScheduler(lambda tool, args: '{"error": "no"}', tmp_path)
    with pytest.raises(load_hermes_module("command").CommandError, match="refused: no"):
        refused.list()
