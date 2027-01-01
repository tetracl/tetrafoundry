"""Acceptance tests for tf-refinery digest data (M3 A5, A6, A7)."""

from __future__ import annotations

import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from refinery import digest
from refinery.claims import validate_records
from refinery.cli import main

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
DIGEST_DIR = FIXTURES_DIR / "digest"
CLOCK = datetime(2026, 12, 10, 7, 0, 0, tzinfo=UTC)
SINCE = "2026-12-09T00:00:00Z"


@pytest.fixture
def run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> Any:
    """Run ``digest data`` against the fake gh with the fixture clock."""
    fake_bin = FIXTURES_DIR / "collect_github" / "bin"
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(DIGEST_DIR / "gh"))
    monkeypatch.setenv("FAKE_GH_LOG", str(tmp_path / "gh.jsonl"))
    monkeypatch.setenv("REFINERY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("REFINERY_MACHINE", raising=False)
    monkeypatch.setattr(digest, "_utc_now", lambda: CLOCK)

    def _run(*args: str, vault: Path = DIGEST_DIR / "vault") -> dict[str, Any]:
        monkeypatch.setenv("REFINERY_VAULT", str(vault))
        code = main(["digest", "data", *args])
        out, err = capsys.readouterr()
        assert (code, err) == (0, "")
        return json.loads(out)

    return _run


def _by_name(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {project["name"]: project for project in data["projects"]}


def _expected_items() -> dict[str, list[dict[str, str]]]:
    return json.loads((DIGEST_DIR / "expected_items.json").read_text("utf-8"))


def test_m3_needs_you_items(run: Any) -> None:
    """A5: needs_you holds exactly the expected items, whatever --since is."""
    for since in (SINCE, "2026-12-10T06:00:00Z"):
        data = run("--since", since)
        assert data["schema"] == "refinery.digest_data/1"
        assert data["since"] == since and data["collected"] == "2026-12-10T07:00:00Z"
        project = _by_name(data)["example"]
        assert project["needs_you"] == _expected_items()["example"]
        assert {item["kind"] for item in project["needs_you"]} == {
            "pull_request",
            "decision",
            "adr",
            "gate",
            "blocked_by_decision",
        }


def test_m3_follower_items_wait_for_maintainer(run: Any) -> None:
    """A6: items of a followed project are never in needs_you."""
    projects = _by_name(run("--since", SINCE))
    upstream = projects["upstream"]
    assert upstream["role"] == "follower"
    assert upstream["needs_you"] == []
    assert upstream["waiting_for_maintainer"] == _expected_items()["upstream"]
    assert projects["example"]["waiting_for_maintainer"] == []


def _vault_with_digests(tmp_path: Path, notes: dict[str, str]) -> Path:
    vault = tmp_path / "vault"
    shutil.copytree(DIGEST_DIR / "quiet_vault", vault)
    folder = vault / "Refinery" / "Digests"
    folder.mkdir()
    for name, text in notes.items():
        (folder / name).write_text(text, encoding="utf-8")
    return vault


def _note(time: str) -> str:
    return f"# Digest\n\nText.\n\n## Provenance\n\n- {digest.DIGEST_TIME_LABEL} {time}\n"


def test_m3_since_default(run: Any, tmp_path: Path) -> None:
    """A7: --since defaults to the newest digest note, and to 24 hours without one."""
    vault = _vault_with_digests(
        tmp_path,
        {
            "2026-12-07 Digest.md": _note("2026-12-07T07:00:03Z"),
            "2026-12-08 Digest.md": _note("2026-12-08T07:00:05Z"),
            "Notes.md": _note("2026-12-09T09:09:09Z"),
        },
    )
    assert run(vault=vault)["since"] == "2026-12-08T07:00:05Z"
    assert run(vault=DIGEST_DIR / "quiet_vault")["since"] == "2026-12-09T07:00:00Z"


def test_since_default_skips_notes_without_a_usable_time(run: Any, tmp_path: Path) -> None:
    valid = _note("2026-12-06T07:00:00Z")
    vault = _vault_with_digests(
        tmp_path,
        {
            "2026-12-06 Digest.md": valid,
            "2026-12-07 Digest.md": "# Digest\n\nNo provenance.\n",
            "2026-12-08 Digest.md": _note("2026-13-08T07:00:00Z"),
            # Only the Provenance section counts, and a time in the future is ignored.
            "2026-12-09 Digest.md": f"{digest.DIGEST_TIME_LABEL} 2026-12-09T07:00:00Z\n",
            "2026-12-31 Digest.md": _note("2026-12-31T07:00:00Z"),
        },
    )
    assert run(vault=vault)["since"] == "2026-12-06T07:00:00Z"


def test_changed_lists_and_records(run: Any) -> None:
    """Changes are cut by --since; the records stay complete and valid."""
    projects = _by_name(run("--since", SINCE))
    assert list(projects) == ["example", "upstream"]  # digest: false is left out
    example = projects["example"]
    assert example["changed"] == {
        "milestones": [],
        "tasks": ["issue:2"],
        "pulls": ["pr:14", "pr:15", "pr:20"],
        "explorations": ["issue:9"],
        "decisions": ["issue:8"],
    }
    assert validate_records(example["records"])["project"] == "example"
    assert [task["issue"] for task in example["records"]["tasks"]] == [2, 4, 5, 6, 16]
    assert {p["number"] for p in example["records"]["pulls"] if p["bot"]} == {14, 15}


def test_quiet_flag(run: Any) -> None:
    assert run(vault=DIGEST_DIR / "quiet_vault")["quiet"] is True
    assert run("--since", SINCE)["quiet"] is False


def test_digest_data_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], run: Any
) -> None:
    monkeypatch.setenv("REFINERY_VAULT", str(DIGEST_DIR / "vault"))
    assert main(["digest", "data", "--since", "yesterday"]) == 2
    assert "--since" in capsys.readouterr().err
    monkeypatch.setenv("FAKE_GH_FIXTURES", str(tmp_path))
    assert main(["digest", "data"]) == 1
    assert "project 'example'" in capsys.readouterr().err
    monkeypatch.setenv("REFINERY_VAULT", str(tmp_path))
    assert main(["digest", "data"]) == 2
