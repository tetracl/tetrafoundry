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


def _attach(vault: Path, state_dir: Path, rel: str, svg: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "REFINERY_VAULT": str(vault), "REFINERY_STATE_DIR": str(state_dir)}
    return subprocess.run(
        [tf_refinery_bin(), "note", "attach", rel, str(svg)],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


def test_note_write_multi_region_append_versions_and_empty_body(tmp_path: Path) -> None:
    """Writing into existing notes preserves bytes, isolates regions, and increments versions."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    note = vault / "Refinery" / "Digests" / "multi.md"
    note.parent.mkdir(parents=True)
    header = b"# Personal Header\r\nUntouched prose"
    note.write_bytes(header)

    r1 = refinery_vault.write_note(
        vault, "Digests/multi.md", "summary", "Alpha", state_dir=state_dir
    )
    assert r1["schema"] == "refinery.write/1" and r1["path"] == "Digests/multi.md"
    assert r1["region"] == "summary" and r1["version"] == 1 and len(r1["sha"]) == 12
    assert r1["created"] is False and r1["edited"] is False
    assert note.read_bytes().startswith(header + b"\n<!-- refinery:begin summary v1 ")

    r2 = refinery_vault.write_note(vault, "Digests/multi.md", "details", "", state_dir=state_dir)
    assert r2["region"] == "details" and r2["version"] == 1 and r2["edited"] is False
    r3 = refinery_vault.write_note(
        vault, "Digests/multi.md", "summary", "Beta\n", state_dir=state_dir
    )
    assert r3["version"] == 2 and r3["edited"] is False
    r4 = refinery_vault.write_note(
        vault, "Digests/multi.md", "details", "Detail body.\n", state_dir=state_dir
    )
    assert r4["version"] == 2 and r4["edited"] is False
    final = note.read_text(encoding="utf-8")
    assert "Beta\n" in final and "Detail body.\n" in final and "Alpha" not in final


def test_note_write_safety_markers_and_input_errors(tmp_path: Path) -> None:
    """Malformed markers, escaping symlinks, invalid regions, and marker injection fail cleanly."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    ref_dir = vault / "Refinery"
    ref_dir.mkdir(parents=True)

    # Dangling symlink escaping Refinery/ and symlink loop both exit 3.
    (ref_dir / "dangling.md").symlink_to("../NeverCreated.md")
    (ref_dir / "loop_a.md").symlink_to("loop_b.md")
    (ref_dir / "loop_b.md").symlink_to("loop_a.md")
    before = _snapshot(vault)
    for bad in ("dangling.md", "loop_a.md", ".", "sub/.."):
        with pytest.raises(refinery_vault.VaultSafetyError):
            refinery_vault.write_note(vault, bad, "body", "x\n", state_dir=state_dir)
    assert _snapshot(vault) == before

    # Vault whose Refinery/ itself is a symlink redirects outside Refinery/ -> exit 3.
    sym_vault = tmp_path / "sym_vault"
    (sym_vault / "Private").mkdir(parents=True)
    (sym_vault / "Refinery").symlink_to("Private", target_is_directory=True)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(sym_vault, "a.md", "body", "x\n", state_dir=state_dir)

    # Malformed / unmatched / duplicate markers in an existing note -> exit 3, file unchanged.
    note = ref_dir / "broken.md"
    for bad_text in (
        "<!-- refinery:begin body v1 sha=0123456789ab -->\nOnly begin.\n",
        "Only end.\n<!-- refinery:end body -->\n",
        "<!-- refinery:begin body v1 sha=bad -->\nBad sha.\n<!-- refinery:end body -->\n",
        (
            "<!-- refinery:begin body v1 sha=0123456789ab -->\nA\n<!-- refinery:end body -->\n"
            "<!-- refinery:begin body v1 sha=0123456789ab -->\nB\n<!-- refinery:end body -->\n"
        ),
    ):
        note.write_text(bad_text, encoding="utf-8")
        with pytest.raises(refinery_vault.VaultSafetyError):
            refinery_vault.write_note(vault, "broken.md", "body", "new\n", state_dir=state_dir)
        assert note.read_text(encoding="utf-8") == bad_text

    # Invalid region names and marker injection in content -> exit 2 (VaultInputError).
    with pytest.raises(refinery_vault.VaultInputError):
        refinery_vault.write_note(vault, "ok.md", "bad name", "x\n", state_dir=state_dir)
    with pytest.raises(refinery_vault.VaultInputError):
        refinery_vault.write_note(
            vault, "ok.md", "body", "a\n<!-- refinery:end body -->\n", state_dir=state_dir
        )


def test_note_write_concurrent_races_and_conflict_patterns(tmp_path: Path) -> None:
    """Concurrent create/delete/conflict-copy abort cleanly without recording bogus feedback."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)

    # Legitimate sibling note mentioning "conflict" in its topic does NOT false-positive.
    (vault / "Refinery" / "example-conflict-resolution.md").write_text("Topic.\n", encoding="utf-8")
    refinery_vault.write_note(vault, "example.md", "summary", "V1.\n", state_dir=state_dir)

    # Syncthing conflict copy triggers VaultConflictError.
    st_copy = vault / "Refinery" / "example.sync-conflict-20261215-090000-ABCDEFG.md"
    st_copy.write_text("conflict", encoding="utf-8")
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.write_note(vault, "example.md", "summary", "V2.\n", state_dir=state_dir)
    st_copy.unlink()

    # Concurrent creation of a brand-new note during before_write aborts without overwriting.
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.write_note(
            vault,
            "fresh.md",
            "summary",
            "Generated.\n",
            state_dir=state_dir,
            before_write=lambda p: p.write_text("User created first.\n", encoding="utf-8"),
        )
    assert (vault / "Refinery" / "fresh.md").read_text(encoding="utf-8") == "User created first.\n"

    # Edited region + concurrent modification during before_write does NOT persist feedback.
    note = vault / "Refinery" / "example.md"
    note.write_text(note.read_text(encoding="utf-8").replace("V1.", "User edit."), encoding="utf-8")
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.write_note(
            vault,
            "example.md",
            "summary",
            "V2.\n",
            state_dir=state_dir,
            before_write=lambda p: p.unlink(),
        )
    assert refinery_vault.load_feedback_items(state_dir) == []


def test_note_attach_svg_ownership_safety_and_races(tmp_path: Path) -> None:
    """note attach enforces .svg-only, Refinery/ containment, hash ownership, and race safety."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)
    svg1, svg2 = tmp_path / "v1.svg", tmp_path / "v2.svg"
    svg1.write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect width="10"/></svg>\n', "utf-8")
    svg2.write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>\n', "utf-8")

    # Initial attach succeeds and stores hash in state_dir, not in the vault.
    p1 = _attach(vault, state_dir, "example/overview.svg", svg1)
    assert p1.returncode == 0, p1.stderr
    r1 = json.loads(p1.stdout)
    assert r1["schema"] == "refinery.write/1" and r1["path"] == "example/overview.svg"
    assert r1["region"] is None and r1["version"] is None and len(r1["sha"]) == 64
    assert r1["created"] is True and r1["edited"] is False
    target = vault / "Refinery" / "example" / "overview.svg"
    assert target.read_bytes() == svg1.read_bytes()
    assert [p.name for p in (vault / "Refinery").rglob("*") if p.is_file()] == ["overview.svg"]

    # Overwriting an owned attachment succeeds.
    p2 = _attach(vault, state_dir, "example/overview.svg", svg2)
    assert p2.returncode == 0, p2.stderr
    r2 = json.loads(p2.stdout)
    assert r2["created"] is False and r2["sha"] != r1["sha"]
    assert target.read_bytes() == svg2.read_bytes()

    # Modifying the owned SVG externally causes exit 3 on next attach.
    target.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>Edited</text></svg>', "utf-8")
    modified = target.read_bytes()
    p3 = _attach(vault, state_dir, "example/overview.svg", svg1)
    assert p3.returncode == 3 and target.read_bytes() == modified

    # Pre-existing unowned SVG, non-.svg target, and outside-Refinery path all exit 3.
    manual = vault / "Refinery" / "manual.svg"
    manual.write_bytes(svg1.read_bytes())
    snap = _snapshot(vault)
    for bad_rel in ("manual.svg", "example/note.md", "example/img.png", "../escape.svg"):
        proc = _attach(vault, state_dir, bad_rel, svg2)
        assert proc.returncode == 3 and proc.stdout == "" and _snapshot(vault) == snap

    # Non-.svg source, non-SVG XML, and entity declarations exit 2.
    bad_png = tmp_path / "img.png"
    bad_png.write_bytes(b"\x89PNG\r\n")
    bad_xml = tmp_path / "not_svg.svg"
    bad_xml.write_text("<html><body>nope</body></html>", encoding="utf-8")
    xxe_svg = tmp_path / "xxe.svg"
    xxe_svg.write_text('<!DOCTYPE svg [<!ENTITY x "y">]><svg>&x;</svg>', encoding="utf-8")
    for bad_src in (tmp_path / "missing.svg", bad_png, bad_xml, xxe_svg):
        proc = _attach(vault, state_dir, "example/fresh.svg", bad_src)
        assert proc.returncode == 2 and proc.stdout == "" and _snapshot(vault) == snap

    # Concurrent modification during attach_svg raises VaultConflictError (exit 1).
    refinery_vault.attach_svg(vault, "example/race.svg", svg1, state_dir=state_dir)
    race_target = vault / "Refinery" / "example" / "race.svg"
    raced = b"<svg><!-- raced --></svg>"
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.attach_svg(
            vault,
            "example/race.svg",
            svg2,
            state_dir=state_dir,
            before_write=lambda p: p.write_bytes(raced),
        )
    assert race_target.read_bytes() == raced


def test_state_dir_xdg_fallback_and_missing_vault_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default state dir falls back to XDG_STATE_HOME, and missing REFINERY_VAULT exits 2."""
    xdg = tmp_path / "xdg"
    monkeypatch.delenv("REFINERY_STATE_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg))
    vault = tmp_path / "vault"
    (vault / "Refinery").mkdir(parents=True)
    refinery_vault.write_note(vault, "a.md", "body", "One.\n")
    note = vault / "Refinery" / "a.md"
    note.write_text(note.read_text(encoding="utf-8").replace("One.", "Edited."), encoding="utf-8")
    refinery_vault.write_note(vault, "a.md", "body", "Two.\n")
    assert (xdg / "tetrafoundry-refinery" / "feedback.jsonl").is_file()
    assert len(refinery_vault.load_feedback_items()) == 1

    content = tmp_path / "c.md"
    content.write_text("Hi.\n", encoding="utf-8")
    monkeypatch.delenv("REFINERY_VAULT", raising=False)
    assert refinery_cli.main(["note", "write", "a.md", "--region", "body", str(content)]) == 2
