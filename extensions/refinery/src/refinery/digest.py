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
    older one, which makes the period longer. If no note has a usable time, the 24 hours
    apply, and changes from before them are not listed.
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

    def add(kind: str, evidence: str, need: str) -> None:
        # A record of a decision or task carries one title for its issue and pull request.
        title = collected.titles[evidence]
        items.append({"kind": kind, "evidence": evidence, "title": title, "need": need})

    decisions = records["decisions"]
    # One proposal can answer several decision issues; it is one item.
    adrs = {dec["pr"]["number"] for dec in decisions if dec["pr"] is not None}
    for number, status in sorted(collected.pull_status.items()):
        if number not in adrs and status["ready"] and status["checks"] in _CHECKS_TEXT:
            need = f"Ready for review; {_CHECKS_TEXT[status['checks']]}."
            add("pull_request", f"pr:{number}", need)

    open_decisions: set[int] = set()
    for dec in decisions:
        if dec["issue_state"] == "open":
            open_decisions.add(dec["issue"])
            add("decision", f"issue:{dec['issue']}", "Needs an answer.")
    for number in sorted(adrs):
        status = collected.pull_status[number]
        if status["state"] == "open":
            need = "Needs a decision on the proposal"
            if status["draft"]:
                need += " (still a draft)"
            elif status["checks"] in _CHECKS_TEXT:
                need += f"; ready for review; {_CHECKS_TEXT[status['checks']]}"
            add("adr", f"pr:{number}", f"{need}.")

    for ms in records["milestones"]:
        if ms["state"] == "open" and 0 < ms["tasks_total"] == ms["tasks_closed"]:
            need = "All tasks are closed; the gate is due or in triage."
            add("gate", f"issue:{ms['issue']}", need)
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
            add("blocked_by_decision", f"issue:{task['issue']}", need)
    return items


def new_pull_requests(collected: Collected, since: datetime) -> list[dict[str, Any]]:
    """List the pull requests a digest describes, in order of their number.

    These were merged at or after ``since``, or are ready for review and changed since then, or
    their checks finished since then.
    """
    records = collected.records
    adrs = {dec["pr"]["number"]: dec["pr"] for dec in records["decisions"] if dec["pr"]}
    pulls = {pull["number"]: pull for pull in records["pulls"]}
    described = {task["pr"]["number"]: task["pr"] for task in records["tasks"] if task["pr"]}
    described |= adrs | pulls
    updated = {handle: dt for times in collected.updates.values() for handle, dt in times.items()}
    found: list[dict[str, Any]] = []
    for number, pull in sorted(described.items()):
        handle, status = f"pr:{number}", collected.pull_status[number]
        if status["merged_at"] is not None:
            if parse_utc(status["merged_at"], field=f"{handle}.merged_at") < since:
                continue
        elif not status["ready"] or status["checks"] not in _CHECKS_TEXT:
            continue
        elif max(updated[handle], collected.checks_done[number] or updated[handle]) < since:
            continue
        found.append(
            {
                "evidence": handle,
                "title": collected.titles[handle],
                "status": "merged" if status["merged_at"] is not None else "ready",
                "bot": number in pulls and pulls[number]["bot"],
                "adr": number in adrs,
                "summary": pull["summary"],
            }
        )
    return found


def build_digest_data(
    vault: Path, *, since: str | None = None, cache_dir: Path | None = None
) -> dict[str, Any]:
    """Return ``refinery.digest_data/1`` for every registered project with ``digest: true``.

    Records are complete, so an old item that still waits is listed; ``changed`` names what
    was updated at or after ``since``, and ``pull_requests`` what a digest describes.
    """
    now = _utc_now().replace(microsecond=0)
    since_dt = (
        parse_utc(since, field="--since", exc_cls=CollectorInputError)
        if since is not None
        else default_since(vault, now)
    )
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
                "pull_requests": new_pull_requests(collected, since_dt),
                "needs_you": items if role == "maintainer" else [],
                "waiting_for_maintainer": items if role == "follower" else [],
            }
        )
    return {
        "schema": SCHEMA,
        "since": since_dt.isoformat().replace("+00:00", "Z"),
        "collected": format_utc(now),
        # A quiet run writes no note: nothing changed and nothing needs the user.
        "quiet": not any(p["needs_you"] or any(p["changed"].values()) for p in projects),
        "projects": projects,
    }
