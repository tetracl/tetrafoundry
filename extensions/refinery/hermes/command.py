"""Run ``tf-refinery`` and read its JSON output; also the few files the plugin reads itself."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import textwrap
from pathlib import Path
from typing import Any

PROGRAM = "tf-refinery"
_TIMEOUT_S = 900
# Set for example inside a git hook; they would send a command to another repository.
_GIT_VARS = frozenset(
    f"GIT_{name}"
    for name in (
        "DIR",
        "WORK_TREE",
        "COMMON_DIR",
        "INDEX_FILE",
        "OBJECT_DIRECTORY",
        "ALTERNATE_OBJECT_DIRECTORIES",
        "NAMESPACE",
        "PREFIX",
    )
)
_YAML_RE = re.compile(r"^[ \t]*```+[ \t]*yaml[ \t]*\n(.*?)^[ \t]*```", re.DOTALL | re.MULTILINE)
_AUDIENCE_RE = re.compile(r"^audience:[ \t]*(?P<value>.*(?:\n[ \t]+\S.*)*)", re.MULTILINE)


class CommandError(RuntimeError):
    """A command failed; the message is written for the user."""


def adopt_vault() -> None:
    """Use Hermes's vault when ``REFINERY_VAULT`` is not set (design section 18)."""
    hermes_vault = os.environ.get("OBSIDIAN_VAULT_PATH", "").strip()
    if hermes_vault and not os.environ.get("REFINERY_VAULT", "").strip():
        os.environ["REFINERY_VAULT"] = hermes_vault


def vault_dir() -> Path:
    """Return ``<vault>/Refinery``."""
    adopt_vault()
    raw = os.environ.get("REFINERY_VAULT", "").strip()
    if not raw:
        raise CommandError("REFINERY_VAULT is not set")
    return Path(os.path.expanduser(raw)) / "Refinery"


def run_program(argv: list[str], *, ok: tuple[int, ...] = (0,)) -> str:
    """Run a program without a shell; return its standard output."""
    program = shutil.which(argv[0])
    if program is None:
        raise CommandError(f"{argv[0]} is not installed or not on PATH")
    try:
        proc = subprocess.run(
            [program, *argv[1:]],
            env={key: value for key, value in os.environ.items() if key not in _GIT_VARS},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CommandError(f"{argv[0]} could not finish: {type(exc).__name__}") from exc
    if proc.returncode not in ok:
        detail = proc.stderr.strip() or f"exit code {proc.returncode}"
        raise CommandError(detail)
    return proc.stdout


def refinery(*args: str, ok: tuple[int, ...] = (0,)) -> dict[str, Any]:
    """Run one ``tf-refinery`` subcommand and return the document it prints."""
    adopt_vault()
    output = run_program([PROGRAM, *args], ok=ok)
    try:
        document = json.loads(output)
    except ValueError as exc:
        raise CommandError(f"{PROGRAM} {args[0]} printed no JSON document") from exc
    return document


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig").strip() or None
    except (OSError, UnicodeDecodeError):
        return None


def guidance(project: str) -> dict[str, str | None]:
    """Return who the texts are for and how to write them, from the user's own notes.

    ``profile`` may name another audience for this project; it then counts (section 8).
    """
    folder = vault_dir()
    block = _YAML_RE.search((_read(folder / "Deployment.md") or "").replace("\r\n", "\n"))
    found = _AUDIENCE_RE.search(textwrap.dedent(block.group(1))) if block else None
    audience = " ".join(found.group("value").split()).lstrip(">|- ") if found else ""
    if audience[:1] in {'"', "'"}:
        audience = audience[1:].partition(audience[0])[0]
    else:
        audience = audience.partition(" #")[0].strip()
    return {
        "audience": audience or None,
        "style": _read(folder / "Explain Style.md"),
        "profile": _read(folder / project / "Profile.md"),
    }
