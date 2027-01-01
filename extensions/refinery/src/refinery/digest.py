"""Data for one digest run, computed without a model (design section 13)."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from refinery.collect import (
    Collected,
    CollectorError,
    CollectorInputError,
    collect_project,
    format_utc,
    parse_utc,
)
from refinery.registry import list_projects
from refinery.summary import iter_markdown_lines

SCHEMA = "refinery.digest_data/1"
# The digest note writes its time, the ``collected`` field, in Provenance after this label.
DIGEST_TIME_LABEL = "Digest time:"

_DEFAULT_PERIOD = timedelta(hours=24)
_NOTE_NAME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} Digest\.md")
_HEADING_RE = re.compile(r"^#{1,6}[ \t]+(?P<title>.*?)[ \t#]*$")
_TIME_RE = re.compile(rf"^[ \t>]*(?:[-*+][ \t]+)?{re.escape(DIGEST_TIME_LABEL)}[ \t]*(\S+)[ \t]*$")
_CHECKS_TEXT = {"pass": "checks pass", "none": "no checks are configured"}


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _note_time(text: str) -> datetime | None:
    """Return the digest time written in the Provenance section of a digest note."""
    in_provenance = False
    for line, in_fence, in_comment in iter_markdown_lines(text):
        if in_fence or in_comment:
            continue
        if heading := _HEADING_RE.match(line):
            in_provenance = heading.group("title").lower() == "provenance"
        elif in_provenance and (m := _TIME_RE.match(line)):
            try:
                return parse_utc(m.group(1), field="digest time")
            except CollectorError:
                return None
    return None


def default_since(vault: Path, now: datetime) -> datetime:
    """Return the time of the newest digest note, or 24 hours before ``now`` without one.

    A note whose time is missing, unreadable or in the future is passed over for the next
    older one, so a damaged note makes the period longer and never hides a change.
    """
    folder = Path(vault) / "Refinery" / "Digests"
    names = [p for p in folder.glob("* Digest.md") if _NOTE_NAME_RE.fullmatch(p.name)]
    for path in sorted(names, key=lambda p: p.name, reverse=True):
        try:
            written = _note_time(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeDecodeError):
            continue
        if written is not None and written <= now:
            return written
    return now - _DEFAULT_PERIOD


def open_items(collected: Collected) -> list[dict[str, str]]:
    """List what waits for the maintainer; ``collected`` must not be cut by ``since``."""
    records = collected.records
    items: list[dict[str, str]] = []

    def add(kind: str, evidence: str, title: str, need: str) -> None:
        items.append({"kind": kind, "evidence": evidence, "title": title, "need": need})

    decisions = records["decisions"]
    # One proposal can answer several decision issues, and one pull request can close
    # several tasks; each is one item.
    adrs = {dec["pr"]["number"]: dec for dec in decisions if dec["pr"] is not None}
    pulls = {
        pull["number"]: (title, pull)
        for title, pull in (
            *((task["title"], task["pr"]) for task in records["tasks"] if task["pr"] is not None),
            *((pull["title"], pull) for pull in records["pulls"]),
        )
    }
    for number, (title, pull) in sorted(pulls.items()):
        if number not in adrs and pull["ready"] and pull["checks"] in _CHECKS_TEXT:
            need = f"Ready for review; {_CHECKS_TEXT[pull['checks']]}."
            add("pull_request", f"pr:{number}", title, need)

    open_decisions: set[int] = set()
    for dec in decisions:
        if dec["issue_state"] == "open":
            open_decisions.add(dec["issue"])
            add("decision", f"issue:{dec['issue']}", dec["title"], "Needs an answer.")
    for number, dec in sorted(adrs.items()):
        status = collected.pull_status[number]
        if status["state"] == "open":
            need = "Needs a decision on the proposal"
            if status["draft"]:
                need += " (still a draft)"
            elif status["checks"] in _CHECKS_TEXT:
                need += f"; ready for review; {_CHECKS_TEXT[status['checks']]}"
            add("adr", f"pr:{number}", dec["title"], f"{need}.")

    for ms in records["milestones"]:
        if ms["state"] == "open" and 0 < ms["tasks_total"] == ms["tasks_closed"]:
            need = "All tasks are closed; the gate is due or in triage."
            add("gate", f"issue:{ms['issue']}", ms["title"], need)
    for task in records["tasks"]:
        blockers = task["blocked_by"]
        if (
            task["state"] == "open"
            and blockers
            and open_decisions.issuperset(blockers)
            # An issue elsewhere can have the same number as a decision here.
            and task["issue"] not in collected.blocked_elsewhere
        ):
            handles = ", ".join(f"issue:{number}" for number in blockers)
            need = f"Waits only for a decision: {handles}."
            add("blocked_by_decision", f"issue:{task['issue']}", task["title"], need)
    return items


def build_digest_data(
    vault: Path, *, since: str | None = None, cache_dir: Path | None = None
) -> dict[str, Any]:
    """Return ``refinery.digest_data/1`` for every registered project with ``digest: true``.

    Records are complete, so an old item that still waits is listed; ``changed`` names what
    was updated at or after ``since``.
    """
    now = _utc_now()
    since_dt = (
        parse_utc(since, field="--since", exc_cls=CollectorInputError)
        if since is not None
        else default_since(vault, now)
    ).replace(microsecond=0)
    projects: list[dict[str, Any]] = []
    for entry in list_projects(vault):
        if not entry["digest"]:
            continue
        name, role = entry["name"], entry["role"]
        try:
            collected = collect_project(vault, name, cache_dir=cache_dir)
        except CollectorError as exc:
            raise CollectorError(f"project {name!r}: {exc}") from exc
        items = open_items(collected)
        projects.append(
            {
                "name": name,
                "role": role,
                "records": collected.records,
                "changed": {
                    section: [handle for handle, dt in times.items() if dt >= since_dt]
                    for section, times in collected.updates.items()
                },
                "needs_you": items if role == "maintainer" else [],
                "waiting_for_maintainer": items if role == "follower" else [],
            }
        )
    return {
        "schema": SCHEMA,
        "since": format_utc(since_dt),
        "collected": format_utc(now),
        # A quiet run writes no note: nothing changed and nothing needs the user.
        "quiet": not any(p["needs_you"] or any(p["changed"].values()) for p in projects),
        "projects": projects,
    }
