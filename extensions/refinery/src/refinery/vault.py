"""Safe vault writer for generated regions and SVG attachments."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCHEMA = "refinery.write/1"

_STATE_APP_DIR = "tetrafoundry-refinery"
_FEEDBACK_FILENAME = "feedback.jsonl"
_ATTACHMENTS_FILENAME = "attachments.json"

_REGION_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_CONTENT_MARKER_RE = re.compile(r"(?m)^<!-- refinery:(?:begin|end) ")
_ENTITY_DECL_RE = re.compile(r"<!ENTITY\b", re.IGNORECASE)

_CONFLICT_PATTERNS = (
    re.compile(r"^[\s._-]*\([^)]*\bconflict(?:ed)?\b[^)]*\)$", re.IGNORECASE),
    re.compile(r"^\.sync-conflict\b", re.IGNORECASE),
    re.compile(
        r"^[\s._-]+conflict(?:ed)?(?:[\s._-]+copy)?(?:[\s._-]*\d[\d._\s:-]*)?$",
        re.IGNORECASE,
    ),
    re.compile(r"^[\s._-]+\[[^\]]*\bconflict(?:ed)?\b[^\]]*\]$", re.IGNORECASE),
)


class VaultInputError(ValueError):
    """Raised when vault writer arguments or inputs are invalid (exit code 2)."""


class VaultSafetyError(Exception):
    """Raised when a write is refused for safety (exit code 3; not an OSError)."""


class VaultConflictError(RuntimeError):
    """Raised when a concurrent modification or conflict copy is detected (exit code 1)."""


def _resolve_state_dir(state_dir: Path | None = None) -> Path:
    if state_dir is not None:
        return Path(os.path.expanduser(str(state_dir)))
    raw = os.environ.get("REFINERY_STATE_DIR", "").strip()
    if raw:
        return Path(os.path.expanduser(raw))
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    if xdg:
        return Path(os.path.expanduser(xdg)) / _STATE_APP_DIR
    return Path.home() / ".local" / "state" / _STATE_APP_DIR


def _resolve_refinery_target(vault: Path, relative_path: str | Path) -> tuple[Path, Path, str]:
    """Resolve ``relative_path`` strictly inside ``<vault>/Refinery/``."""
    vault_path = Path(os.path.expanduser(str(vault)))
    if not vault_path.exists() or not vault_path.is_dir():
        raise VaultInputError("vault directory does not exist")
    try:
        vault_root = vault_path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise VaultSafetyError("vault path could not be resolved safely") from exc

    refinery_raw = vault_root / "Refinery"
    try:
        refinery_root = refinery_raw.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise VaultSafetyError("Refinery root could not be resolved safely") from exc
    if refinery_root != refinery_raw:
        raise VaultSafetyError("Refinery root must not redirect via symlink")
    if refinery_root.exists() and not refinery_root.is_dir():
        raise VaultSafetyError("Refinery path is not a directory")

    raw = str(relative_path)
    if not raw or not raw.strip() or "\x00" in raw:
        raise VaultInputError("relative path must be non-empty and contain no NUL bytes")
    if raw.endswith("/"):
        raise VaultInputError("relative path must name a file, not a directory")
    rel = Path(raw)
    if rel.is_absolute():
        raise VaultSafetyError("path must be relative to Refinery/")

    try:
        target = (refinery_root / rel).resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise VaultSafetyError("target path could not be resolved safely") from exc

    if target == refinery_root or not target.is_relative_to(refinery_root):
        raise VaultSafetyError("path resolves outside Refinery/")
    cur = target
    while cur != refinery_root:
        if cur.is_symlink():
            raise VaultSafetyError("symlink loop in target path")
        cur = cur.parent
    if target.exists() and target.is_dir():
        raise VaultSafetyError("target path is an existing directory")

    return refinery_root, target, target.relative_to(refinery_root).as_posix()


def _matches_conflict_suffix(rest: str) -> bool:
    return any(pattern.search(rest) for pattern in _CONFLICT_PATTERNS)


def _find_conflict_copies(target: Path) -> list[str]:
    parent = target.parent
    if not parent.exists() or not parent.is_dir():
        return []
    stem = target.stem
    suffix_lower = target.suffix.lower()
    conflicts: list[str] = []
    for entry in sorted(parent.iterdir(), key=lambda p: p.name):
        if entry.name == target.name or entry.is_dir():
            continue
        if (
            entry.suffix.lower() == suffix_lower
            and entry.stem.startswith(stem)
            and len(entry.stem) > len(stem)
            and _matches_conflict_suffix(entry.stem[len(stem) :])
        ):
            conflicts.append(entry.name)
            continue
        if (
            entry.name.startswith(target.name)
            and len(entry.name) > len(target.name)
            and _matches_conflict_suffix(entry.name[len(target.name) :])
        ):
            conflicts.append(entry.name)
    return conflicts


def _check_no_conflicts(target: Path) -> None:
    conflicts = _find_conflict_copies(target)
    if conflicts:
        raise VaultConflictError(f"conflict copy exists beside {target.name}: {conflicts[0]}")


def _recheck_before_write(
    vault: Path,
    relative_path: str | Path,
    target: Path,
    *,
    existed: bool,
    initial_bytes: bytes | None,
    label: str,
) -> None:
    _, re_target, _ = _resolve_refinery_target(vault, relative_path)
    if re_target != target:
        raise VaultConflictError(f"{label} path target changed between read and write")
    _check_no_conflicts(target)
    if existed:
        try:
            current_bytes = target.read_bytes()
        except FileNotFoundError as exc:
            raise VaultConflictError(f"{label} was removed between read and write") from exc
        if current_bytes != initial_bytes:
            raise VaultConflictError(f"{label} changed between read and write")
    elif target.exists() or target.is_symlink():
        raise VaultConflictError(f"{label} was created between read and write")


def _atomic_write_bytes(path: Path, data: bytes, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".refinery-tmp-", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _validate_region(region: str) -> None:
    if not isinstance(region, str) or not _REGION_RE.fullmatch(region):
        raise VaultInputError("region name must match [A-Za-z0-9._-]+")


def _prepare_region_body(content: str) -> tuple[bytes, str]:
    if not isinstance(content, str):
        raise VaultInputError("content must be a string")
    if _CONTENT_MARKER_RE.search(content):
        raise VaultInputError("content must not contain refinery region marker lines")
    raw_body = content.encode("utf-8")
    body_bytes = raw_body if (not raw_body or raw_body.endswith(b"\n")) else raw_body + b"\n"
    sha = hashlib.sha256(body_bytes).hexdigest()[:12]
    return body_bytes, sha


def _format_region_block(region: str, version: int, sha: str, body_bytes: bytes) -> bytes:
    header = f"<!-- refinery:begin {region} v{version} sha={sha} -->\n".encode("ascii")
    footer = f"<!-- refinery:end {region} -->".encode("ascii")
    return header + body_bytes + footer


def _locate_region(existing_bytes: bytes, region: str) -> tuple[int, int, int, str, bytes] | None:
    """Return ``(start, end, version, stored_sha, body_bytes)`` or ``None`` if absent."""
    region_b = region.encode("ascii")
    esc = re.escape(region_b)
    begin_re = re.compile(
        rb"(?m)^<!-- refinery:begin " + esc + rb" v([1-9][0-9]*) sha=([0-9a-f]{12}) -->(?=\r?\n|\Z)"
    )
    loose_begin_re = re.compile(rb"(?m)^<!-- refinery:begin " + esc + rb"(?:\s|-->)")
    end_re = re.compile(rb"(?m)^<!-- refinery:end " + esc + rb" -->(?=\r?\n|\Z)")
    loose_end_re = re.compile(rb"(?m)^<!-- refinery:end " + esc + rb"(?:\s|-->)")

    begins = list(begin_re.finditer(existing_bytes))
    loose_begins = list(loose_begin_re.finditer(existing_bytes))
    ends = list(end_re.finditer(existing_bytes))
    loose_ends = list(loose_end_re.finditer(existing_bytes))

    if len(loose_begins) != len(begins) or len(loose_ends) != len(ends):
        raise VaultSafetyError(f"malformed markers for region {region!r}")
    if not begins and not ends:
        return None
    if len(begins) != 1 or len(ends) != 1:
        raise VaultSafetyError(f"unmatched or duplicate markers for region {region!r}")

    b_match, e_match = begins[0], ends[0]
    after_begin = b_match.end()
    if after_begin >= e_match.start():
        raise VaultSafetyError(f"end marker precedes begin marker for region {region!r}")
    if existing_bytes[after_begin : after_begin + 2] == b"\r\n":
        body_start = after_begin + 2
    elif existing_bytes[after_begin : after_begin + 1] == b"\n":
        body_start = after_begin + 1
    else:
        raise VaultSafetyError(f"malformed begin marker line for region {region!r}")
    if body_start > e_match.start():
        raise VaultSafetyError(f"malformed markers for region {region!r}")

    version = int(b_match.group(1))
    stored_sha = b_match.group(2).decode("ascii")
    body_bytes = existing_bytes[body_start : e_match.start()]
    return b_match.start(), e_match.end(), version, stored_sha, body_bytes


def _append_feedback_item(state_dir: Path, item: dict[str, Any]) -> None:
    fb_path = state_dir / _FEEDBACK_FILENAME
    existing = fb_path.read_bytes() if fb_path.exists() else b""
    if existing and not existing.endswith(b"\n"):
        existing += b"\n"
    line = json.dumps(item, ensure_ascii=True, sort_keys=True).encode("utf-8") + b"\n"
    _atomic_write_bytes(fb_path, existing + line, mode=0o600)


def _load_attachments_index(state_dir: Path) -> dict[str, str]:
    idx_path = state_dir / _ATTACHMENTS_FILENAME
    if not idx_path.exists():
        return {}
    try:
        parsed = json.loads(idx_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VaultConflictError("attachment hash store could not be read") from exc
    if not isinstance(parsed, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()
    ):
        raise VaultConflictError("attachment hash store is malformed")
    return dict(parsed)


def _save_attachments_index(state_dir: Path, index: dict[str, str]) -> None:
    idx_path = state_dir / _ATTACHMENTS_FILENAME
    payload = (json.dumps(index, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode(
        "utf-8"
    )
    _atomic_write_bytes(idx_path, payload, mode=0o600)


def _validate_svg_source(svg_path: Path) -> tuple[bytes, str]:
    src = Path(os.path.expanduser(str(svg_path)))
    if not src.exists() or not src.is_file():
        raise VaultInputError(f"SVG source file does not exist: {src.name}")
    if src.suffix.lower() != ".svg":
        raise VaultInputError(f"attachment source must have .svg extension: {src.name}")
    try:
        svg_bytes = src.read_bytes()
    except OSError as exc:
        raise VaultInputError(f"cannot read SVG source file: {src.name}") from exc
    try:
        svg_text = svg_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise VaultInputError(f"SVG source file is not valid UTF-8: {src.name}") from exc
    if _ENTITY_DECL_RE.search(svg_text):
        raise VaultInputError("SVG source file must not contain XML entity declarations")
    try:
        root = ET.fromstring(svg_text)
    except ET.ParseError as exc:
        raise VaultInputError(f"SVG source file is not valid XML: {src.name}") from exc
    if root.tag != "svg" and not root.tag.endswith("}svg"):
        raise VaultInputError("SVG source file root element must be <svg>")
    return svg_bytes, hashlib.sha256(svg_bytes).hexdigest()


def write_note(
    vault: Path,
    relative_path: str | Path,
    region: str,
    content: str,
    *,
    state_dir: Path | None = None,
    before_write: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Write ``content`` into a region under ``<vault>/Refinery/``.

    ``state_dir`` defaults to ``REFINERY_STATE_DIR`` or XDG state dir. ``before_write`` runs once
    with the resolved note path after the initial read and before the pre-write re-read check.
    """
    _validate_region(region)
    body_bytes, new_sha = _prepare_region_body(content)
    _, target, rel_posix = _resolve_refinery_target(vault, relative_path)
    resolved_state = _resolve_state_dir(state_dir)

    _check_no_conflicts(target)

    existed = target.exists()
    initial_bytes: bytes | None = None
    initial_mode: int | None = None
    if existed:
        initial_mode = stat.S_IMODE(target.stat().st_mode)
        initial_bytes = target.read_bytes()

    edited = False
    feedback_item: dict[str, Any] | None = None
    if initial_bytes is None:
        version = 1
        new_bytes = _format_region_block(region, version, new_sha, body_bytes) + b"\n"
    else:
        found = _locate_region(initial_bytes, region)
        if found is None:
            version = 1
            block = _format_region_block(region, version, new_sha, body_bytes)
            if not initial_bytes:
                new_bytes = block + b"\n"
            elif initial_bytes.endswith(b"\n"):
                new_bytes = initial_bytes + block + b"\n"
            else:
                new_bytes = initial_bytes + b"\n" + block + b"\n"
        else:
            start, end, prev_version, stored_sha, old_body = found
            actual_sha = hashlib.sha256(old_body).hexdigest()[:12]
            if actual_sha != stored_sha:
                edited = True
                edited_text = old_body.decode("utf-8", errors="replace")
                digest_seed = (
                    f"{rel_posix}\0{region}\0v{prev_version}\0{stored_sha}\0"
                    f"{actual_sha}\0{edited_text}"
                ).encode()
                feedback_item = {
                    "id": f"edit-{hashlib.sha256(digest_seed).hexdigest()[:12]}",
                    "target": f"Refinery/{rel_posix}#{region}",
                    "kind": "style",
                    "text": edited_text,
                    "source": "edit",
                    "status": "open",
                }
            version = prev_version + 1
            block = _format_region_block(region, version, new_sha, body_bytes)
            new_bytes = initial_bytes[:start] + block + initial_bytes[end:]

    if before_write is not None:
        before_write(target)

    _recheck_before_write(
        vault, relative_path, target, existed=existed, initial_bytes=initial_bytes, label="note"
    )

    # Persist user edit as feedback before rewriting the region.
    if feedback_item is not None:
        _append_feedback_item(resolved_state, feedback_item)

    _atomic_write_bytes(target, new_bytes, mode=initial_mode if existed else 0o644)

    return {
        "schema": SCHEMA,
        "path": rel_posix,
        "region": region,
        "version": version,
        "sha": new_sha,
        "created": not existed,
        "edited": edited,
    }


def attach_svg(
    vault: Path,
    relative_path: str | Path,
    svg_path: Path,
    *,
    state_dir: Path | None = None,
    before_write: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Copy a validated ``.svg`` attachment into ``<vault>/Refinery/``."""
    refinery_root, target, rel_posix = _resolve_refinery_target(vault, relative_path)
    if target.suffix.lower() != ".svg":
        raise VaultSafetyError("note attach target must have .svg extension")

    svg_bytes, new_sha = _validate_svg_source(svg_path)
    resolved_state = _resolve_state_dir(state_dir)
    _check_no_conflicts(target)

    index = _load_attachments_index(resolved_state)
    vault_key = hashlib.sha256(str(refinery_root).encode("utf-8")).hexdigest()[:16]
    entry_key = f"{vault_key}:{rel_posix}"

    existed = target.exists()
    initial_bytes: bytes | None = None
    initial_mode: int | None = None
    if existed:
        initial_mode = stat.S_IMODE(target.stat().st_mode)
        initial_bytes = target.read_bytes()
        current_sha = hashlib.sha256(initial_bytes).hexdigest()
        stored_sha = index.get(entry_key)
        if stored_sha is None or current_sha != stored_sha:
            raise VaultSafetyError(f"refusing to overwrite unowned or modified file: {rel_posix}")

    if before_write is not None:
        before_write(target)

    _recheck_before_write(
        vault,
        relative_path,
        target,
        existed=existed,
        initial_bytes=initial_bytes,
        label="attachment",
    )

    resolved_state.mkdir(parents=True, exist_ok=True)
    _atomic_write_bytes(target, svg_bytes, mode=initial_mode if existed else 0o644)
    index[entry_key] = new_sha
    _save_attachments_index(resolved_state, index)

    return {
        "schema": SCHEMA,
        "path": rel_posix,
        "region": None,
        "version": None,
        "sha": new_sha,
        "created": not existed,
        "edited": False,
    }


def load_feedback_items(state_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load persisted edit-feedback items from the Refinery state directory."""
    resolved_state = _resolve_state_dir(state_dir)
    fb_path = resolved_state / _FEEDBACK_FILENAME
    if not fb_path.exists():
        return []
    items: list[dict[str, Any]] = []
    try:
        text = fb_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise VaultInputError("cannot read feedback store") from exc
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise VaultInputError(f"invalid JSON in feedback store line {lineno}") from exc
        if not isinstance(parsed, dict):
            raise VaultInputError(f"feedback store line {lineno} must be a JSON object")
        items.append(parsed)
    return items
