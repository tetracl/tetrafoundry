"""Scheduled jobs of one machine (design section 19)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from zoneinfo import available_timezones

from refinery.registry import RegistryError, load_deployment_for

SCHEMA = "refinery.jobs/1"

# What a host runs for each job: a skill, or a command that needs no model.
JOB_TARGETS: dict[str, dict[str, str | None]] = {
    "ingest": {"skill": None, "command": "tf-refinery runs ingest"},
    "digest": {"skill": "refinery-digest", "command": None},
    "atlas": {"skill": "refinery-atlas", "command": None},
    "mine": {"skill": "refinery-learn", "command": None},
}
_ANY_MACHINE_JOBS = frozenset({"ingest"})

_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_WEEKDAYS = "sun mon tue wed thu fri sat".split()
# Name, smallest value, largest value, and names for values, of each cron field.
_CRON_FIELDS: tuple[tuple[str, int, int, dict[str, int]], ...] = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, {name: i for i, name in enumerate(_MONTHS, start=1)}),
    ("day of week", 0, 7, {name: i for i, name in enumerate(_WEEKDAYS)}),
)
_CRON_ITEM_RE = re.compile(
    r"(?:\*|(?P<first>[0-9]{1,2}|[a-z]{3})(?:-(?P<last>[0-9]{1,2}|[a-z]{3}))?)"
    r"(?:/(?P<step>[0-9]{1,2}))?"
)


def _cron_item_ok(item: str, low: int, high: int, names: dict[str, int]) -> bool:
    m = _CRON_ITEM_RE.fullmatch(item.lower())
    if m is None:
        return False
    first, last, step = m.group("first", "last", "step")
    if step is not None and (int(step) == 0 or (first is not None and last is None)):
        return False
    if first is None:
        return True
    start, end = (int(v) if v.isdigit() else names.get(v, -1) for v in (first, last or first))
    return low <= start <= end <= high


def check_cron(expr: str, *, context: str) -> str:
    """Validate a five-field cron expression; return it with single spaces between fields."""
    problem = f"{context}: invalid cron expression {expr!r}"
    fields = expr.split()
    if len(fields) != len(_CRON_FIELDS):
        raise RegistryError(f"{problem} (expected {len(_CRON_FIELDS)} fields, got {len(fields)})")
    for field, (name, low, high, names) in zip(fields, _CRON_FIELDS, strict=True):
        if not all(_cron_item_ok(item, low, high, names) for item in field.split(",")):
            raise RegistryError(f"{problem} (field {name!r})")
    return " ".join(fields)


def load_jobs(vault: Path, machine: str | None = None) -> dict[str, Any]:
    """Return ``refinery.jobs/1``: the jobs of ``machine`` that have a schedule entry."""
    selected, deployment = load_deployment_for(vault, machine)
    label = "Refinery/Deployment.md"
    timezone: str | None = deployment["timezone"]
    if timezone is not None and timezone not in available_timezones():
        raise RegistryError(f"{label} 'timezone': unknown IANA time zone {timezone!r}")
    crons = {
        job: check_cron(expr, context=f"{label} 'schedule.{job}'")
        for job, expr in deployment["schedule"].items()
    }
    machines: dict[str, dict[str, Any]] = deployment["machines"]
    for job in JOB_TARGETS:
        listed = [name for name, cfg in machines.items() if job in cfg["jobs"]]
        if job not in _ANY_MACHINE_JOBS and len(listed) > 1:
            raise RegistryError(
                f"{label}: job {job!r} is listed on more than one machine: {', '.join(listed)}"
            )
    return {
        "schema": SCHEMA,
        "machine": selected,
        "timezone": timezone,
        "jobs": [
            {"job": job, "cron": crons[job], **target}
            for job, target in JOB_TARGETS.items()
            if job in machines[selected]["jobs"] and job in crons
        ],
    }
