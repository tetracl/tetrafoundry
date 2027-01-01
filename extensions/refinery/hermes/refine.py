"""``/refine-note``: rewrite the texts of a digest note as the user wishes."""

from __future__ import annotations

import re
from typing import Any

from .command import CommandError, guidance, refinery, vault_dir
from .digest_job import (
    ATTENTION,
    ELI5,
    NOT_READY,
    REGION_RE,
    ROUTINE,
    UNCHANGED,
    Score,
    note_path,
    write_region,
)
from .evidence import (
    NOT_WRITTEN,
    UNVERIFIED,
    Evidence,
    Row,
    cite,
    confine,
    handles_in,
    last_handle,
    plain,
    settle,
)

USAGE = (
    "Usage: /refine-note <date or latest> [what to change]\n"
    "Only digest notes can be refined so far."
)

_TARGET_RE = re.compile(
    r"(?:Refinery/)?(?:Digests/)?(?P<date>\d{4}-\d{2}-\d{2}|latest)(?: Digest)?(?:\.md)?"
    r"(?:\s+(?P<wish>.+))?",
    re.DOTALL,
)
_FIXED = ("Evidence: ", UNCHANGED, NOT_READY, NOT_WRITTEN)  # written by code
_WISH = "Make the texts easier to read, and follow the style and profile notes."
# A line with a quoted title was written by code, for example where a summary is missing.
_POINT_RE = re.compile(r"(?:> )?- (?:Merged|Ready): (?!`)")


def _editable(lines: list[str]) -> dict[str, dict[int, str]]:
    """Return the lines a model wrote, by project and line number."""
    found: dict[str, dict[int, str]] = {}
    section = project = None
    for number, line in enumerate(lines):
        if line.startswith("## "):
            section, project = line[3:].strip(), None
        elif line.startswith("### "):
            project = line[4:].strip("` ")
        elif project is not None and (
            (section in (ATTENTION, ROUTINE) and _POINT_RE.match(line))
            or (section == ELI5 and line.strip() and not line.startswith(_FIXED))
        ):
            found.setdefault(project, {})[number] = line
    return found


def _sources(line: str) -> list[str]:
    """Return what a new text for a line has to cite, its own source last.

    A marked line may cite a wrong source, so only its own one counts.
    """
    own = last_handle(line) if _POINT_RE.match(line) else None
    others = [] if UNVERIFIED in line else sorted(handles_in(line) - {own})
    return [*others, own] if own else others


def _rewrite(score: Score, project: str, old: dict[int, str], wish: str) -> dict[int, str]:
    prefixes = {n: m.group() if (m := _POINT_RE.match(line)) else "" for n, line in old.items()}
    brief = {
        "name": project,
        **guidance(project),
        "wish": wish,
        "lines": [
            {"n": n, "text": line[len(prefixes[n]) :].replace(UNVERIFIED, "").strip()}
            for n, line in old.items()
        ],
    }

    def render(answer: Any) -> tuple[list[Row], list[str]]:
        given = answer.get("lines") if isinstance(answer, dict) else None
        new: dict[int, str] = {}
        problems = [] if isinstance(given, list) else ["The lines are missing."]
        for item in given if isinstance(given, list) else []:
            number = item.get("n") if isinstance(item, dict) else None
            text = plain(item.get("text")) if isinstance(number, int) and number in old else ""
            if text:
                handles = _sources(old[number])
                line = prefixes[number] + cite(text, *handles)
                new[number], wrong = confine(line, set(handles))
                problems += wrong
        return [(str(n), new.get(n, line)) for n, line in old.items()], problems

    evidence = Evidence(project, refinery("collect", "github", "--project", project))
    rows = settle(lambda problems: score(brief, problems), render, evidence)
    return {int(number): line for number, line in rows}


def _region(date: str) -> re.Match[str]:
    try:
        note = (vault_dir() / note_path(date)).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise CommandError(f"cannot read Refinery/{note_path(date)}") from exc
    region = REGION_RE.search(note)
    if region is None:
        raise CommandError(f"Refinery/{note_path(date)} has no digest written by Refinery")
    return region


def refine(score: Score, raw_args: str) -> str:
    """Answer ``/refine-note <note> <what to change>``."""
    target = _TARGET_RE.fullmatch(raw_args.strip())
    if target is None:
        return USAGE
    date = target.group("date")
    if date == "latest":
        names = [p.name[:10] for p in (vault_dir() / "Digests").glob("????-??-?? Digest.md")]
        if not names:
            raise CommandError("there is no digest note yet")
        date = max(names)
    region = _region(date)
    lines = region.group("body").split("\n")
    before = list(lines)
    for project, old in _editable(lines).items():
        for number, line in _rewrite(score, project, old, target.group("wish") or _WISH).items():
            lines[number] = line
    if lines == before:
        return "Nothing was changed."
    if _region(date).group() != region.group():
        raise CommandError(f"Refinery/{note_path(date)} has changed meanwhile; try again")
    write_region(note_path(date), "\n".join(lines))
    return f"Refinery/{note_path(date)} was rewritten."
