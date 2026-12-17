"""Acceptance tests for tf-refinery note write (M2 A7, A8, A9, A10)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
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


def test_note_write_regions_strict_existing_sha256_and_feedback_fields(tmp_path: Path) -> None:
    """New/multi-region notes verify SHA-256 and exact feedback; missing regions exit 3."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    ref_dir = vault / "Refinery"
    (ref_dir / "Digests").mkdir(parents=True)

    # New note creation verifies SHA-256[:12] and handles missing trailing newline.
    r1 = refinery_vault.write_note(
        vault, "Digests/exact.md", "summary", "Alpha", state_dir=state_dir
    )
    expected_sha1 = hashlib.sha256(b"Alpha\n").hexdigest()[:12]
    assert r1 == {
        "schema": "refinery.write/1",
        "path": "Digests/exact.md",
        "region": "summary",
        "version": 1,
        "sha": expected_sha1,
        "created": True,
        "edited": False,
    }
    note = ref_dir / "Digests" / "exact.md"
    assert f"<!-- refinery:begin summary v1 sha={expected_sha1} -->\n" in note.read_text("utf-8")

    # Exact feedback item verification (id, target, kind, text, source, status).
    note.write_text(note.read_text("utf-8").replace("Alpha", "Hand edited"), encoding="utf-8")
    r2 = refinery_vault.write_note(vault, "Digests/exact.md", "summary", "", state_dir=state_dir)
    assert r2["version"] == 2 and r2["edited"] is True
    assert r2["sha"] == hashlib.sha256(b"").hexdigest()[:12]
    items = refinery_vault.load_feedback_items(state_dir)
    assert len(items) == 1
    item = items[0]
    assert item["id"].startswith("edit-") and len(item["id"]) == len("edit-") + 12
    assert item["target"] == "Refinery/Digests/exact.md#summary"
    assert item["kind"] == "style" and item["text"] == "Hand edited\n"
    assert item["source"] == "edit" and item["status"] == "open"

    # Empty body round-trips without triggering edited: true.
    r3 = refinery_vault.write_note(
        vault, "Digests/exact.md", "summary", "Gamma\n", state_dir=state_dir
    )
    assert r3["version"] == 3 and r3["edited"] is False

    # Multi-region note updates only the requested region and leaves outside bytes verbatim.
    multi = ref_dir / "Digests" / "multi.md"
    sha_a = hashlib.sha256(b"Body A\n").hexdigest()[:12]
    sha_b = hashlib.sha256(b"Body B\n").hexdigest()[:12]
    reg_a = f"<!-- refinery:begin summary v1 sha={sha_a} -->\nBody A\n<!-- refinery:end summary -->"
    reg_b = f"<!-- refinery:begin details v1 sha={sha_b} -->\nBody B\n<!-- refinery:end details -->"
    prefix_b = b"# Header\r\n"
    suffix_b = b"\nMiddle prose\r\n" + reg_b.encode() + b"\n"
    multi.write_bytes(prefix_b + reg_a.encode() + suffix_b)
    rm = refinery_vault.write_note(
        vault, "Digests/multi.md", "summary", "New A\n", state_dir=state_dir
    )
    assert rm["version"] == 2 and rm["edited"] is False
    updated = multi.read_bytes()
    assert updated[: len(prefix_b)] == prefix_b and updated[-len(suffix_b) :] == suffix_b
    new_sha_a = hashlib.sha256(b"New A\n").hexdigest()[:12]
    expected_mid = (
        f"<!-- refinery:begin summary v2 sha={new_sha_a} -->\nNew A\n<!-- refinery:end summary -->"
    ).encode()
    assert updated[len(prefix_b) : len(updated) - len(suffix_b)] == expected_mid

    # New files respect process umask; existing files preserve their mode.
    old_umask = os.umask(0o077)
    try:
        refinery_vault.write_note(
            vault, "Digests/private.md", "body", "Secret.\n", state_dir=state_dir
        )
    finally:
        os.umask(old_umask)
    priv = ref_dir / "Digests" / "private.md"
    assert (priv.stat().st_mode & 0o777) == 0o600
    os.chmod(priv, 0o640)
    refinery_vault.write_note(
        vault, "Digests/private.md", "body", "Secret 2.\n", state_dir=state_dir
    )
    assert (priv.stat().st_mode & 0o777) == 0o640

    # Existing note without the requested region (or non-.md target) exits 3 without modifying it.
    plain = ref_dir / "Digests" / "user.md"
    plain.write_bytes(b"# Personal note\nDo not touch.\n")
    manual_svg = ref_dir / "manual.svg"
    manual_svg.write_bytes(b"<svg/>\n")
    for rel, region in (
        ("Digests/user.md", "summary"),
        ("Digests/multi.md", "missing"),
        ("manual.svg", "summary"),
        ("notes.txt", "summary"),
    ):
        with pytest.raises(refinery_vault.VaultSafetyError):
            refinery_vault.write_note(vault, rel, region, "X\n", state_dir=state_dir)
    assert plain.read_bytes() == b"# Personal note\nDo not touch.\n"
    assert manual_svg.read_bytes() == b"<svg/>\n"


def test_note_write_safety_markers_state_dir_and_input_errors(tmp_path: Path) -> None:
    """Escaping paths, vault state dirs, crossed/long markers, and bad UTF-8 fail cleanly."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    ref_dir = vault / "Refinery"
    ref_dir.mkdir(parents=True)

    # Dangling symlink, loop, root, and trailing-slash escapes all exit 3 with vault unchanged.
    (ref_dir / "dangling.md").symlink_to("../NeverCreated.md")
    (ref_dir / "loop_a.md").symlink_to("loop_b.md")
    (ref_dir / "loop_b.md").symlink_to("loop_a.md")
    before = _snapshot(vault)
    for bad in ("dangling.md", "loop_a.md", ".", "sub/..", "../Private/", f"{vault}/"):
        with pytest.raises(refinery_vault.VaultSafetyError):
            refinery_vault.write_note(vault, bad, "body", "x\n", state_dir=state_dir)
    assert _snapshot(vault) == before

    # State dir inside the vault (direct, symlink, or case alias) exits 3 with vault unchanged.
    sym_state = tmp_path / "sym_state"
    sym_state.symlink_to(vault / "Private", target_is_directory=True)
    bad_states = [vault / "Private", ref_dir / ".state", sym_state]
    upper_vault = vault.parent / vault.name.upper()
    if upper_vault.exists() and os.path.samefile(upper_vault, vault):
        bad_states.append(upper_vault / "Private")
    for bad_state in bad_states:
        with pytest.raises(refinery_vault.VaultSafetyError):
            refinery_vault.write_note(vault, "a.md", "body", "x\n", state_dir=bad_state)
    assert _snapshot(vault) == before

    # Dangling lock symlinks pointing into the vault exit 3 without creating anything.
    lock_state = tmp_path / "lock_state"
    lock_state.mkdir()
    tlock_hash = hashlib.sha256(f"{ref_dir.resolve()}:lockcheck.md".encode()).hexdigest()[:16]
    (lock_state / f".target-{tlock_hash}.lock").symlink_to(vault / "Outside.txt")
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(vault, "lockcheck.md", "body", "x\n", state_dir=lock_state)
    clean_state = tmp_path / "clean_lock_state"
    refinery_vault.write_note(vault, "l2.md", "body", "x\n", state_dir=clean_state)
    l2 = ref_dir / "l2.md"
    l2.write_text(l2.read_text("utf-8").replace("x", "y"), encoding="utf-8")
    (clean_state / ".state.lock").unlink(missing_ok=True)
    (clean_state / ".state.lock").symlink_to(vault / "Outside.txt")
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(vault, "l2.md", "body", "z\n", state_dir=clean_state)
    assert not (vault / "Outside.txt").exists()
    l2.unlink()

    # Swapping state_dir to a symlink inside the vault during before_write exits 3.
    swap_state = tmp_path / "swap_state"
    swap_state.mkdir()

    def _swap_state(_target: Path) -> None:
        swap_state.rmdir()
        swap_state.symlink_to(vault / "Private", target_is_directory=True)

    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(
            vault, "swap.md", "body", "x\n", state_dir=swap_state, before_write=_swap_state
        )
    assert not (vault / "Private").exists()

    # Existing FIFO target exits 3 immediately without blocking.
    fifo_md = ref_dir / "pipe.md"
    os.mkfifo(fifo_md)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(vault, "pipe.md", "body", "x\n", state_dir=state_dir)
    fifo_md.unlink()

    # Vault whose Refinery/ itself is a symlink redirects outside Refinery/ -> exit 3.
    sym_vault = tmp_path / "sym_vault"
    (sym_vault / "Private").mkdir(parents=True)
    (sym_vault / "Refinery").symlink_to("Private", target_is_directory=True)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(sym_vault, "a.md", "body", "x\n", state_dir=state_dir)

    # Malformed, crossed, nested, duplicate, 4301-digit, and max-overflow markers -> exit 3.
    note = ref_dir / "broken.md"
    huge_v = "9" * 4301
    max_v = "9" * 18
    for bad_text in (
        "<!-- refinery:begin body v1 sha=0123456789ab -->\nOnly begin.\n",
        "Only end.\n<!-- refinery:end body -->\n",
        "<!-- refinery:begin body v1 sha=bad -->\nBad sha.\n<!-- refinery:end body -->\n",
        f"<!-- refinery:begin body v{huge_v} sha=0123456789ab -->\nX\n<!-- refinery:end body -->\n",
        f"<!-- refinery:begin body v{max_v} sha=0123456789ab -->\nX\n<!-- refinery:end body -->\n",
        (
            "<!-- refinery:begin body v1 sha=0123456789ab -->\n"
            "<!-- refinery:begin other v1 sha=0123456789ab -->\n"
            "<!-- refinery:end body -->\n<!-- refinery:end other -->\n"
        ),
        (
            "<!-- refinery:begin body v1 sha=0123456789ab -->\nA\n<!-- refinery:end body -->\n"
            "<!-- refinery:begin body v1 sha=0123456789ab -->\nB\n<!-- refinery:end body -->\n"
        ),
    ):
        note.write_text(bad_text, encoding="utf-8")
        with pytest.raises(refinery_vault.VaultSafetyError):
            refinery_vault.write_note(vault, "broken.md", "body", "new\n", state_dir=state_dir)
        assert note.read_text(encoding="utf-8") == bad_text

    # Non-UTF-8 bytes in an edited region refuse rewrite (exit 3) and leave note untouched.
    raw_bad = (
        b"<!-- refinery:begin body v1 sha=0123456789ab -->\n"
        b"Bad bytes \x80\xff\n"
        b"<!-- refinery:end body -->\n"
    )
    note.write_bytes(raw_bad)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(vault, "broken.md", "body", "new\n", state_dir=state_dir)
    assert note.read_bytes() == raw_bad
    assert refinery_vault.load_feedback_items(state_dir) == []

    # Invalid region names and byte-level marker injection (including Unicode tail) -> exit 2.
    with pytest.raises(refinery_vault.VaultInputError):
        refinery_vault.write_note(vault, "ok.md", "bad name", "x\n", state_dir=state_dir)
    for bad_content in ("a\n<!-- refinery:end body -->\n", "<!-- refinery:begin\u00e9\n"):
        with pytest.raises(refinery_vault.VaultInputError):
            refinery_vault.write_note(vault, "ok.md", "body", bad_content, state_dir=state_dir)


def test_note_write_concurrent_races_dir_swap_and_feedback_locking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent writes, dir swaps, mid-persistence edits, and parallel feedback are safe."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)

    # Legitimate sibling note mentioning "conflict" in its topic does NOT false-positive.
    (vault / "Refinery" / "example-conflict-resolution.md").write_text("Topic.\n", encoding="utf-8")
    refinery_vault.write_note(vault, "example.md", "summary", "V1.\n", state_dir=state_dir)

    # Syncthing and case-variant conflict copies trigger VaultConflictError.
    for cname in (
        "example.sync-conflict-20261215-090000-ABCDEFG.md",
        "Example (conflicted copy 2026-12-10).md",
    ):
        copy_path = vault / "Refinery" / cname
        copy_path.write_text("conflict", encoding="utf-8")
        with pytest.raises(refinery_vault.VaultConflictError):
            refinery_vault.write_note(vault, "example.md", "summary", "V2.\n", state_dir=state_dir)
        copy_path.unlink()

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

    # Directory swapped with escaping symlink during before_write exits 3 with outside untouched.
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    sub = vault / "Refinery" / "sub"
    refinery_vault.write_note(vault, "sub/doc.md", "summary", "Base.\n", state_dir=state_dir)

    def _swap_dir(target: Path) -> None:
        target.unlink()
        sub.rmdir()
        sub.symlink_to(outside_dir, target_is_directory=True)

    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(
            vault, "sub/doc.md", "summary", "Next.\n", state_dir=state_dir, before_write=_swap_dir
        )
    assert list(outside_dir.iterdir()) == []
    sub.unlink()

    # Edit occurring DURING feedback persistence is detected, rolls back feedback, and does not dup.
    note = vault / "Refinery" / "example.md"
    note.write_text(note.read_text("utf-8").replace("V1.", "Edit one."), encoding="utf-8")
    mid_edit = note.read_bytes() + b"\nEdit during persistence.\n"
    real_append = refinery_vault._append_feedback_item

    def _mutate_during_persist(sd: Path, item: dict[str, Any], **kw: Any) -> bool:
        added = real_append(sd, item, **kw)
        note.write_bytes(mid_edit)
        return added

    monkeypatch.setattr(refinery_vault, "_append_feedback_item", _mutate_during_persist)
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.write_note(vault, "example.md", "summary", "V2.\n", state_dir=state_dir)
    assert note.read_bytes() == mid_edit
    assert refinery_vault.load_feedback_items(state_dir) == []
    monkeypatch.undo()

    # Duplicate feedback append (e.g., retry after interrupted write) is idempotent by id.
    sample_fb = {
        "id": "edit-0123456789ab",
        "target": "Refinery/a.md#b",
        "kind": "style",
        "text": "T\n",
        "source": "edit",
        "status": "open",
    }
    assert refinery_vault._append_feedback_item(state_dir, sample_fb) is True
    assert refinery_vault._append_feedback_item(state_dir, sample_fb) is False
    assert len(refinery_vault.load_feedback_items(state_dir)) == 1

    # Moving parent directory outside Refinery/ during feedback persistence exits 3.
    moved_dir = tmp_path / "moved_outside"
    refinery_vault.write_note(vault, "movdir/doc.md", "summary", "Init.\n", state_dir=state_dir)
    mdoc = vault / "Refinery" / "movdir" / "doc.md"
    mdoc.write_text(mdoc.read_text("utf-8").replace("Init.", "Edited."), encoding="utf-8")
    mdoc_before = mdoc.read_bytes()

    def _move_during_persist(sd: Path, item: dict[str, Any], **kw: Any) -> bool:
        added = real_append(sd, item, **kw)
        (vault / "Refinery" / "movdir").rename(moved_dir)
        return added

    monkeypatch.setattr(refinery_vault, "_append_feedback_item", _move_during_persist)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.write_note(vault, "movdir/doc.md", "summary", "New.\n", state_dir=state_dir)
    assert (moved_dir / "doc.md").read_bytes() == mdoc_before
    monkeypatch.undo()

    # External atomic replacement during final read (inode swap) is detected as VaultConflictError.
    refinery_vault.write_note(vault, "swap_ino.md", "summary", "Ino1.\n", state_dir=state_dir)
    sino = vault / "Refinery" / "swap_ino.md"
    sino_bytes = sino.read_bytes()
    real_read_fd = refinery_vault._read_regular_file_fd
    calls = 0

    def _replace_during_final_read(pfd: int, fname: str) -> Any:
        nonlocal calls
        snap = real_read_fd(pfd, fname)
        if fname == "swap_ino.md":
            calls += 1
            if calls == 3:
                alt = sino.with_name("swap_ino.alt")
                alt.write_bytes(sino_bytes)
                os.replace(alt, sino)
        return snap

    monkeypatch.setattr(refinery_vault, "_read_regular_file_fd", _replace_during_final_read)
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.write_note(vault, "swap_ino.md", "summary", "Ino2.\n", state_dir=state_dir)
    assert sino.read_bytes() == sino_bytes
    monkeypatch.undo()

    # In-place edit (same inode) after final read is detected via size/mtime metadata (GR7).
    refinery_vault.write_note(vault, "inplace.md", "summary", "Inplace1.\n", state_dir=state_dir)
    ip_note = vault / "Refinery" / "inplace.md"
    ip_calls = 0

    def _inplace_after_final_read(pfd: int, fname: str) -> Any:
        nonlocal ip_calls
        snap = real_read_fd(pfd, fname)
        if fname == "inplace.md":
            ip_calls += 1
            if ip_calls == 3:
                with ip_note.open("ab") as fh:
                    fh.write(b"in-place edit\n")
        return snap

    monkeypatch.setattr(refinery_vault, "_read_regular_file_fd", _inplace_after_final_read)
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.write_note(
            vault, "inplace.md", "summary", "Inplace2.\n", state_dir=state_dir
        )
    assert ip_note.read_bytes().endswith(b"in-place edit\n")
    monkeypatch.undo()

    # Parallel edits to distinct notes sharing one state_dir preserve every feedback item.
    par_state = tmp_path / "par_state"
    for idx in range(6):
        refinery_vault.write_note(
            vault, f"p{idx}.md", "body", f"Orig {idx}.\n", state_dir=par_state
        )
        p = vault / "Refinery" / f"p{idx}.md"
        p.write_text(p.read_text("utf-8").replace(f"Orig {idx}.", f"User {idx}."), encoding="utf-8")

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(
                refinery_vault.write_note,
                vault,
                f"p{i}.md",
                "body",
                f"New {i}.\n",
                state_dir=par_state,
            )
            for i in range(6)
        ]
        assert all(f.result()["edited"] is True for f in futs)
    texts = {i["text"] for i in refinery_vault.load_feedback_items(par_state)}
    assert texts == {f"User {i}.\n" for i in range(6)}


def test_note_attach_svg_ownership_safety_and_races(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """note attach enforces .svg-only, Refinery/ containment, hash ownership, and race safety."""
    vault, state_dir = tmp_path / "vault", tmp_path / "state"
    (vault / "Refinery").mkdir(parents=True)
    svg1, svg2 = tmp_path / "v1.svg", tmp_path / "v2.svg"
    svg1.write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect width="10"/></svg>\n', "utf-8")
    svg2.write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle r="5"/></svg>\n', "utf-8")

    # Initial attach succeeds and matches independently computed SHA-256.
    p1 = _attach(vault, state_dir, "example/overview.svg", svg1)
    assert p1.returncode == 0, p1.stderr
    r1 = json.loads(p1.stdout)
    assert r1 == {
        "schema": "refinery.write/1",
        "path": "example/overview.svg",
        "region": None,
        "version": None,
        "sha": hashlib.sha256(svg1.read_bytes()).hexdigest(),
        "created": True,
        "edited": False,
    }
    target = vault / "Refinery" / "example" / "overview.svg"
    assert target.read_bytes() == svg1.read_bytes()
    assert [p.name for p in (vault / "Refinery").rglob("*") if p.is_file()] == ["overview.svg"]

    # Overwriting an owned attachment succeeds.
    p2 = _attach(vault, state_dir, "example/overview.svg", svg2)
    assert p2.returncode == 0, p2.stderr
    r2 = json.loads(p2.stdout)
    assert r2["created"] is False and r2["sha"] == hashlib.sha256(svg2.read_bytes()).hexdigest()
    assert target.read_bytes() == svg2.read_bytes()

    # Modifying the owned SVG externally causes exit 3 on next attach.
    target.write_text('<svg xmlns="http://www.w3.org/2000/svg"><text>Edited</text></svg>', "utf-8")
    modified = target.read_bytes()
    p3 = _attach(vault, state_dir, "example/overview.svg", svg1)
    assert p3.returncode == 3 and target.read_bytes() == modified

    # Pre-existing unowned SVG, non-.svg target, outside path, and in-vault state dir exit 3.
    manual = vault / "Refinery" / "manual.svg"
    manual.write_bytes(svg1.read_bytes())
    snap = _snapshot(vault)
    for bad_rel in ("manual.svg", "example/note.md", "example/img.png", "../escape.svg"):
        proc = _attach(vault, state_dir, bad_rel, svg2)
        assert proc.returncode == 3 and proc.stdout == "" and _snapshot(vault) == snap
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.attach_svg(vault, "example/a.svg", svg1, state_dir=vault / "Private")
    assert _snapshot(vault) == snap

    # Non-.svg, non-SVG XML, wrong namespace, UTF-16LE/encoding mismatch, and entities exit 2.
    bad_png = tmp_path / "img.png"
    bad_png.write_bytes(b"\x89PNG\r\n")
    bad_xml = tmp_path / "not_svg.svg"
    bad_xml.write_text("<html><body>nope</body></html>", encoding="utf-8")
    bad_ns = tmp_path / "wrong_ns.svg"
    bad_ns.write_text('<svg xmlns="urn:example"/>', encoding="utf-8")
    utf16_le = tmp_path / "utf16le.svg"
    utf16_le.write_bytes("<svg/>".encode("utf-16-le"))
    bad_enc = tmp_path / "bad_enc.svg"
    bad_enc.write_bytes(b'<?xml version="1.0" encoding="UTF-16"?><svg/>')
    xxe_svg = tmp_path / "xxe.svg"
    xxe_svg.write_text('<!DOCTYPE svg [<!ENTITY x "y">]><svg>&x;</svg>', encoding="utf-8")
    for bad_src in (tmp_path / "missing.svg", bad_png, bad_xml, bad_ns, utf16_le, bad_enc, xxe_svg):
        proc = _attach(vault, state_dir, "example/fresh.svg", bad_src)
        assert proc.returncode == 2 and proc.stdout == "" and _snapshot(vault) == snap

    # Existing FIFO target exits 3 immediately without hanging.
    fifo_svg = vault / "Refinery" / "example" / "fifo.svg"
    os.mkfifo(fifo_svg)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.attach_svg(vault, "example/fifo.svg", svg1, state_dir=state_dir)
    fifo_svg.unlink()

    # Malformed attachments.json fails BEFORE writing a new SVG (leaving no unowned file).
    bad_idx_state = tmp_path / "bad_idx_state"
    bad_idx_state.mkdir()
    (bad_idx_state / "attachments.json").write_text("{", encoding="utf-8")
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.attach_svg(vault, "example/never_written.svg", svg1, state_dir=bad_idx_state)
    assert not (vault / "Refinery" / "example" / "never_written.svg").exists()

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

    # Parallel attachments to distinct paths preserve all ownership records in attachments.json.
    par_state = tmp_path / "par_attach_state"
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [
            pool.submit(
                refinery_vault.attach_svg, vault, f"par/f{i}.svg", svg1, state_dir=par_state
            )
            for i in range(6)
        ]
        assert all(f.result()["created"] is True for f in futs)
    for i in range(6):
        res = refinery_vault.attach_svg(vault, f"par/f{i}.svg", svg2, state_dir=par_state)
        assert res["created"] is False

    # Ownership deleted or changed before target lock is caught under the lock (GR8/GA14).
    own_state = tmp_path / "own_state"
    refinery_vault.attach_svg(vault, "example/owned.svg", svg1, state_dir=own_state)
    owned_svg = vault / "Refinery" / "example" / "owned.svg"
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.attach_svg(
            vault,
            "example/owned.svg",
            svg2,
            state_dir=own_state,
            before_write=lambda _p: (own_state / "attachments.json").write_text("{}", "utf-8"),
        )
    assert owned_svg.read_bytes() == svg1.read_bytes()

    # Index-write failure before commit leaves vault SVG untouched; commit failure rolls back index.
    fail_state = tmp_path / "fail_state"
    refinery_vault.attach_svg(vault, "example/atomic.svg", svg1, state_dir=fail_state)
    atomic_svg = vault / "Refinery" / "example" / "atomic.svg"
    orig_index = (fail_state / "attachments.json").read_text("utf-8")

    def _boom_set(*_a: Any, **_kw: Any) -> bool:
        raise OSError("disk full")

    monkeypatch.setattr(refinery_vault, "_set_attachment_hash", _boom_set)
    with pytest.raises(OSError, match="disk full"):
        refinery_vault.attach_svg(vault, "example/atomic.svg", svg2, state_dir=fail_state)
    assert atomic_svg.read_bytes() == svg1.read_bytes()
    assert (fail_state / "attachments.json").read_text("utf-8") == orig_index
    monkeypatch.undo()

    # Concurrent edit during index write triggers conflict and rolls back attachments.json.
    real_set_hash = refinery_vault._set_attachment_hash
    raced_svg = b"<svg><!-- changed during index write --></svg>"

    def _mutate_during_set_hash(sd: Path, key: str, sha: str, **kw: Any) -> bool:
        ok = real_set_hash(sd, key, sha, **kw)
        atomic_svg.write_bytes(raced_svg)
        return ok

    monkeypatch.setattr(refinery_vault, "_set_attachment_hash", _mutate_during_set_hash)
    with pytest.raises(refinery_vault.VaultConflictError):
        refinery_vault.attach_svg(vault, "example/atomic.svg", svg2, state_dir=fail_state)
    assert atomic_svg.read_bytes() == raced_svg
    assert (fail_state / "attachments.json").read_text("utf-8") == orig_index
    monkeypatch.undo()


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


def test_feedback_scoped_by_vault_with_shared_default_state_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GR14: identical edits in two vaults sharing default state dir have distinct IDs and scope."""
    xdg = tmp_path / "shared_xdg"
    monkeypatch.delenv("REFINERY_STATE_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(xdg))

    vault_a, vault_b = tmp_path / "vault_a", tmp_path / "vault_b"
    for v in (vault_a, vault_b):
        (v / "Refinery").mkdir(parents=True)
        refinery_vault.write_note(v, "Digests/example.md", "summary", "Original.\n")
        note = v / "Refinery" / "Digests" / "example.md"
        note.write_text(note.read_text("utf-8").replace("Original.", "Same edit."), "utf-8")
        res = refinery_vault.write_note(v, "Digests/example.md", "summary", "Updated.\n")
        assert res["edited"] is True

    items_a = refinery_vault.load_feedback_items(vault=vault_a)
    items_b = refinery_vault.load_feedback_items(vault=vault_b)
    items_all = refinery_vault.load_feedback_items()

    assert len(items_a) == 1 and len(items_b) == 1 and len(items_all) == 2
    assert items_a[0]["id"] != items_b[0]["id"]
    expected_keys = {"id", "target", "kind", "text", "source", "status"}
    assert set(items_a[0]) == expected_keys and set(items_b[0]) == expected_keys
    assert items_a[0]["text"] == "Same edit.\n" and items_b[0]["text"] == "Same edit.\n"

    # A2-F13: case alias of the same vault directory resolves to the same vault key.
    upper_a = vault_a.parent / vault_a.name.upper()
    if upper_a.exists() and os.path.samefile(upper_a, vault_a):
        assert refinery_vault.load_feedback_items(vault=upper_a) == items_a

    # Raw vault filesystem paths must not leak into persisted feedback.jsonl (§3.8).
    raw_store = (xdg / "tetrafoundry-refinery" / "feedback.jsonl").read_text(encoding="utf-8")
    assert str(vault_a) not in raw_store and str(vault_b) not in raw_store

    # A-F14: load_feedback_items rejects a vault whose Refinery/ redirects via symlink.
    vault_redir = tmp_path / "vault_redir"
    vault_redir.mkdir()
    (vault_redir / "Refinery").symlink_to(vault_a / "Refinery", target_is_directory=True)
    with pytest.raises(refinery_vault.VaultSafetyError):
        refinery_vault.load_feedback_items(vault=vault_redir)

    # A-F15/F-F11: legitimate external symlinked state directory works for write and retrieval.
    real_ext = tmp_path / "real_ext_state"
    real_ext.mkdir()
    link_ext = tmp_path / "link_ext_state"
    link_ext.symlink_to(real_ext, target_is_directory=True)
    refinery_vault.write_note(vault_a, "Digests/ext.md", "summary", "Base.\n", state_dir=link_ext)
    ext_note = vault_a / "Refinery" / "Digests" / "ext.md"
    ext_note.write_text(ext_note.read_text("utf-8").replace("Base.", "Ext edit."), "utf-8")
    refinery_vault.write_note(vault_a, "Digests/ext.md", "summary", "Next.\n", state_dir=link_ext)
    ext_items = refinery_vault.load_feedback_items(link_ext, vault=vault_a)
    assert len(ext_items) == 1 and ext_items[0]["text"] == "Ext edit.\n"
    assert len(refinery_vault.load_feedback_items(link_ext)) == 1
