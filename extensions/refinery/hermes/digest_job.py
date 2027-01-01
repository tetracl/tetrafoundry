"""The digest job: one note per run (design section 13).

Code selects, orders and checks; the model only supplies texts and scores.
"""

from __future__ import annotations

import logging
import re
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .command import CommandError, guidance, refinery, vault_dir
from .evidence import (
    NOT_WRITTEN,
    Evidence,
    Row,
    cite,
    confine,
    handles_in,
    mark,
    plain,
    quoted,
    read_points,
    redraft,
)

logger = logging.getLogger(__name__)

Score = Callable[[dict[str, Any], list[str]], dict[str, Any]]

REGION = "digest"
NO_SUMMARY = "No summary (pull request predates kit 0.2.0)"
NO_ADR_SUMMARY = "No summary"  # the kit does not ask for one (ADR-0009)
SINCE_LABEL = "Changes since:"
MAX_MAIN, MAX_APPENDIX = 5, 3  # design section 12

NEEDS_YOU = "Needs you"
ELI5 = "ELI5"
UNCHANGED = "Nothing changed in this period."
NOT_READY = "No pull request was merged or became ready in this period."
ATTENTION = "Worth your attention"
MILESTONES = "Milestone progress"
ROUTINE = "Routine"
EXPLORATIONS = "Explorations closed"
PROVENANCE = "Provenance"
SECTIONS = (NEEDS_YOU, ELI5, ATTENTION, MILESTONES, ROUTINE, EXPLORATIONS, PROVENANCE)

REGION_RE = re.compile(
    rf"^<!-- refinery:begin {REGION} v\d+ sha=[0-9a-f]+ -->\n(?P<body>.*?)"
    rf"^<!-- refinery:end {REGION} -->$",
    re.DOTALL | re.MULTILINE,
)
_SINCE_RE = re.compile(
    rf"^- {re.escape(SINCE_LABEL)} (\d{{4}}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z)$", re.MULTILINE
)


def missing_summary(pull: dict[str, Any]) -> str | None:
    """Return the sentence that stands in for a missing or incomplete K1 summary."""
    if all(pull["summary"]["sections"].values()):
        return None
    return NO_ADR_SUMMARY if pull["adr"] else NO_SUMMARY


def _titles(records: dict[str, Any]) -> dict[str, str]:
    titles: dict[str, str] = {}
    for section in ("milestones", "tasks", "explorations", "decisions"):
        for item in records[section]:
            if item["issue"] is not None:
                # A decision with a proposal has the proposal's title.
                linked = section == "decisions" and item["pr"] is not None
                title = f"Decision on the proposal: {item['title']}" if linked else item["title"]
                titles[f"issue:{item['issue']}"] = title
    return titles


def _brief(project: dict[str, Any]) -> dict[str, Any]:
    """Return what the model gets to read about one project."""
    titles = _titles(project["records"])
    handles = [handle for changed in project["changed"].values() for handle in changed]
    return {
        "name": project["name"],
        "role": project["role"],
        **guidance(project["name"]),
        "items": [
            {
                "id": pull["evidence"],
                "title": pull["title"],
                "status": pull["status"],
                "summary": None if missing_summary(pull) else pull["summary"]["sections"],
            }
            for pull in project["pull_requests"]
        ],
        "changed_issues": {h: titles[h] for h in handles if h in titles},
        # What waits in a followed project stands only in its callout.
        "waiting": project["needs_you"],
    }


def _callout(title: str, lines: list[str]) -> list[str]:
    return ["", f"> [!info]- {title}", *(f"> {line}" for line in lines)] if lines else []


def _items(items: list[dict[str, str]]) -> list[str]:
    return [f"- {quoted(item['title'])} ({item['evidence']}): {item['need']}" for item in items]


def _milestones(project: dict[str, Any]) -> list[str]:
    changed = project["changed"]["milestones"]
    return [
        f"- {quoted(ms['title'])} (issue:{ms['issue']}): "
        f"{ms['tasks_closed']} of {ms['tasks_total']} tasks closed."
        for ms in project["records"]["milestones"]
        if ms["state"] == "open" or f"issue:{ms['issue']}" in changed
    ]


def _draft(project: dict[str, Any], score: Score, evidence: Evidence) -> dict[str, Any]:
    """Return the texts and scores for one project."""
    brief = _brief(project)
    pulls = {pull["evidence"]: pull for pull in project["pull_requests"]}
    fixed = {handle: text for handle, pull in pulls.items() if (text := missing_summary(pull))}
    waiting = [item["evidence"] for item in brief["waiting"]]
    # Everything the model was told about the project as a whole.
    sources = list(dict.fromkeys([*pulls, *brief["changed_issues"], *waiting]))
    named = {
        item["id"]: handles_in(item["id"], item["title"], *(item["summary"] or {}).values())
        for item in brief["items"]
    }

    def read(answer: Any) -> tuple[dict[str, Any], list[str], list[str]]:
        answer = answer if isinstance(answer, dict) else {}
        points, problems = read_points(answer, list(pulls), fixed)
        eli5 = plain(answer.get("eli5"))
        if not eli5:
            problems.append("The eli5 is missing.")
        eli5, wrong = confine(eli5 or NOT_WRITTEN, set(sources).union(*named.values()))
        problems += wrong
        texts = {}
        for point in points:
            handle, text = point["id"], point["text"]
            if handle not in fixed and text != NOT_WRITTEN:
                texts[handle], wrong = confine(cite(text, handle), named[handle])
                problems += wrong
        draft = {"eli5": eli5, "sources": sources, "points": points, "texts": texts, "fixed": fixed}
        return draft, [eli5, "", *texts.values()], problems

    # Without a change that the model is told about there is nothing to explain.
    if not pulls and not brief["changed_issues"]:
        return read({})[0]
    return redraft(lambda problems: score(brief, problems), read, evidence)


def _route(routings: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Apply the limits of design section 12 to the whole note.

    Evidence is checked for each project, but the limits count for the note. No point has an
    effect key, so they all rank the same and the order is that of project and ID.
    """
    main = sorted((name, h) for name, routing in routings.items() for h in routing["main"])
    rest = [(name, h) for name, routing in routings.items() for h in routing["appendix"]]
    appendix = sorted([*main[MAX_MAIN:], *rest])
    main = main[:MAX_MAIN]
    reasons = {name: dict(routing["reasons"]) for name, routing in routings.items()}
    for name, handle in appendix[MAX_APPENDIX:]:
        reasons[name][handle] = "appendix capacity exceeded"
    return {
        name: {
            "main": [h for owner, h in main if owner == name],
            "appendix": [h for owner, h in appendix[:MAX_APPENDIX] if owner == name],
            "reasons": reasons[name],
        }
        for name in routings
    }


def _render(project: dict[str, Any], draft: dict[str, Any], routing: dict[str, Any]) -> list[Row]:
    """Return the lines of one project, each with its section."""
    pulls = {pull["evidence"]: pull for pull in project["pull_requests"]}
    fixed, texts = draft["fixed"], draft["texts"]
    changed = [handle for handles in project["changed"].values() for handle in handles]

    def describe(handle: str) -> str:
        status = "Merged" if pulls[handle]["status"] == "merged" else "Ready"
        if handle in texts:
            return f"- {status}: {texts[handle]}"
        text = fixed.get(handle, NOT_WRITTEN)
        return f"- {status}: {quoted(pulls[handle]['title'])} ({handle}). {text}"

    eli5: list[str] = []
    if changed or pulls:
        described = bool(pulls) or any(handle.startswith("issue:") for handle in changed)
        eli5 = [draft["eli5"] if described else NOT_READY]
        eli5 += ["", f"Evidence: {', '.join(draft['sources'] if described else changed)}"]
    elif project["needs_you"] or project["waiting_for_maintainer"]:
        eli5 = [UNCHANGED]

    bots = [handle for handle in routing["appendix"] if pulls[handle]["bot"]]
    others = [handle for handle in routing["appendix"] if handle not in bots]
    dropped = [
        f"- Dropped: {quoted(pulls[handle]['title'])} ({handle}): {reason}. "
        f"{fixed.get(handle, '')}".rstrip()
        for handle, reason in sorted(routing["reasons"].items())
    ]
    left_out = [h for h in changed if h.startswith("pr:") and h not in pulls]

    records = project["records"]
    provenance = [f"- Records: {quoted(records['schema'])}, collected {records['collected']}"]
    if records["kit_version"]:
        provenance.append(f"- Kit version: {quoted(records['kit_version'])}")
    if left_out:
        provenance.append(f"- Changed, but not newly merged or ready: {', '.join(left_out)}")
    lines = {
        NEEDS_YOU: _items(project["needs_you"]),
        ELI5: eli5,
        ATTENTION: [
            *map(describe, routing["main"]),
            *_callout("Waiting for the maintainer", _items(project["waiting_for_maintainer"])),
        ],
        MILESTONES: _milestones(project) if eli5 else [],
        ROUTINE: [
            *_callout("Pull requests by bots", list(map(describe, bots))),
            *_callout("Other pull requests", list(map(describe, others))),
        ],
        EXPLORATIONS: [
            f"- {quoted(item['title'])} (issue:{item['issue']})"
            for item in records["explorations"]
            if item["state"] == "closed" and f"issue:{item['issue']}" in changed
        ],
        PROVENANCE: [*provenance, *dropped] if eli5 else [],
    }
    # An empty line after each section keeps its sentences apart from the next one.
    return [(s, line) for s in SECTIONS if lines[s] for line in (*lines[s], "")]


def _rows(projects: list[dict[str, Any]], score: Score) -> dict[str, list[Row]]:
    """Return the checked lines of every project."""
    evidence = {p["name"]: Evidence(p["name"], p["records"]) for p in projects}
    drafts = {p["name"]: _draft(p, score, evidence[p["name"]]) for p in projects}
    routings = {
        name: evidence[name].route(draft["points"], {p["id"]: [p["id"]] for p in draft["points"]})
        for name, draft in drafts.items()
    }
    routed = _route(routings)
    return {
        p["name"]: mark(_render(p, drafts[p["name"]], routed[p["name"]]), evidence[p["name"]])
        for p in projects
    }


def _compose(rows: dict[str, list[Row]], provenance: list[str]) -> str:
    lines: list[str] = []
    for section in SECTIONS:
        lines += [f"## {section}", ""]
        if section == PROVENANCE:
            lines += [*provenance, ""]
        filled = {
            name: part
            for name, all_rows in rows.items()
            if (part := [line for place, line in all_rows if place == section])
        }
        for name, part in filled.items():
            lines += [f"### `{name}`", "", *part]  # a name may hold digits
        if not filled and section != PROVENANCE:
            lines += ["Nothing.", ""]
    return "\n".join(lines).rstrip() + "\n"


def project_parts(note: str) -> dict[str, str]:
    """Return each project's lines from all sections of a digest note."""
    parts: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in note.splitlines():
        if line.startswith("### "):
            current = parts.setdefault(line[4:].strip("` "), [])
        elif line.startswith(("## ", "<!-- refinery:")):
            current = None
        elif current is not None:
            current.append(line)
    return {name: "\n".join(lines) for name, lines in parts.items()}


def note_path(date: str) -> str:
    """Return the path of a day's digest under ``Refinery/``."""
    return f"Digests/{date} Digest.md"


def write_region(path: str, text: str) -> dict[str, Any]:
    """Write the digest's region of a note through the vault writer."""
    with tempfile.TemporaryDirectory(prefix="refinery-") as tmp:
        content = Path(tmp, "note.md")
        content.write_text(text, "utf-8")
        return refinery("note", "write", path, "--region", REGION, str(content))


def _collect(since: str | None) -> dict[str, Any]:
    return refinery("digest", "data", *(["--since", since] if since else []))


def _time(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise CommandError(f"the digest note of this day names no valid time: {text}") from exc


def _written_since(date: str) -> str | None:
    """Return where the period of this day's note starts, when there is one already."""
    path = vault_dir() / note_path(date)
    try:
        region = REGION_RE.search(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise CommandError(f"cannot read Refinery/{note_path(date)}") from exc
    found = _SINCE_RE.findall(region.group("body")) if region else []
    return found[-1] if found else None


def run_digest(
    score: Score,
    *,
    since: str | None = None,
    model_name: Callable[[], str | None] = lambda: None,
    session: str | None = None,
) -> str | None:
    """Write the digest note and return its path, or return None after a quiet run."""
    data = _collect(since)
    if data["quiet"]:
        logger.info("refinery-digest: nothing changed and nothing waits; no note written")
        return None
    date = data["collected"][:10]
    earlier = _written_since(date)
    # A second run on one day replaces the note, so it also covers the first run's period.
    if earlier is not None and _time(earlier) < _time(data["since"]):
        data = _collect(earlier)
    rows = _rows(data["projects"], score)
    model = model_name()
    provenance = [
        f"- Digest time: {data['collected']}",
        f"- {SINCE_LABEL} {data['since']}",
        "- Source: `tf-refinery digest data`",
        f"- Model: {quoted(model) if model else 'not recorded'}",
    ]
    if session:
        provenance.append(f"- Host session: {quoted(session)}")
    written = write_region(note_path(date), _compose(rows, provenance))
    return f"Refinery/{written['path']}"
