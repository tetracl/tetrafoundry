"""Acceptance test for /refinery-schedule (M3 A3)."""

from __future__ import annotations

import copy
import itertools
from pathlib import Path
from typing import Any

import pytest
from _hermes import load_hermes_module
from refinery.jobs import load_jobs

VALID = Path(__file__).resolve().parent / "fixtures" / "jobs" / "valid"


class FakeScheduler:
    """The host's scheduled jobs: ``id``, ``name``, ``schedule``, ``timezone`` and the target."""

    def __init__(self, jobs: list[dict[str, Any]]) -> None:
        self.jobs = {job["id"]: job for job in jobs}
        self.calls: list[tuple[str, str]] = []
        self._ids = itertools.count(100)

    def list(self) -> list[dict[str, Any]]:
        return copy.deepcopy(list(self.jobs.values()))

    def create(self, fields: dict[str, Any]) -> None:
        job_id = str(next(self._ids))
        self.calls.append(("create", job_id))
        self.jobs[job_id] = {"id": job_id, **fields}

    def update(self, job_id: str, fields: dict[str, Any]) -> None:
        self.calls.append(("update", job_id))
        self.jobs[job_id].update(fields)

    def remove(self, job_id: str) -> None:
        self.calls.append(("remove", job_id))
        del self.jobs[job_id]


@pytest.mark.skip(reason="pending M3.T2")
def test_m3_schedule_is_idempotent_and_scoped() -> None:
    """A3: the host's refinery- jobs equal ``tf-refinery jobs``; others are never changed."""
    sync_jobs = load_hermes_module("schedule").sync_jobs
    foreign = [
        {"id": "1", "name": "backup", "schedule": "0 1 * * *", "timezone": "Europe/London"},
        {"id": "2", "name": "my-refinery-digest", "schedule": "0 2 * * *", "timezone": None},
    ]
    stale = [
        {"id": "3", "name": "refinery-digest", "schedule": "0 3 * * *", "timezone": None},
        {"id": "4", "name": "refinery-atlas", "schedule": "0 4 * * *", "timezone": None},
    ]
    scheduler = FakeScheduler(copy.deepcopy(foreign + stale))
    wanted = load_jobs(VALID, "server")

    sync_jobs(wanted, scheduler)
    after_first = scheduler.list()
    ours = [job for job in after_first if job["name"].startswith("refinery-")]
    fields = ("name", "schedule", "timezone", "skill", "command")
    # Lists, so that a duplicate name is found.
    assert sorted([job[field] for field in fields] for job in ours) == sorted(
        [f"refinery-{job['job']}", job["cron"], wanted["timezone"], job["skill"], job["command"]]
        for job in wanted["jobs"]
    )
    assert [job for job in after_first if job["id"] in {"1", "2"}] == foreign
    assert {operation for operation, _ in scheduler.calls} == {"create", "update", "remove"}
    # Not even a change that is undone again.
    assert not {"1", "2"} & {job_id for _, job_id in scheduler.calls}

    scheduler.calls.clear()
    sync_jobs(wanted, scheduler)
    assert scheduler.calls == [] and scheduler.list() == after_first
