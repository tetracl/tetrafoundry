"""Milestone acceptance test for headless agent K1 summaries (M1 A10)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests._agent_harness import AgentName, run_implement_task_fixture
from tests._helpers import tf_refinery_bin


@pytest.mark.milestone
def test_m1_agent_implement_task_k1_summary(tmp_path: Path) -> None:
    """A10: Claude Code and Antigravity runs produce K1 summaries with no parse problems."""
    exe = tf_refinery_bin()
    for agent in ("claude", "agy"):
        name: AgentName = agent
        result = run_implement_task_fixture(name, tmp_path / name)
        assert result.exit_code == 0, f"{name} exited with {result.exit_code}"
        assert result.pr_body.strip(), f"{name} produced an empty PR description"

        proc = subprocess.run(
            [exe, "parse-summary", "-"],
            input=result.pr_body,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, (
            f"{name}: parse-summary exited {proc.returncode}: {proc.stderr}"
        )
        payload = json.loads(proc.stdout)
        assert payload["schema"] == "refinery.summary/1"
        assert payload["problems"] == [], f"{name}: unexpected problems: {payload['problems']}"
