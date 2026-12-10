"""Acceptance tests for tf-refinery projects (M2 A1, A2)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from tests._helpers import tf_refinery_bin

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "projects"
INVALID_CASES = ("duplicate_name", "unknown_key", "malformed_repo", "missing_role")


def _run_projects(
    vault: Path, *args: str, home: Path | None = None
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("REFINERY_MACHINE", None)
    env["REFINERY_VAULT"] = str(vault)
    if home is not None:
        env["HOME"] = str(home)
    return subprocess.run(
        [tf_refinery_bin(), "projects", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.mark.skip(reason="pending M2.T1")
def test_m2_projects_resolves_for_machine(tmp_path: Path) -> None:
    """A1: tf-refinery projects --machine laptop resolves paths for laptop."""
    vault = FIXTURES_DIR / "valid"
    expected_path = FIXTURES_DIR / "valid.laptop.expected.json"
    assert vault.is_dir(), f"missing fixture vault: {vault}"
    assert expected_path.is_file(), f"missing expected file: {expected_path}"

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    proc = _run_projects(vault, "--machine", "laptop", home=fake_home)
    assert proc.returncode == 0, f"exited {proc.returncode}: {proc.stderr}"
    assert proc.stderr == ""

    payload = json.loads(proc.stdout)
    expected_raw = expected_path.read_text(encoding="utf-8").replace(
        "__HOME__", json.dumps(str(fake_home))[1:-1]
    )
    assert payload["schema"] == "refinery.projects/1"
    assert payload == json.loads(expected_raw)


@pytest.mark.skip(reason="pending M2.T1")
def test_m2_projects_invalid_exits_2() -> None:
    """A2: tf-refinery projects exits 2 on invalid fixtures, missing machine, or unknown machine."""
    for case in INVALID_CASES:
        vault = FIXTURES_DIR / "invalid" / case
        assert vault.is_dir(), f"missing invalid fixture vault: {vault}"
        proc = _run_projects(vault, "--machine", "laptop")
        assert proc.returncode == 2, f"{case}: got {proc.returncode}: {proc.stderr}"
        assert proc.stdout == ""
        assert proc.stderr.strip() != ""

    valid_vault = FIXTURES_DIR / "valid"
    assert valid_vault.is_dir(), f"missing fixture vault: {valid_vault}"
    for label, cli_args in (
        ("missing_machine", ()),
        ("unknown_machine", ("--machine", "unregistered")),
    ):
        proc = _run_projects(valid_vault, *cli_args)
        assert proc.returncode == 2, f"{label}: got {proc.returncode}: {proc.stderr}"
        assert proc.stdout == ""
        assert proc.stderr.strip() != ""
