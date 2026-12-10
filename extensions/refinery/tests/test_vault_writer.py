"""Acceptance tests for tf-refinery note write (M2 A7, A8, A9, A10)."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import refinery.cli as refinery_cli
import refinery.vault as refinery_vault

from tests._helpers import tf_refinery_bin


def _run_note_write(
    vault: Path, state_dir: Path, rel_path: str, region: str, content_file: Path
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "REFINERY_VAULT": str(vault), "REFINERY_STATE_DIR": str(state_dir)}
    return subprocess.run(
        [tf_refinery_bin(), "note", "write", rel_path, "--region", region, str(content_file)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def _init_note(tmp_path: Path, body: str) -> tuple[Path, Path, Path, dict[str, Any]]:
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)
    v1 = tmp_path / "v1.md"
    v1.write_text(body, encoding="utf-8")
    proc = _run_note_write(vault, state_dir, "Digests/example.md", "summary", v1)
    assert proc.returncode == 0, f"initial write failed: {proc.stderr}"
    return vault, state_dir, vault / "Refinery" / "Digests" / "example.md", json.loads(proc.stdout)


def _snapshot_tree(root: Path) -> dict[str, bytes | str]:
    snapshot: dict[str, bytes | str] = {}
    for entry in sorted(root.rglob("*")):
        rel = entry.relative_to(root).as_posix()
        if entry.is_symlink():
            snapshot[rel] = f"symlink:{os.readlink(entry)}"
        elif entry.is_file():
            snapshot[rel] = entry.read_bytes()
    return snapshot


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_outside_refinery_exits_3(tmp_path: Path) -> None:
    """A7: note write exits 3 for paths outside Refinery/ and leaves the vault unchanged."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)
    outside_note = vault / "Outside.md"
    outside_note.write_text("User private note.\n", encoding="utf-8")
    (vault / "Refinery" / "escape.md").symlink_to("../Outside.md")

    content_file = tmp_path / "content.md"
    content_file.write_text("Generated text.\n", encoding="utf-8")
    before = _snapshot_tree(vault)

    for bad_path in ("../Outside.md", str(outside_note), "escape.md"):
        proc = _run_note_write(vault, state_dir, bad_path, "body", content_file)
        assert proc.returncode == 3, f"{bad_path}: expected exit 3, got {proc.returncode}"
        assert proc.stdout == ""
        assert proc.stderr.strip() != ""
        assert _snapshot_tree(vault) == before


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_preserves_outside_bytes(tmp_path: Path) -> None:
    """A8: every byte outside the target region's markers is preserved verbatim."""
    vault, state_dir, note_path, _ = _init_note(tmp_path, "First version.\n")
    v2 = tmp_path / "v2.md"
    v2.write_text("Second version.\n", encoding="utf-8")

    region_block = note_path.read_bytes().rstrip(b"\n")
    prefix = b"---\ntitle: Personal\n---\r\nMy note (\xc3\xa9)  \n\n"
    suffix = b"\n\nUser trailing notes   \r\n"
    note_path.write_bytes(prefix + region_block + suffix)

    second = _run_note_write(vault, state_dir, "Digests/example.md", "summary", v2)
    assert second.returncode == 0, f"second write failed: {second.stderr}"

    updated = note_path.read_bytes()
    assert updated[: len(prefix)] == prefix
    assert updated[-len(suffix) :] == suffix
    middle = updated[len(prefix) : len(updated) - len(suffix)]
    assert middle.startswith(b"<!-- refinery:begin summary v2 sha=")
    assert middle.endswith(b"<!-- refinery:end summary -->")
    assert b"Second version." in middle


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_edited_region_records_feedback(tmp_path: Path) -> None:
    """A9: user edits inside a region are recorded as feedback and report edited: true."""
    vault, state_dir, note_path, payload1 = _init_note(tmp_path, "Original generated text.\n")
    assert payload1["schema"] == "refinery.write/1"
    assert payload1["edited"] is False

    original = note_path.read_text(encoding="utf-8")
    assert "Original generated text." in original
    note_path.write_text(
        original.replace("Original generated text.", "User edited summary text."), encoding="utf-8"
    )
    v2 = tmp_path / "v2.md"
    v2.write_text("Refreshed generated text.\n", encoding="utf-8")
    second = _run_note_write(vault, state_dir, "Digests/example.md", "summary", v2)
    assert second.returncode == 0, f"second write failed: {second.stderr}"
    payload2 = json.loads(second.stdout)
    assert payload2["schema"] == "refinery.write/1"
    assert payload2["edited"] is True

    items = refinery_vault.load_feedback_items(state_dir)
    assert any(
        item.get("source") == "edit"
        and item.get("status") == "open"
        and "User edited summary text." in str(item.get("text", ""))
        and "Digests/example.md" in str(item.get("target", ""))
        for item in items
    )
    assert any(path.is_file() for path in state_dir.rglob("*"))
    refinery_files = [
        p.relative_to(vault / "Refinery").as_posix()
        for p in (vault / "Refinery").rglob("*")
        if p.is_file()
    ]
    assert refinery_files == ["Digests/example.md"]


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_concurrent_or_conflict_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A10: concurrent modification or conflict copy makes note write exit 1 without writing."""
    vault, state_dir, note_path, _ = _init_note(tmp_path, "Baseline content.\n")
    v2 = tmp_path / "v2.md"
    v2.write_text("Updated content.\n", encoding="utf-8")
    baseline = note_path.read_bytes()

    conflict_copy = note_path.parent / "example (conflicted copy 2026-12-10).md"
    conflict_copy.write_bytes(baseline)
    conflict_proc = _run_note_write(vault, state_dir, "Digests/example.md", "summary", v2)
    assert conflict_proc.returncode == 1
    assert conflict_proc.stderr.strip() != ""
    assert note_path.read_bytes() == baseline
    conflict_copy.unlink()

    concurrent_bytes = baseline + b"\nExternal concurrent edit.\n"
    fired = False

    def _mutate_before_commit(target: Path) -> None:
        nonlocal fired
        fired = True
        target.write_bytes(concurrent_bytes)

    real_write_note = refinery_vault.write_note

    def _wrapped_write_note(*args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["before_write"] = _mutate_before_commit
        return real_write_note(*args, **kwargs)

    monkeypatch.setenv("REFINERY_VAULT", str(vault))
    monkeypatch.setenv("REFINERY_STATE_DIR", str(state_dir))
    monkeypatch.setattr(refinery_cli, "write_note", _wrapped_write_note)

    exit_code = refinery_cli.main(
        ["note", "write", "Digests/example.md", "--region", "summary", str(v2)]
    )
    assert fired is True
    assert exit_code == 1
    assert note_path.read_bytes() == concurrent_bytes
