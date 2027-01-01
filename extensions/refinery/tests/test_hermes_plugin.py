"""Acceptance test for loading the plugin in Hermes (M3 A11)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from _hermes import HERMES_DIR

from tests._helpers import tf_refinery_bin

COMMANDS = {"explain", "feedback", "refine-note", "apply-proposals", "refinery-schedule"}
PROBE = """
import json, os
os.environ["HERMES_HOME"] = os.environ["PROBE_HOME"]
from hermes_cli.plugins import get_plugin_manager
manager = get_plugin_manager()
manager.discover_and_load()
found = [p for p in manager.list_plugins() if p["source"] == "user"]
print("PROBE " + json.dumps({"plugins": found, "commands": sorted(manager._plugin_commands)}))
"""
SCHEDULE_PROBE = """
import json, os
os.environ["HERMES_HOME"] = os.environ["PROBE_HOME"]
from cron.jobs import create_job, list_jobs, pause_job
from hermes_cli.plugins import get_plugin_manager
from tools.registry import discover_builtin_tools
from tools.skills_tool import skill_view
discover_builtin_tools()
manager = get_plugin_manager()
manager.discover_and_load()
for name in ("backup", "refinery-digest", "refinery-old"):
    create_job("as before", "0 1 * * *", name=name)
pause_job("refinery-digest")
fields = ("name", "schedule_display", "timezone", "skills", "script", "prompt", "deliver")
fields += ("enabled",)
runs = []
for _ in range(2):
    answer = manager._plugin_commands["refinery-schedule"]["handler"]("")
    jobs = [{key: job.get(key) for key in fields} for job in list_jobs(include_disabled=True)]
    runs.append({"answer": answer, "jobs": jobs})
skills = ("refinery", "refinery-digest", "refinery-distill")
runs.append({name: json.loads(skill_view(name))["success"] for name in skills})
runs.append([p["tools"] for p in manager.list_plugins() if p["source"] == "user"])
print("PROBE " + json.dumps(runs))
"""


def _probe(plugin_dir: Path, name: str, tmp_path: Path, probe: str, **env_extra: str) -> Any:
    """Run a probe in Hermes, in a temporary home that holds only this plugin."""
    hermes = shutil.which("hermes")
    assert hermes is not None, "this test needs an installed Hermes"
    home, script = tmp_path / "home", tmp_path / "probe.py"
    shutil.copytree(plugin_dir, home / "plugins" / name)
    (home / "config.yaml").write_text(
        f"plugins:\n  enabled: [{name}]\n"
        f"skills:\n  external_dirs: [{json.dumps(str(HERMES_DIR.parent / 'skills'))}]\n",
        "utf-8",
    )
    script.write_text(probe, "utf-8")
    # Hermes finds its packages through its own home, so the probe changes the home
    # after the start and before any plugin is looked up.
    env = {k: v for k, v in os.environ.items() if k not in {"HERMES_HOME", "REFINERY_VAULT"}}
    proc = subprocess.run(
        [hermes, "--run-module", "code"],
        input=f"exec(open({str(script)!r}).read())\n",
        capture_output=True,
        text=True,
        env={**env, "PROBE_HOME": str(home), **env_extra},
        cwd=tmp_path,
        timeout=60,
        check=False,
    )
    lines = [line for line in proc.stdout.splitlines() if "PROBE " in line]
    assert len(lines) == 1, proc.stdout[-2000:] + proc.stderr[-2000:]
    return json.loads(lines[0].split("PROBE ", 1)[1])


@pytest.mark.milestone
def test_m3_plugin_loads_in_hermes(tmp_path: Path) -> None:
    """A11: Hermes discovers the plugin and registers its tools and commands."""
    found = _probe(HERMES_DIR, "refinery", tmp_path, PROBE)
    assert len(found["plugins"]) == 1
    plugin = found["plugins"][0]
    assert plugin["enabled"] is True and plugin["error"] is None
    assert plugin["tools"] > 0 and plugin["hooks"] == 0
    assert set(found["commands"]) == COMMANDS


@pytest.mark.milestone
def test_schedule_command_in_hermes(tmp_path: Path) -> None:
    """/refinery-schedule works on Hermes's own scheduler, and a second run changes nothing."""
    valid = Path(__file__).resolve().parent / "fixtures" / "jobs" / "valid"
    path = os.pathsep.join([str(Path(tf_refinery_bin()).parent), os.environ.get("PATH", "")])
    first, second, skills, tools = _probe(
        HERMES_DIR,
        "refinery",
        tmp_path,
        SCHEDULE_PROBE,
        REFINERY_VAULT=str(valid),
        REFINERY_MACHINE="server",
        PATH=path,
    )
    jobs = {job.pop("name"): job for job in first["jobs"]}
    assert "refinery-old" not in jobs and jobs["backup"]["prompt"] == "as before"
    assert jobs["refinery-digest"]["skills"] == ["refinery-digest"]
    assert jobs["refinery-digest"]["deliver"] == "local" and jobs["refinery-digest"]["enabled"]
    assert list(skills.values()) == [True] * 3 and tools == [7]
    assert "gateway" in first["answer"]  # it does not run in a test
    wanted = json.loads((valid.parent / "valid.server.expected.json").read_text("utf-8"))
    assert {
        f"refinery-{job['job']}": (job["cron"], wanted["timezone"]) for job in wanted["jobs"]
    } == {
        name: (job["schedule_display"], job["timezone"])
        for name, job in jobs.items()
        if name.startswith("refinery-")
    }
    assert "nothing to change" in second["answer"]
    assert {job.pop("name"): job for job in second["jobs"]} == jobs
