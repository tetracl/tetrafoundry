"""Acceptance tests for tf-refinery jobs (M3 A1, A2)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from refinery.cli import main
from refinery.jobs import check_cron, load_jobs
from refinery.registry import RegistryError

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "jobs"
EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"
VALID = FIXTURES_DIR / "valid"


def _jobs(
    vault: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *args: str
) -> tuple[int, str, str]:
    monkeypatch.setenv("REFINERY_VAULT", str(vault))
    monkeypatch.delenv("REFINERY_MACHINE", raising=False)
    code = main(["jobs", *args])
    out, err = capsys.readouterr()
    return code, out, err


def test_m3_jobs_for_machine(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A1: jobs prints exactly the scheduled jobs of the machine."""
    expected = json.loads((FIXTURES_DIR / "valid.server.expected.json").read_text("utf-8"))
    code, out, err = _jobs(VALID, monkeypatch, capsys, "--machine", "server")
    assert (code, err) == (0, "")
    assert json.loads(out) == expected
    # atlas and mine are listed for the machine but have no schedule entry.
    assert {job["job"] for job in expected["jobs"]} == {"ingest", "digest"}


@pytest.mark.parametrize(
    ("fixture", "named"),
    [
        ("job_on_two_machines", "'digest'"),
        ("invalid_cron", "schedule.digest"),
        ("unknown_timezone", "Europe/Atlantis"),
        ("unknown_job", "'tidy'"),
        ("invalid_machine_name", "'My_Laptop'"),
    ],
)
def test_m3_jobs_invalid_exits_2(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    fixture: str,
    named: str,
) -> None:
    """A2: jobs exits 2 for each invalid deployment and names the entry."""
    vault = FIXTURES_DIR / "invalid" / fixture
    code, out, err = _jobs(vault, monkeypatch, capsys, "--machine", "server")
    assert (code, out) == (2, "")
    assert named in err


def test_jobs_machine_selection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _jobs(VALID, monkeypatch, capsys, "--machine", "laptop")
    assert code == 0 and [job["job"] for job in json.loads(out)["jobs"]] == ["ingest"]
    assert _jobs(VALID, monkeypatch, capsys)[0] == 2
    code, _, err = _jobs(VALID, monkeypatch, capsys, "--machine", "other")
    assert code == 2 and "'other'" in err


def test_jobs_without_schedule_and_example_deployment(tmp_path: Path) -> None:
    target = tmp_path / "Refinery" / "Deployment.md"
    target.parent.mkdir()
    target.write_text(
        "```yaml\naudience: everyone\nmachines:\n  laptop:\n    jobs: [digest]\n```\n", "utf-8"
    )
    assert load_jobs(tmp_path, "laptop") == {
        "schema": "refinery.jobs/1",
        "machine": "laptop",
        "timezone": None,
        "jobs": [],
    }
    shutil.copy2(EXAMPLES_DIR / "Deployment.md", target)
    assert [job["job"] for job in load_jobs(tmp_path, "server")["jobs"]] == ["ingest", "digest"]


@pytest.mark.parametrize(
    ("expr", "normal"),
    [
        ("* * * * *", "* * * * *"),
        ("  0   7 * *\t1-5 ", "0 7 * * 1-5"),
        ("0,30 6-18/2 1 jan,JUL mon-fri", "0,30 6-18/2 1 jan,JUL mon-fri"),
        ("*/15 0 31 12 7", "*/15 0 31 12 7"),
    ],
)
def test_check_cron_accepts(expr: str, normal: str) -> None:
    assert check_cron(expr, context="x") == normal


@pytest.mark.parametrize(
    "expr",
    [
        "",
        "0 7 * *",
        "0 7 * * * *",
        "@daily",
        "60 * * * *",
        "0 24 * * *",
        "0 0 0 * *",
        "0 0 * 13 *",
        "0 0 * * 8",
        "5-1 * * * *",
        "*/0 * * * *",
        "5/2 * * * *",
        "1,,2 * * * *",
        "-1 * * * *",
        "mon * * * *",
        "0 0 * * mon-xyz",
        "\u0661 * * * *",
        "0 0 1/2/3 * *",
    ],
)
def test_check_cron_rejects(expr: str) -> None:
    with pytest.raises(RegistryError, match="x: invalid cron expression"):
        check_cron(expr, context="x")
