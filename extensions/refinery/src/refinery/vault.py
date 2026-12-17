"""Safe vault writer for generated regions and SVG attachments."""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA = "refinery.write/1"

_STATE_APP_DIR = "tetrafoundry-refinery"
_FEEDBACK_FILENAME = "feedback.jsonl"
_ATTACHMENTS_FILENAME = "attachments.json"
_STATE_LOCK_FILENAME = ".state.lock"

_MAX_REGION_VERSION = 10**18 - 1

_REGION_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_ANY_MARKER_LINE_RE = re.compile(rb"(?m)^<!-- refinery:(?:begin|end)\b[^\r\n]*")
_STRICT_BEGIN_RE = re.compile(
    rb"^<!-- refinery:begin ([A-Za-z0-9._-]+) v([1-9][0-9]{0,17}) sha=([0-9a-f]{12}) -->$"
)
_STRICT_END_RE = re.compile(rb"^<!-- refinery:end ([A-Za-z0-9._-]+) -->$")

_ENTITY_DECL_RE = re.compile(r"<!ENTITY\b", re.IGNORECASE)
_XML_ENCODING_RE = re.compile(
    r"^\s*<\?xml\b[^>]*\bencoding\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE
)
_SVG_ROOT_TAGS = frozenset({"svg", "{http://www.w3.org/2000/svg}svg"})

_CONFLICT_PATTERNS = (
    re.compile(r"^[\s._-]*\([^)]*\bconflict(?:ed)?\b[^)]*\)$", re.IGNORECASE),
    re.compile(r"^\.sync-conflict\b", re.IGNORECASE),
    re.compile(
        r"^[\s._-]+conflict(?:ed)?(?:[\s._-]+copy)?(?:[\s._-]*\d[\d._\s:-]*)?$",
        re.IGNORECASE,
    ),
    re.compile(r"^[\s._-]+\[[^\]]*\bconflict(?:ed)?\b[^\]]*\]$", re.IGNORECASE),
)

_RegionSpan = tuple[int, int, int, str, bytes]
_FileMeta = tuple[int, int, int, int, int]
_FileSnapshot = tuple[bytes, int, _FileMeta]


def _stat_meta(st: os.stat_result) -> _FileMeta:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


class VaultInputError(ValueError):
    """Raised when vault writer arguments or inputs are invalid (exit code 2)."""


class VaultSafetyError(Exception):
    """Raised when a write is refused for safety (exit code 3; not an OSError)."""


class VaultConflictError(RuntimeError):
    """Raised when a concurrent modification or conflict copy is detected (exit code 1)."""


def _path_is_inside_vault(candidate: Path, vault_root: Path) -> bool:
    if candidate == vault_root or candidate.is_relative_to(vault_root):
        return True
    for ancestor in (candidate, *candidate.parents):
        try:
            if ancestor.exists() and os.path.samefile(ancestor, vault_root):
                return True
        except OSError:
            continue
    return False


def _resolve_state_dir(state_dir: Path | None = None, *, vault_root: Path | None = None) -> Path:
    if state_dir is not None:
        raw_path = Path(os.path.expanduser(str(state_dir)))
    else:
        raw = os.environ.get("REFINERY_STATE_DIR", "").strip()
        if raw:
            raw_path = Path(os.path.expanduser(raw))
        else:
            xdg = os.environ.get("XDG_STATE_HOME", "").strip()
            if xdg:
                raw_path = Path(os.path.expanduser(xdg)) / _STATE_APP_DIR
            else:
                raw_path = Path.home() / ".local" / "state" / _STATE_APP_DIR

    raw_abs = Path(os.path.abspath(str(raw_path)))
    try:
        resolved = raw_path.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise VaultSafetyError("state directory could not be resolved safely") from exc
    if resolved.is_symlink():
        raise VaultSafetyError("state directory contains a symlink loop")
    if vault_root is not None:
        for candidate in (raw_abs, resolved):
            if _path_is_inside_vault(candidate, vault_root):
                raise VaultSafetyError("state directory must be outside the vault")
    return resolved


def _open_state_dir_fd(
    state_dir: Path, *, vault_root: Path | None = None, create: bool = True
) -> int:
    """Open ``state_dir`` with ``O_NOFOLLOW`` and verify it remains outside ``vault_root``."""
    resolved = _resolve_state_dir(state_dir, vault_root=vault_root)
    if create:
        resolved.mkdir(parents=True, exist_ok=True)
    try:
        dir_fd = os.open(resolved, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise VaultSafetyError("state directory was replaced by a symlink") from exc
        raise
    if vault_root is not None:
        try:
            canon = resolved.resolve(strict=True)
            if _path_is_inside_vault(canon, vault_root):
                raise VaultSafetyError("state directory resolves inside the vault")
            verify_fd = os.open(canon, os.O_RDONLY | os.O_DIRECTORY)
            try:
                if not os.path.sameopenfile(dir_fd, verify_fd):
                    raise VaultSafetyError("state directory changed during validation")
            finally:
                os.close(verify_fd)
        except BaseException:
            os.close(dir_fd)
            raise
    return dir_fd


@contextmanager
def _file_lock(
    state_dir: Path,
    lock_name: str = _STATE_LOCK_FILENAME,
    *,
    vault_root: Path | None = None,
) -> Iterator[int]:
    """Acquire an exclusive flock inside an ``O_NOFOLLOW``-anchored state directory fd."""
    dir_fd = _open_state_dir_fd(state_dir, vault_root=vault_root, create=True)
    lock_fd: int | None = None
    try:
        create_flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        open_flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        for _ in range(4):
            try:
                lock_fd = os.open(lock_name, create_flags, 0o600, dir_fd=dir_fd)
                break
            except FileExistsError:
                try:
                    lock_fd = os.open(lock_name, open_flags, dir_fd=dir_fd)
                    break
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    if exc.errno in {errno.ELOOP, errno.ENXIO}:
                        raise VaultSafetyError(
                            "state lock file must not be a symlink or special file"
                        ) from exc
                    raise
            except OSError as exc:
                if exc.errno in {errno.ELOOP, errno.ENXIO}:
                    raise VaultSafetyError(
                        "state lock file must not be a symlink or special file"
                    ) from exc
                raise
        else:
            raise VaultConflictError("could not open state lock file cleanly")
        if not stat.S_ISREG(os.fstat(lock_fd).st_mode):
            raise VaultSafetyError("state lock file must be a regular file")
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        try:
            yield dir_fd
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
    finally:
        if lock_fd is not None:
            os.close(lock_fd)
        os.close(dir_fd)


def _canonical_dir_path(path: Path) -> Path:
    """Return the kernel-canonical on-disk directory path (resolving case aliases on macOS)."""
    resolved = path.resolve(strict=True)
    f_getpath = getattr(fcntl, "F_GETPATH", None)
    if f_getpath is not None:
        fd = os.open(resolved, os.O_RDONLY | os.O_DIRECTORY)
        try:
            raw = fcntl.fcntl(fd, f_getpath, b"\x00" * 1024).split(b"\x00", 1)[0]
            if raw:
                return Path(os.fsdecode(raw))
        finally:
            os.close(fd)
    return resolved


def _resolve_vault_and_refinery_root(vault: Path) -> tuple[Path, Path]:
    """Validate ``vault`` and verify ``<vault>/Refinery`` does not redirect via symlink."""
    vault_path = Path(os.path.expanduser(str(vault)))
    if not vault_path.exists() or not vault_path.is_dir():
        raise VaultInputError("vault directory does not exist")
    try:
        vault_root = _canonical_dir_path(vault_path)
    except (OSError, RuntimeError) as exc:
        raise VaultSafetyError("vault path could not be resolved safely") from exc

    refinery_raw = vault_root / "Refinery"
    try:
        refinery_root = refinery_raw.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise VaultSafetyError("Refinery root could not be resolved safely") from exc
    if refinery_root != refinery_raw:
        raise VaultSafetyError("Refinery root must not redirect via symlink")
    if refinery_root.exists():
        if not refinery_root.is_dir():
            raise VaultSafetyError("Refinery path is not a directory")
        try:
            refinery_root = _canonical_dir_path(refinery_root)
        except (OSError, RuntimeError) as exc:
            raise VaultSafetyError("Refinery root could not be resolved safely") from exc
        if refinery_root.parent != vault_root:
            raise VaultSafetyError("Refinery root must not redirect via symlink")
    return vault_root, refinery_root


def _resolve_refinery_target(
    vault: Path, relative_path: str | Path
) -> tuple[Path, Path, Path, str]:
    """Resolve ``relative_path`` strictly inside ``<vault>/Refinery/``."""
    vault_root, refinery_root = _resolve_vault_and_refinery_root(vault)

    raw = str(relative_path)
    if not raw or not raw.strip() or "\x00" in raw:
        raise VaultInputError("relative path must be non-empty and contain no NUL bytes")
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
    if raw.endswith("/"):
        raise VaultInputError("relative path must name a file, not a directory")
    if target.exists() and target.is_dir():
        raise VaultSafetyError("target path is an existing directory")

    return vault_root, refinery_root, target, target.relative_to(refinery_root).as_posix()


def _matches_conflict_suffix(rest: str) -> bool:
    return any(pattern.search(rest) for pattern in _CONFLICT_PATTERNS)


def _find_conflict_names(
    names: list[str], target_name: str, is_dir: Callable[[str], bool]
) -> list[str]:
    target_path = Path(target_name)
    stem_cf = target_path.stem.casefold()
    suffix_cf = target_path.suffix.casefold()
    target_cf = target_name.casefold()
    conflicts: list[str] = []
    for name in sorted(names):
        if name.casefold() == target_cf or is_dir(name):
            continue
        entry = Path(name)
        entry_stem_cf = entry.stem.casefold()
        if (
            entry.suffix.casefold() == suffix_cf
            and entry_stem_cf.startswith(stem_cf)
            and len(entry_stem_cf) > len(stem_cf)
            and _matches_conflict_suffix(entry.stem[len(target_path.stem) :])
        ):
            conflicts.append(name)
            continue
        if (
            name.casefold().startswith(target_cf)
            and len(name) > len(target_name)
            and _matches_conflict_suffix(name[len(target_name) :])
        ):
            conflicts.append(name)
    return conflicts


def _check_no_conflicts_path(target: Path) -> None:
    parent = target.parent
    if not parent.exists() or not parent.is_dir():
        return
    names = [p.name for p in parent.iterdir()]
    conflicts = _find_conflict_names(names, target.name, lambda n: (parent / n).is_dir())
    if conflicts:
        raise VaultConflictError(f"conflict copy exists beside {target.name}: {conflicts[0]}")


def _check_no_conflicts_fd(parent_fd: int, target_name: str) -> None:
    def _is_dir(name: str) -> bool:
        try:
            st = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return False
        return stat.S_ISDIR(st.st_mode)

    conflicts = _find_conflict_names(os.listdir(parent_fd), target_name, _is_dir)
    if conflicts:
        raise VaultConflictError(f"conflict copy exists beside {target_name}: {conflicts[0]}")


def _open_dir_component(parent_fd: int, name: str, *, create: bool) -> int | None:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        if not create:
            return None
        try:
            os.mkdir(name, 0o755, dir_fd=parent_fd)
        except FileExistsError:
            pass
        try:
            return os.open(name, flags, dir_fd=parent_fd)
        except OSError as exc:
            if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise VaultSafetyError(f"path component {name!r} is not a real directory") from exc
            raise
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENOTDIR}:
            raise VaultSafetyError(f"path component {name!r} is not a real directory") from exc
        raise


def _open_refinery_parent_fd(vault_root: Path, rel_posix: str, *, create: bool) -> int | None:
    """Open ``target.parent`` strictly inside ``<vault>/Refinery/`` with ``O_NOFOLLOW``."""
    parts = ("Refinery", *Path(rel_posix).parent.parts)
    cur_fd = os.open(vault_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in parts:
            next_fd = _open_dir_component(cur_fd, part, create=create)
            os.close(cur_fd)
            if next_fd is None:
                return None
            cur_fd = next_fd
        return cur_fd
    except BaseException:
        try:
            os.close(cur_fd)
        except OSError:
            pass
        raise


def _read_regular_file_fd(parent_fd: int, filename: str) -> _FileSnapshot | None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(filename, flags, dir_fd=parent_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        if exc.errno in {errno.ELOOP, errno.ENXIO}:
            raise VaultSafetyError("target path is a symlink or special file") from exc
        raise
    try:
        st_before = os.fstat(fd)
        if not stat.S_ISREG(st_before.st_mode):
            raise VaultSafetyError("target path is not a regular file")
        chunks: list[bytes] = []
        while chunk := os.read(fd, 65536):
            chunks.append(chunk)
        st_after = os.fstat(fd)
        meta_after = _stat_meta(st_after)
        if meta_after != _stat_meta(st_before):
            raise VaultConflictError("target changed during read")
        return b"".join(chunks), stat.S_IMODE(st_after.st_mode), meta_after
    finally:
        os.close(fd)


def _stage_temp_file_fd(parent_fd: int, data: bytes, *, mode: int | None) -> str:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    open_mode = 0o666 if mode is None else mode
    for _ in range(32):
        tmp_name = f".refinery-tmp-{secrets.token_hex(8)}"
        try:
            fd = os.open(tmp_name, flags, open_mode, dir_fd=parent_fd)
            break
        except FileExistsError:
            continue
    else:
        raise VaultConflictError("could not allocate unique temporary file")
    try:
        if mode is not None:
            os.fchmod(fd, mode)
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        try:
            os.unlink(tmp_name, dir_fd=parent_fd)
        except OSError:
            pass
        raise
    os.close(fd)
    return tmp_name


def _verify_parent_still_in_refinery(vault_root: Path, rel_posix: str, parent_fd: int) -> None:
    check_fd = _open_refinery_parent_fd(vault_root, rel_posix, create=False)
    if check_fd is None:
        raise VaultSafetyError("target parent directory moved or vanished outside Refinery/")
    try:
        if not os.path.sameopenfile(parent_fd, check_fd):
            raise VaultSafetyError("target parent directory moved or changed before commit")
    finally:
        os.close(check_fd)


def _commit_staged_file(
    vault_root: Path,
    rel_posix: str,
    target_name: str,
    data: bytes,
    *,
    existed: bool,
    initial_bytes: bytes | None,
    mode: int | None,
    label: str,
    before_commit: Callable[[], bool] | None = None,
    rollback_commit: Callable[[], None] | None = None,
) -> None:
    """Stage ``data`` inside an ``O_NOFOLLOW``-anchored ``dir_fd``, revalidate, and commit."""
    parent_fd = _open_refinery_parent_fd(vault_root, rel_posix, create=True)
    assert parent_fd is not None
    tmp_name: str | None = None
    persisted = False
    try:
        tmp_name = _stage_temp_file_fd(parent_fd, data, mode=mode)
        if before_commit is not None:
            persisted = before_commit()

        # Final revalidation immediately before atomic commit.
        _verify_parent_still_in_refinery(vault_root, rel_posix, parent_fd)
        _check_no_conflicts_fd(parent_fd, target_name)
        if existed:
            current = _read_regular_file_fd(parent_fd, target_name)
            if current is None:
                raise VaultConflictError(f"{label} was removed between read and write")
            current_bytes, _, read_meta = current
            if current_bytes != initial_bytes:
                raise VaultConflictError(f"{label} changed between read and write")
            try:
                dir_st = os.stat(target_name, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError as exc:
                raise VaultConflictError(f"{label} was removed during final read") from exc
            if not stat.S_ISREG(dir_st.st_mode):
                raise VaultSafetyError("target path is not a regular file")
            if _stat_meta(dir_st) != read_meta:
                raise VaultConflictError(f"{label} was modified or replaced during final read")
            os.rename(tmp_name, target_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            tmp_name = None
        else:
            try:
                os.link(tmp_name, target_name, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
            except FileExistsError as exc:
                raise VaultConflictError(f"{label} was created between read and write") from exc
            os.unlink(tmp_name, dir_fd=parent_fd)
            tmp_name = None
    except BaseException:
        if persisted and rollback_commit is not None:
            try:
                rollback_commit()
            except OSError:
                pass
        raise
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name, dir_fd=parent_fd)
            except OSError:
                pass
        os.close(parent_fd)


def _atomic_write_state_bytes_fd(dir_fd: int, filename: str, data: bytes) -> None:
    try:
        st = os.stat(filename, dir_fd=dir_fd, follow_symlinks=False)
    except FileNotFoundError:
        st = None
    if st is not None and not stat.S_ISREG(st.st_mode):
        raise VaultSafetyError(f"state file {filename!r} is not a regular file")
    tmp_name = _stage_temp_file_fd(dir_fd, data, mode=0o600)
    try:
        os.rename(tmp_name, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    except BaseException:
        try:
            os.unlink(tmp_name, dir_fd=dir_fd)
        except OSError:
            pass
        raise


def _validate_region(region: str) -> None:
    if not isinstance(region, str) or not _REGION_RE.fullmatch(region):
        raise VaultInputError("region name must match [A-Za-z0-9._-]+")


def _prepare_region_body(content: str) -> tuple[bytes, str]:
    if not isinstance(content, str):
        raise VaultInputError("content must be a string")
    raw_body = content.encode("utf-8")
    if _ANY_MARKER_LINE_RE.search(raw_body):
        raise VaultInputError("content must not contain refinery region marker lines")
    body_bytes = raw_body if (not raw_body or raw_body.endswith(b"\n")) else raw_body + b"\n"
    sha = hashlib.sha256(body_bytes).hexdigest()[:12]
    return body_bytes, sha


def _format_region_block(region: str, version: int, sha: str, body_bytes: bytes) -> bytes:
    header = f"<!-- refinery:begin {region} v{version} sha={sha} -->\n".encode("ascii")
    footer = f"<!-- refinery:end {region} -->".encode("ascii")
    return header + body_bytes + footer


def _parse_note_regions(existing_bytes: bytes) -> dict[str, _RegionSpan]:
    """Validate all Refinery region markers across ``existing_bytes`` and return their spans."""
    regions: dict[str, _RegionSpan] = {}
    active: tuple[str, int, int, int, str] | None = None

    for match in _ANY_MARKER_LINE_RE.finditer(existing_bytes):
        line = match.group(0)
        begin_m = _STRICT_BEGIN_RE.fullmatch(line)
        if begin_m is not None:
            if active is not None:
                raise VaultSafetyError("overlapping or nested refinery region markers")
            name = begin_m.group(1).decode("ascii")
            if name in regions:
                raise VaultSafetyError(f"duplicate markers for region {name!r}")
            after = match.end()
            if existing_bytes[after : after + 2] == b"\r\n":
                body_start = after + 2
            elif existing_bytes[after : after + 1] == b"\n":
                body_start = after + 1
            else:
                raise VaultSafetyError(f"unclosed begin marker for region {name!r}")
            active = (
                name,
                match.start(),
                body_start,
                int(begin_m.group(2)),
                begin_m.group(3).decode("ascii"),
            )
            continue

        end_m = _STRICT_END_RE.fullmatch(line)
        if end_m is not None:
            name = end_m.group(1).decode("ascii")
            if active is None or active[0] != name:
                raise VaultSafetyError(f"unmatched or crossed end marker for region {name!r}")
            _, begin_start, body_start, version, stored_sha = active
            if body_start > match.start():
                raise VaultSafetyError(f"malformed markers for region {name!r}")
            regions[name] = (
                begin_start,
                match.end(),
                version,
                stored_sha,
                existing_bytes[body_start : match.start()],
            )
            active = None
            continue

        raise VaultSafetyError("malformed refinery region marker")

    if active is not None:
        raise VaultSafetyError(f"unclosed refinery region {active[0]!r}")
    return regions


def _parse_feedback_lines(raw_bytes: bytes) -> list[dict[str, Any]]:
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise VaultInputError("cannot decode feedback store as UTF-8") from exc
    items: list[dict[str, Any]] = []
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


def _vault_key(refinery_root: Path) -> str:
    return hashlib.sha256(str(refinery_root).encode("utf-8")).hexdigest()[:16]


def _append_feedback_item(
    state_dir: Path,
    item: dict[str, Any],
    *,
    vault_root: Path | None = None,
    vault_key: str | None = None,
) -> bool:
    """Persist ``item`` idempotently by ``id``; return ``True`` if newly appended."""
    stored = {**item, "vault": vault_key} if vault_key is not None else dict(item)
    with _file_lock(state_dir, vault_root=vault_root) as dir_fd:
        snap = _read_regular_file_fd(dir_fd, _FEEDBACK_FILENAME)
        existing_bytes = snap[0] if snap is not None else b""
        if existing_bytes:
            existing_items = _parse_feedback_lines(existing_bytes)
            if any(entry.get("id") == stored["id"] for entry in existing_items):
                return False
            if not existing_bytes.endswith(b"\n"):
                existing_bytes += b"\n"
        line = json.dumps(stored, ensure_ascii=True, sort_keys=True).encode("utf-8") + b"\n"
        _atomic_write_state_bytes_fd(dir_fd, _FEEDBACK_FILENAME, existing_bytes + line)
        return True


def _remove_feedback_item_by_id(
    state_dir: Path, item_id: str, *, vault_root: Path | None = None
) -> None:
    with _file_lock(state_dir, vault_root=vault_root) as dir_fd:
        snap = _read_regular_file_fd(dir_fd, _FEEDBACK_FILENAME)
        if snap is None:
            return
        kept = [entry for entry in _parse_feedback_lines(snap[0]) if entry.get("id") != item_id]
        payload = b"".join(
            json.dumps(entry, ensure_ascii=True, sort_keys=True).encode("utf-8") + b"\n"
            for entry in kept
        )
        _atomic_write_state_bytes_fd(dir_fd, _FEEDBACK_FILENAME, payload)


def _read_attachments_index_fd(dir_fd: int) -> dict[str, str]:
    snap = _read_regular_file_fd(dir_fd, _ATTACHMENTS_FILENAME)
    if snap is None:
        return {}
    try:
        parsed = json.loads(snap[0].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VaultConflictError("attachment hash store could not be read") from exc
    if not isinstance(parsed, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in parsed.items()
    ):
        raise VaultConflictError("attachment hash store is malformed")
    return dict(parsed)


def _load_attachments_index_checked(
    state_dir: Path, *, vault_root: Path | None = None
) -> dict[str, str]:
    with _file_lock(state_dir, vault_root=vault_root) as dir_fd:
        return _read_attachments_index_fd(dir_fd)


def _set_attachment_hash(
    state_dir: Path, entry_key: str, sha: str, *, vault_root: Path | None = None
) -> bool:
    with _file_lock(state_dir, vault_root=vault_root) as dir_fd:
        index = _read_attachments_index_fd(dir_fd)
        index[entry_key] = sha
        payload = (json.dumps(index, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode(
            "utf-8"
        )
        _atomic_write_state_bytes_fd(dir_fd, _ATTACHMENTS_FILENAME, payload)
        return True


def _restore_attachment_hash(
    state_dir: Path, entry_key: str, prev_sha: str | None, *, vault_root: Path | None = None
) -> None:
    with _file_lock(state_dir, vault_root=vault_root) as dir_fd:
        index = _read_attachments_index_fd(dir_fd)
        if prev_sha is None:
            index.pop(entry_key, None)
        else:
            index[entry_key] = prev_sha
        payload = (json.dumps(index, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode(
            "utf-8"
        )
        _atomic_write_state_bytes_fd(dir_fd, _ATTACHMENTS_FILENAME, payload)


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
    if b"\x00" in svg_bytes:
        raise VaultInputError(f"SVG source file must be UTF-8 without NUL bytes: {src.name}")
    try:
        svg_text = svg_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise VaultInputError(f"SVG source file is not valid UTF-8: {src.name}") from exc
    enc_m = _XML_ENCODING_RE.match(svg_text)
    if enc_m is not None and enc_m.group(1).strip().lower() not in {"utf-8", "utf8"}:
        raise VaultInputError(f"SVG source file XML declaration must be UTF-8: {src.name}")
    if _ENTITY_DECL_RE.search(svg_text):
        raise VaultInputError("SVG source file must not contain XML entity declarations")
    try:
        root = ET.fromstring(svg_bytes)
    except ET.ParseError as exc:
        raise VaultInputError(f"SVG source file is not valid XML: {src.name}") from exc
    if root.tag not in _SVG_ROOT_TAGS:
        raise VaultInputError("SVG source file root element must be <svg> in the SVG namespace")
    return svg_bytes, hashlib.sha256(svg_bytes).hexdigest()


def _precheck_before_stage(
    vault: Path,
    vault_root: Path,
    relative_path: str | Path,
    target: Path,
    rel_posix: str,
    *,
    existed: bool,
    initial_bytes: bytes | None,
    label: str,
) -> None:
    _, _, re_target, _ = _resolve_refinery_target(vault, relative_path)
    if re_target != target:
        raise VaultConflictError(f"{label} path target changed between read and write")
    if existed:
        parent_fd = _open_refinery_parent_fd(vault_root, rel_posix, create=False)
        if parent_fd is None:
            raise VaultConflictError(f"{label} parent directory was removed between read and write")
        try:
            _check_no_conflicts_fd(parent_fd, target.name)
            current = _read_regular_file_fd(parent_fd, target.name)
        finally:
            os.close(parent_fd)
        if current is None:
            raise VaultConflictError(f"{label} was removed between read and write")
        if current[0] != initial_bytes:
            raise VaultConflictError(f"{label} changed between read and write")
    else:
        _check_no_conflicts_path(target)
        if target.exists() or target.is_symlink():
            raise VaultConflictError(f"{label} was created between read and write")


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
    vault_root, refinery_root, target, rel_posix = _resolve_refinery_target(vault, relative_path)
    if target.suffix.lower() != ".md":
        raise VaultSafetyError("note write target must have .md extension")
    resolved_state = _resolve_state_dir(state_dir, vault_root=vault_root)

    _check_no_conflicts_path(target)

    parent_fd = _open_refinery_parent_fd(vault_root, rel_posix, create=False)
    initial: _FileSnapshot | None = None
    if parent_fd is not None:
        try:
            _check_no_conflicts_fd(parent_fd, target.name)
            initial = _read_regular_file_fd(parent_fd, target.name)
        finally:
            os.close(parent_fd)

    existed = initial is not None
    initial_bytes = initial[0] if initial is not None else None
    initial_mode: int | None = initial[1] if initial is not None else None

    vault_key = _vault_key(refinery_root)
    edited = False
    feedback_item: dict[str, Any] | None = None
    if initial_bytes is None:
        version = 1
        new_bytes = _format_region_block(region, version, new_sha, body_bytes) + b"\n"
    else:
        regions = _parse_note_regions(initial_bytes)
        if region not in regions:
            raise VaultSafetyError(f"existing note does not contain region {region!r}")
        start, end, prev_version, stored_sha, old_body = regions[region]
        if prev_version >= _MAX_REGION_VERSION:
            raise VaultSafetyError("region version exceeds maximum supported value (10^18 - 1)")
        actual_sha = hashlib.sha256(old_body).hexdigest()[:12]
        if actual_sha != stored_sha:
            try:
                edited_text = old_body.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise VaultSafetyError(
                    "edited region is not valid UTF-8 and cannot be preserved losslessly"
                ) from exc
            edited = True
            digest_seed = (
                f"{vault_key}\0{rel_posix}\0{region}\0v{prev_version}\0"
                f"{stored_sha}\0{actual_sha}\0{edited_text}"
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

    target_lock = (
        f".target-{hashlib.sha256(f'{refinery_root}:{rel_posix}'.encode()).hexdigest()[:16]}.lock"
    )
    with _file_lock(resolved_state, target_lock, vault_root=vault_root):
        _precheck_before_stage(
            vault,
            vault_root,
            relative_path,
            target,
            rel_posix,
            existed=existed,
            initial_bytes=initial_bytes,
            label="note",
        )
        persist_fn = (
            (
                lambda: _append_feedback_item(
                    resolved_state, feedback_item, vault_root=vault_root, vault_key=vault_key
                )
            )
            if feedback_item is not None
            else None
        )
        rollback_fn = (
            (
                lambda: _remove_feedback_item_by_id(
                    resolved_state, feedback_item["id"], vault_root=vault_root
                )
            )
            if feedback_item is not None
            else None
        )
        _commit_staged_file(
            vault_root,
            rel_posix,
            target.name,
            new_bytes,
            existed=existed,
            initial_bytes=initial_bytes,
            mode=initial_mode,
            label="note",
            before_commit=persist_fn,
            rollback_commit=rollback_fn,
        )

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
    vault_root, refinery_root, target, rel_posix = _resolve_refinery_target(vault, relative_path)
    if target.suffix.lower() != ".svg":
        raise VaultSafetyError("note attach target must have .svg extension")

    svg_bytes, new_sha = _validate_svg_source(svg_path)
    resolved_state = _resolve_state_dir(state_dir, vault_root=vault_root)
    _check_no_conflicts_path(target)

    vault_key = _vault_key(refinery_root)
    entry_key = f"{vault_key}:{rel_posix}"

    parent_fd = _open_refinery_parent_fd(vault_root, rel_posix, create=False)
    initial: _FileSnapshot | None = None
    if parent_fd is not None:
        try:
            _check_no_conflicts_fd(parent_fd, target.name)
            initial = _read_regular_file_fd(parent_fd, target.name)
        finally:
            os.close(parent_fd)

    existed = initial is not None
    initial_bytes = initial[0] if initial is not None else None
    initial_mode: int | None = initial[1] if initial is not None else None

    index = _load_attachments_index_checked(resolved_state, vault_root=vault_root)
    if existed:
        assert initial_bytes is not None
        current_sha = hashlib.sha256(initial_bytes).hexdigest()
        stored_sha = index.get(entry_key)
        if stored_sha is None or current_sha != stored_sha:
            raise VaultSafetyError(f"refusing to overwrite unowned or modified file: {rel_posix}")

    if before_write is not None:
        before_write(target)

    target_lock = f".target-{hashlib.sha256(entry_key.encode()).hexdigest()[:16]}.lock"
    with _file_lock(resolved_state, target_lock, vault_root=vault_root):
        locked_index = _load_attachments_index_checked(resolved_state, vault_root=vault_root)
        prev_stored_sha: str | None = None
        if existed:
            assert initial_bytes is not None
            current_sha = hashlib.sha256(initial_bytes).hexdigest()
            prev_stored_sha = locked_index.get(entry_key)
            if prev_stored_sha is None or current_sha != prev_stored_sha:
                raise VaultSafetyError(
                    f"refusing to overwrite unowned or modified file: {rel_posix}"
                )
        _precheck_before_stage(
            vault,
            vault_root,
            relative_path,
            target,
            rel_posix,
            existed=existed,
            initial_bytes=initial_bytes,
            label="attachment",
        )
        _commit_staged_file(
            vault_root,
            rel_posix,
            target.name,
            svg_bytes,
            existed=existed,
            initial_bytes=initial_bytes,
            mode=initial_mode,
            label="attachment",
            before_commit=lambda: _set_attachment_hash(
                resolved_state, entry_key, new_sha, vault_root=vault_root
            ),
            rollback_commit=lambda: _restore_attachment_hash(
                resolved_state, entry_key, prev_stored_sha, vault_root=vault_root
            ),
        )

    return {
        "schema": SCHEMA,
        "path": rel_posix,
        "region": None,
        "version": None,
        "sha": new_sha,
        "created": not existed,
        "edited": False,
    }


def load_feedback_items(
    state_dir: Path | None = None, *, vault: Path | None = None
) -> list[dict[str, Any]]:
    """Load persisted edit-feedback items scoped to ``vault``, or all items when ``vault=None``.

    Pass ``vault`` for single-vault retrieval (the standard M6 harvest path); omit ``vault``
    only for cross-vault or legacy inspection of pre-scoping entries.
    """
    vault_root: Path | None = None
    target_key: str | None = None
    if vault is not None:
        vault_root, refinery_root = _resolve_vault_and_refinery_root(vault)
        target_key = _vault_key(refinery_root)
    resolved_state = _resolve_state_dir(state_dir, vault_root=vault_root)
    if not resolved_state.exists():
        return []
    try:
        dir_fd = _open_state_dir_fd(resolved_state, vault_root=vault_root, create=False)
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise VaultInputError("cannot read feedback store") from exc
    try:
        snap = _read_regular_file_fd(dir_fd, _FEEDBACK_FILENAME)
    except (OSError, VaultConflictError) as exc:
        raise VaultInputError("cannot read feedback store") from exc
    finally:
        os.close(dir_fd)
    if snap is None:
        return []
    entries = _parse_feedback_lines(snap[0])
    result: list[dict[str, Any]] = []
    for entry in entries:
        if target_key is not None and entry.get("vault") != target_key:
            continue
        result.append({k: v for k, v in entry.items() if k != "vault"})
    return result
