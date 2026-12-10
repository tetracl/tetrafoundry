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


def _write(
    vault: Path, state_dir: Path, rel: str, region: str, content: Path
) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "REFINERY_VAULT": str(vault), "REFINERY_STATE_DIR": str(state_dir)}
    cmd = [tf_refinery_bin(), "note", "write", rel, "--region", region, str(content)]
    return subprocess.run(cmd, capture_output=True, text=True, env=env, check=False)


def _init_note(tmp_path: Path, b1: str, b2: str) -> tuple[Path, Path, Path, Path, dict[str, Any]]:
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)
    v1, v2 = tmp_path / "v1.md", tmp_path / "v2.md"
    v1.write_text(b1, encoding="utf-8")
    v2.write_text(b2, encoding="utf-8")
    proc = _write(vault, state_dir, "Digests/example.md", "summary", v1)
    assert proc.returncode == 0, proc.stderr
    note = vault / "Refinery" / "Digests" / "example.md"
    return vault, state_dir, note, v2, json.loads(proc.stdout)


def _snapshot(root: Path) -> dict[str, bytes | str]:
    out: dict[str, bytes | str] = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        out[rel] = (
            f"symlink:{os.readlink(p)}"
            if p.is_symlink()
            else ("dir" if p.is_dir() else p.read_bytes())
        )
    return out


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_outside_refinery_exits_3(tmp_path: Path) -> None:
    """A7: note write exits 3 for paths outside Refinery/ and leaves the vault unchanged."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)
    outside = vault / "Outside.md"
    outside.write_text("User private note.\n", encoding="utf-8")
    (vault / "Refinery" / "escape.md").symlink_to("../Outside.md")
    (vault / "Refinery" / "out").symlink_to("..", target_is_directory=True)
    content = tmp_path / "content.md"
    content.write_text("Generated text.\n", encoding="utf-8")
    before = _snapshot(vault)

    for bad in ("../Outside.md", "../NewDir/outside.md", str(outside), "escape.md", "out/new.md"):
        proc = _write(vault, state_dir, bad, "body", content)
        assert proc.returncode == 3 and proc.stdout == "" and proc.stderr.strip() != ""
        assert _snapshot(vault) == before


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_preserves_outside_bytes(tmp_path: Path) -> None:
    """A8: every byte outside the target region's markers is preserved verbatim."""
    vault, state_dir, note, v2, _ = _init_note(tmp_path, "First version.\n", "Second version.\n")
    prefix = b"---\ntitle: Personal\n---\r\nMy note (\xc3\xa9)  \n\n"
    suffix = b"\n\nUser trailing notes   \r\n"
    note.write_bytes(prefix + note.read_bytes().rstrip(b"\n") + suffix)

    second = _write(vault, state_dir, "Digests/example.md", "summary", v2)
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["edited"] is False
    assert refinery_vault.load_feedback_items(state_dir) == []
    updated = note.read_bytes()
    assert updated[: len(prefix)] == prefix and updated[-len(suffix) :] == suffix
    middle = updated[len(prefix) : len(updated) - len(suffix)]
    assert middle.startswith(b"<!-- refinery:begin summary v2 sha=")
    assert middle.endswith(b"<!-- refinery:end summary -->") and b"Second version." in middle


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_edited_region_records_feedback(tmp_path: Path) -> None:
    """A9: user edits inside a region are recorded as feedback and report edited: true."""
    vault, state_dir, note, v2, p1 = _init_note(tmp_path, "Original text.\n", "Refreshed text.\n")
    assert p1["schema"] == "refinery.write/1" and p1["edited"] is False
    original = note.read_text(encoding="utf-8")
    assert "Original text." in original
    note.write_text(original.replace("Original text.", "User edited text."), encoding="utf-8")

    second = _write(vault, state_dir, "Digests/example.md", "summary", v2)
    assert second.returncode == 0, second.stderr
    p2 = json.loads(second.stdout)
    assert p2["schema"] == "refinery.write/1" and p2["edited"] is True

    items = refinery_vault.load_feedback_items(state_dir)
    assert any(
        i.get("source") == "edit"
        and i.get("status") == "open"
        and "User edited text." in str(i.get("text", ""))
        and "Digests/example.md" in str(i.get("target", ""))
        for i in items
    )
    assert any(p.is_file() for p in state_dir.rglob("*"))
    assert [p.name for p in (vault / "Refinery").rglob("*") if p.is_file()] == ["example.md"]


@pytest.mark.skip(reason="pending M2.T5")
def test_m2_note_write_concurrent_or_conflict_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A10: concurrent modification or conflict copy makes note write exit 1 without writing."""
    vault, state_dir, note, v2, _ = _init_note(tmp_path, "Baseline.\n", "Updated.\n")
    baseline = note.read_bytes()

    conflict_copy = note.parent / "example (conflicted copy 2026-12-10).md"
    conflict_copy.write_bytes(baseline)
    proc = _write(vault, state_dir, "Digests/example.md", "summary", v2)
    assert proc.returncode == 1 and proc.stderr.strip() != "" and note.read_bytes() == baseline
    conflict_copy.unlink()

    concurrent, fired = baseline + b"\nExternal concurrent edit.\n", False

    def _mutate(target: Path) -> None:
        nonlocal fired
        fired = True
        target.write_bytes(concurrent)

    real_write = refinery_vault.write_note
    monkeypatch.setenv("REFINERY_VAULT", str(vault))
    monkeypatch.setenv("REFINERY_STATE_DIR", str(state_dir))

    def _wrapped(*a: Any, **kw: Any) -> dict[str, Any]:
        return real_write(*a, **{**kw, "before_write": _mutate})

    monkeypatch.setattr(refinery_cli, "write_note", _wrapped)
    rc = refinery_cli.main(["note", "write", "Digests/example.md", "--region", "summary", str(v2)])
    assert fired is True and rc == 1 and note.read_bytes() == concurrent
