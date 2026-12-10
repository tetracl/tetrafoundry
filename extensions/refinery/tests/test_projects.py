"""Acceptance tests for tf-refinery projects (M2 A1, A2)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "projects"
INVALID_CASES = (
    ("duplicate_name", "twin-entry"),
    ("unknown_key", "extra-key"),
    ("malformed_repo", "bad-repo"),
    ("missing_role", "no-role"),
)


def _run(vault: Path, *args: str, home: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "REFINERY_MACHINE"}
    env["REFINERY_VAULT"] = str(vault)
    if home is not None:
        env["HOME"] = str(home)
    cmd = [tf_refinery_bin(), "projects", *args]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)


@pytest.mark.skip(reason="pending M2.T1")
def test_m2_projects_resolves_for_machine(tmp_path: Path) -> None:
    """A1: tf-refinery projects --machine laptop resolves paths for laptop."""
    vault, expected_path = FIXTURES_DIR / "valid", FIXTURES_DIR / "valid.laptop.expected.json"
    projects_md = (vault / "Refinery" / "Projects.md").read_text(encoding="utf-8")
    assert projects_md.index("server:") < projects_md.index("laptop:")

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    proc = _run(vault, "--machine", "laptop", home=fake_home)
    assert proc.returncode == 0 and proc.stderr == "", proc.stderr
    payload = json.loads(proc.stdout)
    home_json = json.dumps(str(fake_home))[1:-1]
    expected = json.loads(expected_path.read_text(encoding="utf-8").replace("__HOME__", home_json))
    assert payload["schema"] == "refinery.projects/1" and payload == expected


@pytest.mark.skip(reason="pending M2.T1")
def test_m2_projects_invalid_exits_2() -> None:
    """A2: tf-refinery projects exits 2 on invalid fixtures, missing machine, or unknown machine."""
    valid_vault = FIXTURES_DIR / "valid"
    valid_deploy = (valid_vault / "Refinery" / "Deployment.md").read_bytes()
    for case, entry_name in INVALID_CASES:
        vault = FIXTURES_DIR / "invalid" / case
        assert (vault / "Refinery" / "Deployment.md").read_bytes() == valid_deploy
        proc = _run(vault, "--machine", "laptop")
        assert proc.returncode == 2 and proc.stdout == "" and entry_name in proc.stderr.lower()

    for cli_args, token in (((), "machine"), (("--machine", "nosuch-machine"), "nosuch-machine")):
        proc = _run(valid_vault, *cli_args)
        assert proc.returncode == 2 and proc.stdout == "" and token in proc.stderr.lower()
