"""Safe vault writer for generated regions and SVG attachments."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

SCHEMA = "refinery.write/1"


class VaultInputError(ValueError):
    """Raised when vault writer arguments or inputs are invalid."""


class VaultSafetyError(PermissionError):
    """Raised when a write is refused for safety (exit code 3)."""


class VaultConflictError(RuntimeError):
    """Raised when a concurrent modification or conflict copy is detected (exit code 1)."""


def write_note(
    vault: Path,
    relative_path: str | Path,
    region: str,
    content: str,
    *,
    state_dir: Path | None = None,
    before_write: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Write ``content`` into a marked generated region inside ``<vault>/Refinery/``."""
    raise NotImplementedError("write_note is implemented in M2.T5")


def attach_svg(
    vault: Path, relative_path: str | Path, svg_path: Path, *, state_dir: Path | None = None
) -> dict[str, Any]:
    """Copy a validated ``.svg`` attachment into ``<vault>/Refinery/``."""
    raise NotImplementedError("attach_svg is implemented in M2.T5")


def load_feedback_items(state_dir: Path | None = None) -> list[dict[str, Any]]:
    """Load persisted edit-feedback items from the Refinery state directory."""
    raise NotImplementedError("load_feedback_items is implemented in M2.T5")
