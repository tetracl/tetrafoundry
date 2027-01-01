"""Keep the host's scheduled jobs equal to ``tf-refinery jobs`` (design section 19)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from .command import CommandError

PREFIX = "refinery-"
TOOLSET = "refinery"
_FIELDS = ("name", "schedule", "timezone", "skill", "command")
_PROMPT = "Do what the loaded skill says, once. Nobody is there to answer questions."
# Only Refinery's own tools, and none from MCP.
_TOOLSETS = [TOOLSET, "no_mcp"]
# A monitor can skip runs; the others give a run texts that are not Refinery's.
_EXTRAS = ("monitor_script", "monitor_url", "context_from", "continuity", "workdir")
_SCRIPT_HEAD = "#!/usr/bin/env bash\n# Written by /refinery-schedule.\n"


class Scheduler(Protocol):
    """The host's scheduled jobs; each has an ``id`` and the fields above."""

    def list(self) -> list[dict[str, Any]]: ...
    def create(self, fields: dict[str, Any]) -> None: ...
    def update(self, job_id: str, fields: dict[str, Any]) -> None: ...
    def remove(self, job_id: str) -> None: ...


def sync_jobs(wanted: dict[str, Any], scheduler: Scheduler) -> list[str]:
    """Create, update or remove the ``refinery-`` jobs; return what was done."""
    targets = {
        f"{PREFIX}{job['job']}": {
            "name": f"{PREFIX}{job['job']}",
            "schedule": job["cron"],
            "timezone": wanted["timezone"],
            "skill": job["skill"],
            "command": job["command"],
        }
        for job in wanted["jobs"]
    }
    done: list[str] = []
    seen: set[str] = set()
    for job in scheduler.list():
        name = job["name"]
        if not name.startswith(PREFIX):
            continue
        if name not in targets or name in seen:
            scheduler.remove(job["id"])
            done.append(f"removed {name}")
            continue
        seen.add(name)
        if any(job.get(field) != targets[name][field] for field in _FIELDS):
            scheduler.update(job["id"], targets[name])
            done.append(f"updated {name}")
    for name, fields in targets.items():
        if name not in seen:
            scheduler.create(fields)
            done.append(f"created {name}")
    return done


class HermesScheduler:
    """Hermes's scheduled jobs, through its own ``cronjob_manage`` tool."""

    def __init__(self, dispatch: Callable[[str, dict[str, Any]], Any], scripts: Path) -> None:
        self._dispatch = dispatch
        self._scripts = scripts
        self.running = True

    def _call(self, action: str, **args: Any) -> dict[str, Any]:
        raw = self._dispatch("cronjob_manage", {"action": action, **args})
        try:
            result = raw if isinstance(raw, dict) else json.loads(raw)
        except ValueError as exc:
            raise CommandError("the Hermes scheduler gave no readable answer") from exc
        if not result.get("success"):
            raise CommandError(f"the Hermes scheduler refused: {result.get('error')}")
        if result.get("gateway_running") is False:
            self.running = False
        return result

    @staticmethod
    def _script(command: str) -> str:
        return f"{_SCRIPT_HEAD}exec {command}\n"

    def _write_script(self, name: str, command: str) -> None:
        """Write a script, but never over a file that this command did not write."""
        path = self._scripts / name
        refused = CommandError(f"the script {name} in Hermes's folder is not Refinery's; move it")
        if path.is_symlink():
            raise refused
        try:
            self._scripts.mkdir(parents=True, exist_ok=True)
            if path.exists() and not path.read_text("utf-8", "replace").startswith(_SCRIPT_HEAD):
                raise refused
            path.write_text(self._script(command), "utf-8")
        except OSError as exc:
            raise CommandError(f"cannot write the script {name}: {type(exc).__name__}") from exc

    def _payload(self, fields: dict[str, Any]) -> dict[str, Any]:
        """Return the job settings for a skill, or for a command that needs no model."""
        if fields["command"] is None:
            return {
                "skills": [fields["skill"]],
                "prompt": _PROMPT,
                "script": "",
                "no_agent": False,
                "enabled_toolsets": _TOOLSETS,
            }
        # Hermes runs scripts only from its own folder.
        name = f"{fields['name']}.sh"
        self._write_script(name, fields["command"])
        return {"skills": [], "prompt": "", "script": name, "no_agent": True}

    def _target(self, job: dict[str, Any]) -> tuple[str | None, str | None]:
        """Return the skill or command a job runs; neither when it was set up differently."""
        if (
            not job.get("enabled", True)
            or job.get("deliver") != "local"
            or job.get("repeat") != "forever"
            or any(job.get(field) for field in _EXTRAS)
        ):
            return None, None
        if job.get("no_agent"):
            name = f"{job['name']}.sh"
            path = self._scripts / name
            own = path.is_file() and not path.is_symlink()
            if job.get("script") == name and not job.get("skills") and own:
                text = path.read_text("utf-8", errors="replace")
                command = text.rstrip("\n").rpartition("\nexec ")[2]
                if text == self._script(command):
                    return None, command
        elif (
            len(job.get("skills") or []) == 1
            and job.get("prompt_preview") == _PROMPT
            and not job.get("script")
            and job.get("enabled_toolsets") == _TOOLSETS
        ):
            return job["skills"][0], None
        return None, None

    def list(self) -> list[dict[str, Any]]:
        jobs = []
        for job in self._call("list", include_disabled=True)["jobs"]:
            skill, command = self._target(job)
            jobs.append(
                {
                    "id": job["job_id"],
                    "name": job["name"],
                    "schedule": job["schedule"],
                    "timezone": job.get("timezone"),
                    "skill": skill,
                    "command": command,
                }
            )
        return jobs

    def _settings(self, fields: dict[str, Any]) -> dict[str, Any]:
        return {
            "schedule": fields["schedule"],
            "timezone": fields["timezone"] or "",
            # The digest goes to the vault only, so no chat receives the run's last message.
            # Hermes does not list ``failure_deliver``, so it is set but cannot be compared.
            "deliver": "local",
            "failure_deliver": "",
            "repeat": "forever",
            "monitor": "",
            "context_from": "",
            "continuity": False,
            "workdir": "",
            **self._payload(fields),
        }

    def create(self, fields: dict[str, Any]) -> None:
        self._call("create", name=fields["name"], **self._settings(fields))

    def update(self, job_id: str, fields: dict[str, Any]) -> None:
        self._call("update", job_id=job_id, **self._settings(fields))
        # An update leaves a paused job paused.
        self._call("resume", job_id=job_id)

    def remove(self, job_id: str) -> None:
        self._call("remove", job_id=job_id)
