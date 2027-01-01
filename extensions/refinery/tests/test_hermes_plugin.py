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

COMMANDS = {"explain", "feedback", "refine", "apply-proposals", "refinery-schedule"}
PROBE = """
import json, os
os.environ["HERMES_HOME"] = os.environ["PROBE_HOME"]
from hermes_cli.plugins import get_plugin_manager
manager = get_plugin_manager()
manager.discover_and_load()
found = [p for p in manager.list_plugins() if p["source"] == "user"]
print("PROBE " + json.dumps({"plugins": found, "commands": sorted(manager._plugin_commands)}))
"""


def _discover(plugin_dir: Path, name: str, tmp_path: Path) -> dict[str, Any]:
    """Run Hermes's plugin discovery in a temporary home that holds only this plugin."""
    hermes = shutil.which("hermes")
    assert hermes is not None, "this test needs an installed Hermes"
    home, script = tmp_path / "home", tmp_path / "probe.py"
    shutil.copytree(plugin_dir, home / "plugins" / name)
    (home / "config.yaml").write_text(f"plugins:\n  enabled: [{name}]\n", "utf-8")
    script.write_text(PROBE, "utf-8")
    # Hermes finds its packages through its own home, so the probe changes the home
    # after the start and before any plugin is looked up.
    env = {k: v for k, v in os.environ.items() if k not in {"HERMES_HOME", "REFINERY_VAULT"}}
    proc = subprocess.run(
        [hermes, "--run-module", "code"],
        input=f"exec(open({str(script)!r}).read())\n",
        capture_output=True,
        text=True,
        env={**env, "PROBE_HOME": str(home)},
        cwd=tmp_path,
        timeout=60,
        check=False,
    )
    lines = [line for line in proc.stdout.splitlines() if "PROBE {" in line]
    assert len(lines) == 1, proc.stderr[-2000:]
    return json.loads(lines[0].split("PROBE ", 1)[1])


@pytest.mark.skip(reason="pending M3.T2")
@pytest.mark.milestone
def test_m3_plugin_loads_in_hermes(tmp_path: Path) -> None:
    """A11: Hermes discovers the plugin and registers its tools and commands."""
    found = _discover(HERMES_DIR, "refinery", tmp_path)
    assert len(found["plugins"]) == 1
    plugin = found["plugins"][0]
    assert plugin["enabled"] is True and plugin["error"] is None
    assert plugin["tools"] > 0 and plugin["hooks"] == 0
    assert set(found["commands"]) == COMMANDS
