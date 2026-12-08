"""Harness for headless coding-agent checks against a scratch kit fixture."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

AgentName = Literal["claude", "agy"]


@dataclass(frozen=True)
class AgentRunResult:
    """Outcome of a headless implement-task run on the scratch kit fixture."""

    agent: AgentName
    exit_code: int
    pr_body: str


def run_implement_task_fixture(agent: AgentName, work_dir: Path) -> AgentRunResult:
    """Create a scratch kit fixture repo, run the named agent, and capture its PR body."""
    raise NotImplementedError("run_implement_task_fixture is implemented in M1.T6")
