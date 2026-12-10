"""Unit tests for shared test helpers (GA2, GA3, GA5)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._helpers import (
    GIT_REPO_ENV_VARS,
    REPO_ROOT,
    GitError,
    export_committed_kit,
    extract_git_archive,
    git_env,
    run_git,
    tf_refinery_bin,
)
from tests._repo_checks import check_kit_changelog_consistency


def test_git_env_clears_repo_vars_and_sets_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    """git_env clears repo/config override vars and sets config/prompt isolation."""
    for key in (
        *GIT_REPO_ENV_VARS,
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
    ):
        monkeypatch.setenv(key, f"/nonexistent/{key}")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/tmp/user-gitconfig")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "0")
    monkeypatch.setenv("GIT_TERMINAL_PROMPT", "1")

    env = git_env()
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
    ):
        assert key not in env
    assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_run_git_isolates_from_outer_git_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run_git ignores outer GIT_* vars, surfaces stderr on errors, and isolates checks."""
    for key in GIT_REPO_ENV_VARS:
        monkeypatch.setenv(key, str(tmp_path / f"bogus_{key}"))

    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init")
    run_git(repo, "config", "user.email", "test@example.invalid")
    run_git(repo, "config", "user.name", "Test User")
    (repo / "README.md").write_text("# Fixture\n", encoding="utf-8")
    run_git(repo, "add", "README.md")
    run_git(repo, "commit", "-m", "base")
    base_sha = run_git(repo, "rev-parse", "HEAD").stdout.strip()

    top = run_git(repo, "rev-parse", "--show-toplevel").stdout.strip()
    assert Path(top).resolve() == repo.resolve()
    assert Path(run_git(REPO_ROOT, "rev-parse", "--show-toplevel").stdout.strip()).resolve() == (
        REPO_ROOT.resolve()
    )

    raw = run_git(repo, "rev-parse", "--is-inside-work-tree", text=False).stdout
    assert isinstance(raw, bytes)
    assert raw.strip() == b"true"

    missing = run_git(repo, "rev-parse", "--verify", "refs/heads/does-not-exist", check=False)
    assert missing.returncode != 0

    with pytest.raises((GitError, subprocess.CalledProcessError)) as exc_info:
        run_git(repo, "rev-parse", "--verify", "refs/heads/does-not-exist")
    assert isinstance(exc_info.value, GitError)
    assert "Needed a single revision" in str(exc_info.value)

    assert check_kit_changelog_consistency(repo, base_ref=base_sha, head_ref="HEAD") == []


def test_export_committed_kit_and_extract_git_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """export_committed_kit strips kit/ and preserves symlinks; extract_git_archive handles refs."""
    for key in GIT_REPO_ENV_VARS:
        monkeypatch.setenv(key, str(tmp_path / f"bogus_{key}"))

    exported = tmp_path / "exported"
    export_committed_kit(exported)
    assert (exported / "AGENTS.md").is_file()
    assert not (exported / "kit").exists()
    review_link = exported / ".claude" / "skills" / "review"
    assert review_link.is_symlink()
    assert (
        review_link.resolve(strict=True) == (exported / ".agents" / "skills" / "review").resolve()
    )

    raw_dest = tmp_path / "raw"
    extract_git_archive(REPO_ROOT, "HEAD", ("kit/AGENTS.md",), raw_dest)
    assert (raw_dest / "kit" / "AGENTS.md").is_file()

    with pytest.raises(ValueError, match="No archive entries"):
        extract_git_archive(
            REPO_ROOT, "HEAD", ("kit/AGENTS.md",), tmp_path / "bad", strip_prefix="x"
        )


def test_tf_refinery_bin_found_and_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """tf_refinery_bin finds the executable in the active venv and raises when missing."""
    exe = Path(tf_refinery_bin())
    assert exe.is_file()
    assert exe.parent.resolve() == Path(sys.executable).parent.resolve()

    monkeypatch.setattr(shutil, "which", lambda *_args, **_kwargs: None)
    with pytest.raises(FileNotFoundError, match="tf-refinery"):
        tf_refinery_bin()
