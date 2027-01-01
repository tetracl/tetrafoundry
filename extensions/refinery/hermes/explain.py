"""``/explain``: explain one pull request or source file in the chat (design section 12)."""

from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath
from typing import Any

from .command import CommandError, guidance, refinery, run_program
from .digest_job import Score, missing_summary
from .evidence import (
    NOT_WRITTEN,
    Evidence,
    Row,
    cite,
    confine,
    handles_in,
    plain,
    quoted,
    read_points,
    settle,
)

USAGE = "Usage: /explain [project] <pr:12 or path/to/file>"
LATER = "Not available yet: symbols come with milestone M4 of Refinery, and runs with M5."

_MAX_FILE_CHARS = 60_000
_PR_RE = re.compile(r"(?:pr:|#)?([0-9]{1,9})")
_PR_ASPECTS = {
    "change": "what changed",
    "reason": "why it was done this way",
    "risk": "known issues, risks and limits",
}
_FILE_ASPECTS = {
    "purpose": "what the file is for",
    "use": "how other code or people use it",
    "risk": "what to know before changing it",
}


def _shown(title: str) -> str:
    return f"“{quoted(title)[1:-1]}”"


def _explain(
    score: Score,
    subject: dict[str, Any],
    aspects: dict[str, str],
    handles: list[str],
    evidence: Evidence,
) -> str:
    """Return the answer as plain text, because Hermes may show it without reading Markdown.

    No line starts with the model's words, where the checker could take a number for a list mark.
    """
    source = [subject.get("content") or "", *(subject.get("summary") or {}).values()]
    allowed = {*handles, *handles_in(*handles, subject["title"], *source)}
    brief = {**subject, "items": [{"id": key, "about": text} for key, text in aspects.items()]}

    def render(answer: Any) -> tuple[list[Row], list[str]]:
        answer = answer if isinstance(answer, dict) else {}
        points, problems = read_points(answer, list(aspects), {}, note=False)
        routing = evidence.route(points, dict.fromkeys(aspects, handles))
        texts = {point["id"]: cite(point["text"], *handles) for point in points}
        eli5, so_what = (plain(answer.get(key), note=False) for key in ("eli5", "so_what"))
        problems += [
            f"The {name} is missing."
            for name, text in (("eli5", eli5), ("so_what", so_what))
            if not text
        ]
        # The empty lines between points keep their sentences apart for the checker.
        main = [line for key in routing["main"] for line in (f"• {texts[key]}", "")]
        details = [line for key in routing["appendix"] for line in ("", f"• {texts[key]}")]
        lines = [
            # A code span until the claims are checked: a title makes none.
            f"{subject['kind']} {quoted(subject['title'])}",
            "",
            f"In short: {cite(eli5, *handles) if eli5 else NOT_WRITTEN}",
            "",
            "What matters:",
            *(main or ["• Nothing that needs you.", ""]),
            f"So what: {so_what or NOT_WRITTEN}",
        ]
        if details:
            lines += ["", "Details:", *details[1:]]
        lines += ["", f"Sources: {', '.join(handles)}"]
        if routing["dropped"]:
            reasons = [f"{aspects[key]} ({why})" for key, why in routing["reasons"].items()]
            lines += ["", f"Left out: {'; '.join(reasons)}."]
        rows: list[Row] = []
        for line in lines:
            line, wrong = confine(line, allowed)
            rows.append(("", line))
            problems += wrong
        return rows, problems

    title, *lines = (line for _, line in settle(lambda p: score(brief, p), render, evidence))
    title = title.replace(quoted(subject["title"]), _shown(subject["title"]))
    return "\n".join([title, *lines])


def find_pull(records: dict[str, Any], number: int) -> dict[str, Any] | None:
    """Return title, summary and kind of one pull request in the records.

    The title of a task or decision is that of its issue, so ``kind`` says what it names.
    """
    for section, kind in (("tasks", "Task"), ("decisions", "Decision")):
        for item in records[section]:
            if item["pr"] and item["pr"]["number"] == number:
                adr = section == "decisions"
                return {**item["pr"], "title": item["title"], "adr": adr, "kind": kind}
    for pull in records["pulls"]:
        if pull["number"] == number:
            return {**pull, "adr": False, "kind": "Pull request"}
    return None


def explain_pull(score: Score, project: str, number: int) -> str:
    """Explain a pull request from its K1 summary; without one, say so."""
    records = refinery("collect", "github", "--project", project)
    pull = find_pull(records, number)
    if pull is None:
        raise CommandError(f"project {project!r} has no pull request {number} in its records")
    handle = f"pr:{number}"
    if missing := missing_summary(pull):
        return f"{pull['kind']} {_shown(pull['title'])} ({handle}): {missing}"
    subject = {
        **guidance(project),
        "kind": pull["kind"],
        "title": pull["title"],
        "state": pull["state"],
        "summary": pull["summary"]["sections"],
    }
    return _explain(score, subject, _PR_ASPECTS, [handle], Evidence(project, records))


def explain_file(score: Score, project: dict[str, Any], path: str) -> str:
    """Explain a file at the newest commit of the project's local checkout."""
    if not project["path"]:
        raise CommandError(f"project {project['name']!r} has no local path on this machine")
    relative = PurePosixPath(path)
    if relative.is_absolute() or ".." in relative.parts:
        raise CommandError("give the file's path inside the project")
    root = run_program(["git", "-C", project["path"], "rev-parse", "--show-toplevel"]).strip()
    if not os.path.samefile(root, project["path"]):
        raise CommandError(f"the path of project {project['name']!r} is not a repository's root")
    git = ["git", "-C", root]
    commit = run_program([*git, "rev-parse", "--short=12", "HEAD"]).strip()
    name = relative.as_posix()
    try:
        text = run_program([*git, "cat-file", "blob", f"{commit}:{name}"])
    except CommandError as exc:
        raise CommandError(f"{name!r} is not a file at commit {commit}") from exc
    subject = {
        **guidance(project["name"]),
        "kind": "File",
        "title": name,
        "content": text[:_MAX_FILE_CHARS],
        "content_is_cut": len(text) > _MAX_FILE_CHARS,
    }
    handles = [f"file:{name}", f"commit:{commit}"]
    evidence = Evidence(project["name"], None, repo=Path(root))
    return _explain(score, subject, _FILE_ASPECTS, handles, evidence)


def explain(score: Score, raw_args: str) -> str:
    """Answer ``/explain [project] <target>``."""
    words = raw_args.split()
    if not 1 <= len(words) <= 2:
        return USAGE
    target = words[-1]
    number = _PR_RE.fullmatch(target)
    path = target.removeprefix("file:")
    if target.startswith("run:") or (
        number is None and path == target and "/" not in path and "." not in path
    ):
        return LATER
    projects = {item["name"]: item for item in refinery("projects")["projects"]}
    if len(words) == 1 and len(projects) != 1:
        return f"{USAGE}\nName one of the projects: {', '.join(projects) or 'none registered'}"
    name = words[0] if len(words) == 2 else next(iter(projects))
    if name not in projects:
        raise CommandError(f"unknown project {name!r}; registered: {', '.join(projects)}")
    if number is not None:
        return explain_pull(score, name, int(number.group(1)))
    return explain_file(score, projects[name], path)
