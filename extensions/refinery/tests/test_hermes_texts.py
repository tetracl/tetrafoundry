"""Tests for the texts the Hermes plugin writes: digest, /explain and /refine-note."""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from _hermes import load_hermes_module

from tests._helpers import run_git, tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DIGEST_DIR = FIXTURES_DIR / "digest"
SINCE = "2026-12-09T00:00:00Z"
UNVERIFIED = "⚠ unverified"
K1_TITLES = (
    "What was achieved",
    "Approach and why",
    "Tried and dropped",
    "Known issues and risks",
)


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

    def set_projects(self, *names: str) -> None:
        """Keep only these projects in the digest."""
        registry = self.vault / "Refinery" / "Projects.md"
        entries = registry.read_text("utf-8").split("- name: ")
        kept = [
            e if e.split("\n")[0] in names else e.replace("digest: true", "digest: false")
            for e in entries
        ]
        registry.write_text("- name: ".join(kept), "utf-8")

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


@pytest.mark.parametrize(
    "answer", [None, {}, {"eli5": 3, "points": "x"}, {"points": [None, {"id": []}]}]
)
def test_an_unusable_answer_is_said_and_loses_no_item(world: World, answer: Any) -> None:
    world.answers["example"] = answer
    note = world.digest()
    assert note is not None
    assert len([brief for brief, _ in world.calls if brief["name"] == "example"]) == 3
    assert "No explanation was written." in _section(note, "ELI5").partition("###")[2]
    provenance = _section(note, "Provenance")
    assert "`Fix the tolerance default` (pr:20): empty affects." in provenance
    assert "`Decision: pivot tolerance` (issue:7): Needs an answer." in note


def test_text_cannot_switch_the_checker_off(world: World) -> None:
    """A fence in one text must not hide a claim in the next one."""
    for fence in ("~~~", "1. ~~~", "```", "- ~~~~ x"):
        world.answers["example"]["eli5"] = f"{fence} All is well."
        world.point("pr:20")["text"] = "It is 42 times faster."
        note = world.digest()
        assert note is not None and "~~" not in note and "```" not in note
        assert f"- Merged: It is 42 times faster (pr:20). {UNVERIFIED}" in note.splitlines()


def test_a_citation_of_another_source_is_marked(world: World) -> None:
    """pr:10 exists, so the checker accepts it, but it is not the source of this point."""
    world.point("pr:20")["text"] = "The tolerance is corrected (pr:10)."
    note = world.digest()
    assert note is not None
    marked = [line for line in note.splitlines() if UNVERIFIED in line]
    assert marked == [f"- Merged: The tolerance is corrected (pr:10) (pr:20). {UNVERIFIED}"]
    problems = [problems for brief, problems in world.calls if brief["name"] == "example"]
    assert len(problems) == 3 and "pr:10 is not a source" in problems[1][0]


def test_limits_count_for_the_whole_note(world: World) -> None:
    for number in range(30, 39):
        world.add_pull(number, f"Change {number}")
    world.answers["upstream"]["points"][0]["changes_decision"] = "yes"
    note = world.digest()
    assert note is not None
    attention, routine = (_section(note, name) for name in ("Worth your attention", "Routine"))
    assert attention.count("Merged: ") + attention.count("Ready: ") == 5
    assert routine.count("Merged: ") + routine.count("Ready: ") == 3
    dropped = [line for line in note.splitlines() if "appendix capacity exceeded" in line]
    assert len(dropped) == 4 and "pr:22" in dropped[-1]  # the last in the order of the IDs


def test_bots_follow_the_routing(world: World) -> None:
    """Routine groups the bots' pull requests that are kept; a dropped one is not shown there."""
    note = world.digest()
    assert note is not None
    assert "pr:15" not in _section(note, "Routine") and "pr:15" in _section(note, "Provenance")
    world.point("pr:15")["affects"] = ["users"]
    note = world.digest()
    assert note is not None
    bots = _section(note, "Routine").partition("Pull requests by bots")[2].partition("[!info]")[0]
    assert "(pr:15). No summary" in bots and "pr:15" not in _section(note, "Provenance")


def test_eli5_names_all_its_sources(world: World) -> None:
    note = world.digest()
    assert note is not None
    sources = [x for x in _section(note, "ELI5").splitlines() if x.startswith("Evidence: ")]
    assert {"pr:10", "pr:20", "issue:7"} <= set(sources[0][10:].split(", "))


@pytest.mark.parametrize("missing", range(4))
def test_an_incomplete_summary_is_no_summary(world: World, missing: int) -> None:
    parts = [f"## {title}\nWord.\n" for title in K1_TITLES]
    complete = "".join(parts)
    del parts[missing]
    body = "".join(parts)
    world.add_pull(30, "ADR-0002: format", body=body)
    world.add_pull(31, "Ordinary change", body=body)
    world.add_pull(32, "Complete", body=complete)
    note = world.digest()
    assert note is not None
    assert "`ADR-0002: format` (pr:30). No summary\n" in note
    assert "`Ordinary change` (pr:31). No summary (pull request predates kit 0.2.0)\n" in note
    assert "Text for pr:32." in note


def test_private_data_stays_out(world: World) -> None:
    secrets = ["/home/someone/private/x", "/Users/someone", "ghp_" + "a1B2" * 9, "sk-" + "x9" * 12]
    host = platform.node()
    world.add_pull(30, f"Use {' and '.join(secrets)} now", body="")
    world.point("pr:20")["text"] = f"It reads {secrets[0]} with token={secrets[2]} (pr:20)."
    note = world.digest()
    assert note is not None and "`Use (removed) and (removed) and (removed) and" in note
    assert not any(secret in note for secret in secrets)
    plain = load_hermes_module("evidence").plain
    for text in ("src/home/a.py and tmp/b", "/explain and and/or", "a/b", "1/2"):
        assert plain(f"See {text}.") == f"See {text}."
    key = "-----BEGIN RSA PRIVATE KEY----- abc def -----END RSA PRIVATE KEY-----"
    given = ("password=short", "access_token=testvalue", 'password="two words"', "API_KEY = 'a b'")
    for text in ("/opt/project/config", "~/notes/x", key, host, *given):
        assert plain(f"See {text} now") == "See (removed) now"


def test_a_sign_keeps_its_meaning() -> None:
    plain = load_hermes_module("evidence").plain
    assert plain("-2 ms per call.") == "-2 ms per call." and plain("- -2 ms") == "-2 ms"
    assert plain("> 5 ms") == "&gt; 5 ms" and plain("## - **Bold**") == "Bold**"


def test_a_handle_in_a_url_is_no_evidence(world: World) -> None:
    world.point("pr:20")["text"] = "See https://example.org/pr:20"
    note = world.digest()
    assert note is not None and "- Merged: See https://example.org/pr:20 (pr:20)." in note
    # The checker ends a URL at a bracket, so this one is a handle, and it is unknown.
    world.point("pr:20")["text"] = "See https://example.org/a(issue:999)"
    note = world.digest()
    assert note is not None and "(pr:20)" not in _section(note, "Worth your attention")
    assert "(pr:20): unresolved evidence: issue:999." in _section(note, "Provenance")


def test_the_plugins_own_files_are_no_evidence(world: World) -> None:
    names = ("facts.json", "records.json", "draft.md", "candidates.json")
    for number, name in enumerate(names, 30):
        body = "".join(f"## {title}\nSee file:{name}.\n" for title in K1_TITLES)
        world.add_pull(number, "A change", body=body)
        world.point(f"pr:{number}")["text"] = f"It is in file:{name}."
    note = world.digest()
    assert note is not None
    for name in names:
        assert f"unresolved evidence: file:{name}." in note


def test_a_point_with_unknown_evidence_is_dropped(world: World) -> None:
    """Section 12: every handle has to resolve, also one that the summary names."""
    body = "".join(f"## {title}\nSee issue:999.\n" for title in K1_TITLES)
    world.add_pull(30, "A change", body=body)
    world.point("pr:30")["text"] = "It closes issue:999."
    note = world.digest()
    assert note is not None and "issue:999" not in _section(note, "Worth your attention")
    dropped = [line for line in note.splitlines() if "issue:999" in line]
    assert dropped == [
        f"- Dropped: `A change` (pr:30): unresolved evidence: issue:999. {UNVERIFIED}"
    ]


def test_only_drafts_changed(world: World) -> None:
    """The model is not asked about a change that it is not told about."""
    world.set_projects("upstream")
    path = world.gh / "owner__upstream" / "pulls.json"
    rows = json.loads(path.read_text("utf-8"))
    for row in rows:
        row["isDraft"] = True
    path.write_text(json.dumps(rows), "utf-8")
    note = world.digest()
    assert note is not None and world.calls == []
    eli5 = _section(note, "ELI5")
    assert "No pull request was merged or became ready in this period." in eli5
    assert "Evidence: pr:22" in eli5
    # The sentence is not the model's, so it is not offered for rewording.
    assert load_hermes_module("refine").refine(world.score, "latest") == "Nothing was changed."
    assert world.calls == []


def test_a_pull_request_whose_checks_passed_is_explained(world: World) -> None:
    """GitHub does not count a finished check as an update of the pull request."""
    for number, done in ((30, SINCE), (31, "2026-12-08T23:59:59Z")):
        checks = [{"status": "COMPLETED", "conclusion": "SUCCESS", "completedAt": done}]
        fields = {"state": "OPEN", "mergedAt": None, "updatedAt": "2026-12-01T00:00:00Z"}
        world.add_pull(number, "Waited for checks", **fields, statusCheckRollup=checks)
    note = world.digest()
    assert note is not None and "- Ready: Text for pr:30." in note
    assert "Text for pr:31" not in note


def test_a_decision_issue_does_not_take_the_proposals_title() -> None:
    titles = load_hermes_module("digest_job")._titles
    empty: dict[str, Any] = {"milestones": [], "tasks": [], "explorations": []}
    pair = [{"issue": number, "title": "ADR-0001: x", "pr": {"number": 9}} for number in (7, 8)]
    alone = {"issue": 5, "title": "Decision: y", "pr": None}
    found = titles({**empty, "decisions": [*pair, alone]})
    assert found["issue:7"] == found["issue:8"] == "Decision on the proposal: ADR-0001: x"
    assert found["issue:5"] == "Decision: y"


def test_project_named_as_the_host(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform, "node", lambda: "example")
    note = world.digest()
    assert note is not None and "### `example`" in note
    assert load_hermes_module("refine").refine(lambda *_: {}, "latest") == "Nothing was changed."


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
    # The user's own text in the note says nothing about the period.
    world.note().write_text(
        f"- Changes since: 0000\n- Changes since: 2020-01-01T00:00:00Z\n{second}"
    )
    third = world.digest(since=None)
    assert third is not None and third.count(f"- Changes since: {SINCE}") == 1
    # A time with a fraction is valid, and counts as well.
    exact = "2026-12-08T00:00:00.500000Z"
    assert f"- Changes since: {exact}" in (world.digest(since=exact) or "")
    assert f"- Changes since: {exact}" in (world.digest(since=None) or "")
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
        "'the group''s \"new\" members'": 'the group\'s "new" members',
        '"say \\"hi\\""': 'say "hi"',
        ">-\n  my whole\n  group\ntimezone: UTC": "my whole group",
    }.items():
        block = f"```yaml\naudience: {written}\n```\n"
        indented = "".join(f"  {line}\n" for line in block.splitlines())
        text = f"audience: not this one\n\n{indented}"
        (folder / "Deployment.md").write_text(text, "utf-8")
        assert guidance("example")["audience"] == expected
        other = text.replace("```", "~~~").replace("  audience", "  'audience' ")
        (folder / "Deployment.md").write_text(other, "utf-8")
        assert guidance("example")["audience"] == expected
    valid = (folder / "Deployment.md").read_text("utf-8")
    for text in (
        "```yaml\n{audience: my group, machines: {laptop: {}}}\n```\n",
        "<!--\n```yaml\naudience: old\n```\n-->\n```yaml\naudience: my group\n```\n",
        "```text\naudience: old\n```\n```yaml\naudience: >- # readers\n  my\n  group\n```\n",
    ):
        (folder / "Deployment.md").write_text(text, "utf-8")
        assert guidance("example")["audience"] == "my group"
    for text in ("", "```yaml\n- x\n```\n", "```yaml\naudience: [\n```\n"):  # never lost silently
        (folder / "Deployment.md").write_text(f"Text.\n{text}", "utf-8")
        with pytest.raises(load_hermes_module("command").CommandError, match=r"Deployment\.md"):
            guidance("example")
    (folder / "Deployment.md").write_text(valid, "utf-8")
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
    assert "\nIn short: A short answer (pr:20).\n" in answer and "• It matters (pr:20)." in answer
    assert "\nSo what: Nothing.\n" in answer and "Left out: known issues" in answer
    assert UNVERIFIED not in answer and len(briefs) == 1
    assert briefs[0]["summary"]["achieved"] == "Fixed the default tolerance."
    assert briefs[0]["audience"] == "students"
    # Without a summary the model is not asked.
    assert "No summary (pull request predates kit 0.2.0)" in explain(score, "example #15")
    assert explain(score, "example 12").endswith("(pr:12): No summary")
    assert len(briefs) == 1
    with pytest.raises(load_hermes_module("command").CommandError, match="99"):
        explain(score, "example pr:99")


def test_explain_answers_in_plain_text(world: World) -> None:
    """Hermes shows the answer of a slash command as it is, so Markdown would stay visible."""
    _deployment(world)
    world.add_pull(21, "Use `x` for 7 cases")
    explain = load_hermes_module("explain").explain
    given = _explanation("change", "reason", "risk", text="It holds for a < b and b > c.")
    given["points"][1]["changes_decision"] = "no"
    answer = explain(lambda brief, problems: given, "example pr:20")
    assert answer.split("\n")[4:] == [
        "What matters:",
        "• It holds for a < b and b > c (pr:20).",
        "",
        "So what: Nothing.",
        "",
        "Details:",
        "• It holds for a < b and b > c (pr:20).",
        "",
        "Sources: pr:20",
        "",
        "Left out: known issues, risks and limits (empty affects).",
    ]
    # The title is still no claim, and an unsupported number is still marked.
    given["eli5"] = "It takes 98765 seconds."
    answer = explain(lambda brief, problems: given, "example pr:21")
    assert answer.startswith(
        "Pull request “Use 'x' for 7 cases”\n\nIn short: It takes 98765 seconds"
    )
    assert [UNVERIFIED in line for line in answer.split("\n")[:3]] == [False, False, True]
    assert "`" not in explain(lambda brief, problems: given, "example 12")
    # What is checked is what is shown: no sign hides a number, and none is rewritten.
    for hidden in (
        "See https://example.org<98765ms.",
        "<98765>",
        "a <!-- 98765 --> b",
        "<!-- 98765",
        "<!⚠ unverified-- 98765 -->.",
        "<!**-**- 98765 -->.",
        "> 98765. This is the limit.",
        "98765. This is the limit.",
        "> - 98765) This is the limit.",
    ):
        points = [{**point, "text": hidden} for point in given["points"]]
        answer = explain(
            lambda brief, problems, points=points, hidden=hidden: {
                "eli5": hidden,
                "so_what": hidden,
                "points": points,
            },
            "example pr:20",
        )
        shown = [line for line in answer.split("\n") if "98765" in line]
        assert len(shown) == 4 and all(UNVERIFIED in line for line in shown), hidden
    # A number in one point does not support a comparison in the next.
    given = _explanation("change", "reason", "risk", text="It leaves 0 lines pr:20")
    given["points"][1]["text"] = "It is faster"
    answer = explain(lambda brief, problems: given, "example pr:20")
    assert "• It leaves 0 lines pr:20\n" in answer
    assert f"• It is faster (pr:20). {UNVERIFIED}\n" in answer
    given["eli5"] = "**Write** &lt; for < in 'a**b' and **here**."
    answer = explain(lambda brief, problems: given, "example pr:20")
    assert "\nIn short: Write &lt; for < in 'a**b' and here (pr:20).\n" in answer


def test_explain_file_reads_the_commit(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "checkout"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "a.py").write_text("committed = True\n", "utf-8")
    (repo / "LICENSE").write_text("Free.\n", "utf-8")
    who = ("-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "commit.gpgsign=false")
    who += ("-c", "core.hooksPath=/dev/null")
    run_git(repo, "init", "-q")
    run_git(repo, "add", ".")
    run_git(repo, *who, "commit", "-q", "-m", "one")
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
    assert explain(score, "example file:LICENSE").startswith("File “LICENSE”\n")
    # A variable from a git hook does not lead to another repository.
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))
    assert "file:src/a.py" in explain(score, "example src/a.py")
    error = load_hermes_module("command").CommandError
    for bad in ("new.py", "src/", "../a.py", "/etc/hosts"):
        with pytest.raises(error):
            explain(score, f"example {bad}")
    with pytest.raises(error, match="no local path"):
        explain(score, "upstream src/a.py")
    _deployment(world, upstream=str(repo / "src"))
    with pytest.raises(error, match="not a repository's root"):
        explain(score, "upstream a.py")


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
        "> - Ready: Said simply (pr:22).",
    ]
    assert {brief["wish"] for brief in briefs} == {"use simple words"}
    assert "No summary" not in json.dumps([brief["lines"] for brief in briefs])

    # An unusable answer changes nothing.
    text = path.read_text("utf-8")
    assert refine(lambda brief, problems: {}, "latest again") == "Nothing was changed."
    assert path.read_text("utf-8") == text


@pytest.mark.parametrize(
    "text", ["The tolerance is corrected", "Look: pr:20 corrects it"], ids=["other", "both"]
)
def test_refine_keeps_the_warnings(world: World, text: str) -> None:
    """A mark goes only when a new text cites nothing but the line's own source."""
    world.point("pr:20")["text"] = f"{text} (pr:10)."
    world.digest()
    marked = f"- Merged: {text} (pr:10) (pr:20). {UNVERIFIED}"
    assert marked in world.note().read_text("utf-8").splitlines()
    refine = load_hermes_module("refine").refine
    before = world.note().read_text("utf-8")
    assert refine(lambda brief, problems: {}, "latest") == "Nothing was changed."
    assert world.note().read_text("utf-8") == before

    def score(text: str) -> Any:
        return lambda brief, problems: {
            "lines": [{"n": x["n"], "text": text} for x in brief["lines"] if "pr:20" in x["text"]]
        }

    refine(score("Corrected (pr:10)."), "latest shorter")
    lines = world.note().read_text("utf-8").splitlines()
    assert f"- Merged: Corrected (pr:10) (pr:20). {UNVERIFIED}" in lines
    refine(score("It is corrected."), "latest shorter")
    assert "- Merged: It is corrected (pr:20)." in world.note().read_text("utf-8").splitlines()


def test_refine_does_not_replace_a_newer_digest(world: World) -> None:
    world.digest()

    def score(brief: dict[str, Any], problems: list[str]) -> dict[str, Any]:
        world.answers["example"]["eli5"] = "A newer text."
        world.digest()
        return {"lines": [{"n": line["n"], "text": "Reworded."} for line in brief["lines"]]}

    with pytest.raises(load_hermes_module("command").CommandError, match="has changed meanwhile"):
        load_hermes_module("refine").refine(score, "latest")
    assert "A newer text." in world.note().read_text("utf-8")


def test_refine_arguments(world: World) -> None:
    module = load_hermes_module("refine")
    error = load_hermes_module("command").CommandError
    for usage in ("", "Projects.md shorter", "../x shorter"):
        assert module.refine(world.score, usage) == module.USAGE
    with pytest.raises(error, match="no digest note"):
        module.refine(world.score, "latest")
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
            job = jobs.setdefault(job_id, {"job_id": job_id, "enabled": True})
            if action == "resume":
                job["enabled"] = True
            else:
                job.update(args, prompt_preview=args["prompt"])
            job["monitor_script"] = job.get("monitor")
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
    script.write_text(script.read_text("utf-8").replace("tf-refinery x", "old"), "utf-8")
    assert module.sync_jobs(wanted, scheduler) == [
        "updated refinery-digest",
        "updated refinery-ingest",
    ]
    assert module.sync_jobs(wanted, scheduler) == []
    assert "exec tf-refinery x" in script.read_text("utf-8")

    for changed in (
        {"enabled": False},
        {"deliver": "telegram"},
        {"repeat": "1/3"},
        {"monitor": "x.sh"},
        {"workdir": "x"},
    ):
        jobs["refinery-digest"].update(changed)
        if "monitor" in changed:
            jobs["refinery-digest"]["monitor_script"] = changed["monitor"]
        assert module.sync_jobs(wanted, scheduler) == ["updated refinery-digest"]
        assert module.sync_jobs(wanted, scheduler) == []

    # A file that is not ours is never replaced, and the job is left as it is.
    error = load_hermes_module("command").CommandError
    script.write_text("#!/bin/sh\nmine\n", "utf-8")
    with pytest.raises(error, match="not Refinery's"):
        module.sync_jobs(wanted, scheduler)
    assert script.read_text("utf-8") == "#!/bin/sh\nmine\n"
    script.unlink()
    (tmp_path / "other.sh").write_text("other\n", "utf-8")
    script.symlink_to(tmp_path / "other.sh")
    with pytest.raises(error, match="not Refinery's"):
        module.sync_jobs(wanted, scheduler)
    assert (tmp_path / "other.sh").read_text("utf-8") == "other\n"

    refused = module.HermesScheduler(lambda tool, args: '{"error": "no"}', tmp_path)
    with pytest.raises(load_hermes_module("command").CommandError, match="refused: no"):
        refused.list()


def test_plugin_registers_its_tools_and_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OBSIDIAN_VAULT_PATH", raising=False)
    tools: dict[str, Any] = {}
    commands: dict[str, Any] = {}
    ctx = SimpleNamespace(
        register_tool=lambda name, toolset, schema, handler: tools.update({name: handler}),
        register_command=lambda name, handler, **_: commands.update({name: handler}),
    )
    load_hermes_module("digest_job")
    sys.modules["_refinery_hermes"].register(ctx)  # type: ignore[attr-defined]
    names = ("projects", "jobs", "records", "digest_data", "check_claims", "distill", "digest")
    assert set(tools) == {f"refinery_{name}" for name in names}
    assert "M6" in commands["feedback"]("x") and "M6" in commands["apply-proposals"]("")
    # A tool answers with the failure instead of raising it.
    monkeypatch.setenv("PATH", "")
    assert "not installed" in json.loads(tools["refinery_projects"]({}))["error"]
