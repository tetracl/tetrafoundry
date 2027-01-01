"""``/refine``: rewrite the texts of a digest note as the user wishes."""

from __future__ import annotations

import re
from typing import Any

from .command import CommandError, guidance, refinery, vault_dir
from .digest_job import ATTENTION, ELI5, REGION, UNCHANGED, Score, note_path, write_region
from .evidence import UNVERIFIED, Evidence, Row, cite, plain, settle

USAGE = "Usage: /refine <date or latest> <what to change>\nOnly digest notes can be refined so far."

_TARGET_RE = re.compile(
    r"(?:Refinery/)?(?:Digests/)?(?P<date>\d{4}-\d{2}-\d{2}|latest)(?: Digest)?(?:\.md)?"
    r"(?:\s+(?P<wish>.+))?",
    re.DOTALL,
)
_REGION_RE = re.compile(
    rf"^<!-- refinery:begin {REGION} v\d+ sha=[0-9a-f]+ -->\n(?P<body>.*?)"
    rf"^<!-- refinery:end {REGION} -->$",
    re.DOTALL | re.MULTILINE,
)
_HANDLE_RE = re.compile(r"\b(?:pr|issue|adr):\d+\b")
_PREFIX_RE = re.compile(r"- (?:(?:Merged|Ready): )?")


def _editable(lines: list[str]) -> dict[str, dict[int, str]]:
    """Return the lines a model wrote, by project and line number.

    Lines with a quoted title were written by code, for example where a summary is missing.
    """
    found: dict[str, dict[int, str]] = {}
    section = project = None
    for number, line in enumerate(lines):
        if line.startswith("## "):
            section, project = line[3:].strip(), None
        elif line.startswith("### "):
            project = line[4:].strip()
        elif (
            section in (ELI5, ATTENTION)
            and project is not None
            and line.strip()
            and not line.startswith((">", "Evidence: ", UNCHANGED))
            and not _PREFIX_RE.sub("", line, count=1).startswith("`")
        ):
            found.setdefault(project, {})[number] = line.replace(UNVERIFIED, "").rstrip()
    return found


def _rewrite(score: Score, project: str, old: dict[int, str], wish: str) -> dict[int, str]:
    prefixes = {n: m.group() if (m := _PREFIX_RE.match(line)) else "" for n, line in old.items()}
    brief = {
        "name": project,
        **guidance(project),
        "wish": wish,
        "lines": [{"n": n, "text": line[len(prefixes[n]) :]} for n, line in old.items()],
    }

    def render(answer: Any) -> tuple[list[Row], list[str]]:
        given = answer.get("lines") if isinstance(answer, dict) else None
        new: dict[int, str] = {}
        for item in given if isinstance(given, list) else []:
            number = item.get("n") if isinstance(item, dict) else None
            if number in old and (text := plain(item.get("text") or "")):
                handles = dict.fromkeys(_HANDLE_RE.findall(old[number]))
                new[number] = prefixes[number] + cite(text, *handles)
        problems = [] if isinstance(given, list) else ["The lines are missing."]
        return [(str(n), new.get(n, line)) for n, line in old.items()], problems

    evidence = Evidence(project, refinery("collect", "github", "--project", project))
    rows = settle(lambda problems: score(brief, problems), render, evidence)
    return {int(number): line for number, line in rows}


def refine(score: Score, raw_args: str) -> str:
    """Answer ``/refine <note> <what to change>``."""
    target = _TARGET_RE.fullmatch(raw_args.strip())
    if target is None or target.group("wish") is None:
        return USAGE
    date = target.group("date")
    if date == "latest":
        names = [p.name[:10] for p in (vault_dir() / "Digests").glob("????-??-?? Digest.md")]
        if not names:
            raise CommandError("there is no digest note yet")
        date = max(names)
    try:
        note = (vault_dir() / note_path(date)).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise CommandError(f"cannot read Refinery/{note_path(date)}") from exc
    region = _REGION_RE.search(note)
    if region is None:
        raise CommandError(f"Refinery/{note_path(date)} has no digest written by Refinery")
    lines = region.group("body").split("\n")
    before = list(lines)
    for project, old in _editable(lines).items():
        for number, line in _rewrite(score, project, old, target.group("wish")).items():
            lines[number] = line
    if lines == before:
        return "Nothing was changed."
    write_region(note_path(date), "\n".join(lines))
    return f"Refinery/{note_path(date)} was rewritten."
