"""Shared subprocess, git, archive, and CLI lookup helpers for the test suite."""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tarfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, overload

REPO_ROOT = Path(__file__).resolve().parent.parent

GIT_REPO_ENV_VARS: tuple[str, ...] = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)

_GIT_CONFIG_OVERRIDE_VARS: tuple[str, ...] = (
    "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT",
)


class GitError(subprocess.CalledProcessError):
    """CalledProcessError whose message includes captured git stderr."""

    def __str__(self) -> str:
        base = super().__str__()
        if not self.stderr:
            return base
        err = (
            self.stderr.decode("utf-8", errors="replace").strip()
            if isinstance(self.stderr, bytes)
            else self.stderr.strip()
        )
        return f"{base}\n{err}" if err else base


def git_env(base_env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return an isolated environment for running git against a specific repository."""
    env = dict(os.environ if base_env is None else base_env)
    for key in (*GIT_REPO_ENV_VARS, *_GIT_CONFIG_OVERRIDE_VARS):
        env.pop(key, None)
    for key in [k for k in env if k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]:
        env.pop(key, None)
    env["GIT_CONFIG_GLOBAL"] = "/dev/null"
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


@overload
def run_git(
    cwd: Path,
    *args: str,
    check: bool = ...,
    text: Literal[True] = ...,
) -> subprocess.CompletedProcess[str]: ...


@overload
def run_git(
    cwd: Path,
    *args: str,
    check: bool = ...,
    text: Literal[False],
) -> subprocess.CompletedProcess[bytes]: ...


def run_git(
    cwd: Path,
    *args: str,
    check: bool = True,
    text: bool = True,
) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    """Run git in ``cwd`` with isolated repository and config environment variables."""
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=git_env(),
        check=False,
        capture_output=True,
        text=text,
    )
    if check and proc.returncode != 0:
        raise GitError(proc.returncode, proc.args, output=proc.stdout, stderr=proc.stderr)
    return proc


def extract_git_archive(
    repo_root: Path,
    ref: str,
    paths: Sequence[str],
    dest: Path,
    *,
    strip_prefix: str = "",
) -> None:
    """Extract committed paths from ``git archive <ref> -- <paths...>`` into ``dest``.

    When ``strip_prefix`` is non-empty, only archive entries under ``<strip_prefix>/`` are
    extracted (with that prefix removed); entries outside the prefix are skipped.
    """
    proc = run_git(repo_root, "archive", ref, "--", *paths, text=False)
    dest.mkdir(parents=True, exist_ok=True)
    extract_kw: dict[str, Any] = {"filter": "tar"} if hasattr(tarfile, "tar_filter") else {}
    with tarfile.open(fileobj=io.BytesIO(proc.stdout)) as archive:
        prefix = strip_prefix.strip("/")
        if not prefix:
            archive.extractall(dest, **extract_kw)
            return
        prefix_slash = f"{prefix}/"
        extracted = 0
        for member in archive.getmembers():
            if member.name == prefix or not member.name.startswith(prefix_slash):
                continue
            member.name = member.name.removeprefix(prefix_slash)
            archive.extract(member, dest, **extract_kw)
            extracted += 1
        if extracted == 0:
            raise ValueError(f"No archive entries found under prefix {prefix!r}")


def export_committed_kit(dest: Path, *, repo_root: Path = REPO_ROOT, ref: str = "HEAD") -> None:
    """Extract committed ``kit/`` at ``ref`` into ``dest`` with the leading ``kit/`` stripped."""
    extract_git_archive(repo_root, ref, ("kit",), dest, strip_prefix="kit")


def tf_refinery_bin() -> str:
    """Locate the installed ``tf-refinery`` executable in the active Python environment."""
    bin_dir = str(Path(sys.executable).parent)
    resolved = shutil.which("tf-refinery", path=bin_dir)
    if resolved is None:
        raise FileNotFoundError(
            f"tf-refinery not installed in active environment: {Path(bin_dir) / 'tf-refinery'}"
        )
    return resolved
