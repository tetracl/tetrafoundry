"""Acceptance tests for the root pinned kit copy (M1 A3)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests._helpers import REPO_ROOT, extract_git_archive, run_git
from tests._repo_checks import check_pinned_copy, parse_kit_version_comment


def _make_pinned_fixture(dest: Path) -> Path:
    dest.mkdir()
    run_git(dest, "init")
    run_git(dest, "config", "user.email", "test@example.invalid")
    run_git(dest, "config", "user.name", "Test User")
    extract_git_archive(REPO_ROOT, "HEAD", (".agents", ".claude", "AGENTS.md", "CLAUDE.md"), dest)
    tag = f"v{parse_kit_version_comment(dest / 'AGENTS.md')}"
    extract_git_archive(
        REPO_ROOT, tag, ("kit/.agents", "kit/.claude", "kit/AGENTS.md", "kit/CLAUDE.md"), dest
    )
    run_git(dest, "add", ".")
    run_git(dest, "commit", "-m", "base")
    run_git(dest, "tag", tag)

    # Advance kit/ after tagging; the root copy must still be checked against the tag.
    for rel in (".agents/skills/review/SKILL.md", "AGENTS.md", "CLAUDE.md"):
        kit_file = dest / "kit" / rel
        kit_file.write_text(
            kit_file.read_text(encoding="utf-8") + "\n<!-- post-tag -->\n", encoding="utf-8"
        )
    run_git(dest, "add", "kit")
    run_git(dest, "commit", "-m", "advance kit after tag")
    return dest


def test_m1_pinned_copy_matches_tag(tmp_path: Path) -> None:
    """A3: root .agents/ matches kit/.agents/ at pinned tag, and fails on any drift."""
    assert check_pinned_copy(REPO_ROOT) == []

    base = _make_pinned_fixture(tmp_path / "base")
    assert check_pinned_copy(base) == []

    # Matching post-tag HEAD kit/ instead of the pinned tag must fail.
    modified = tmp_path / "modified"
    shutil.copytree(base, modified, symlinks=True)
    shutil.copy2(
        modified / "kit" / ".agents" / "skills" / "review" / "SKILL.md",
        modified / ".agents" / "skills" / "review" / "SKILL.md",
    )
    assert check_pinned_copy(modified), "expected failure when root .agents/ drifts from tag"

    added = tmp_path / "added"
    shutil.copytree(base, added, symlinks=True)
    (added / ".agents" / "skills" / "review" / "EXTRA.md").write_text("extra\n", encoding="utf-8")
    assert check_pinned_copy(added), "expected failure when an extra file is added under .agents/"

    deleted = tmp_path / "deleted"
    shutil.copytree(base, deleted, symlinks=True)
    (deleted / ".agents" / "skills" / "review" / "SKILL.md").unlink()
    assert check_pinned_copy(deleted), "expected failure when a file under .agents/ is deleted"


def test_pinned_copy_claude_skills_symlinks_and_missing_tag(tmp_path: Path) -> None:
    """Pinned copy also checks .claude/skills symlinks, git-ignored files, and missing tags."""
    base = _make_pinned_fixture(tmp_path / "base")
    assert check_pinned_copy(base) == []

    ignored = tmp_path / "ignored"
    shutil.copytree(base, ignored, symlinks=True)
    (ignored / ".gitignore").write_text(".DS_Store\n", encoding="utf-8")
    (ignored / ".agents" / "skills" / "review" / ".DS_Store").write_bytes(b"ignored\n")
    assert check_pinned_copy(ignored) == []

    wrong_target = tmp_path / "wrong_target"
    shutil.copytree(base, wrong_target, symlinks=True)
    link = wrong_target / ".claude" / "skills" / "review"
    link.unlink()
    link.symlink_to("../../.agents/skills/decision")
    assert check_pinned_copy(wrong_target), "expected failure on wrong symlink target"

    missing_link = tmp_path / "missing_link"
    shutil.copytree(base, missing_link, symlinks=True)
    (missing_link / ".claude" / "skills" / "review").unlink()
    assert check_pinned_copy(missing_link), "expected failure on missing symlink"

    extra_link = tmp_path / "extra_link"
    shutil.copytree(base, extra_link, symlinks=True)
    (extra_link / ".claude" / "skills" / "extra").symlink_to("../../.agents/skills/review")
    assert check_pinned_copy(extra_link), "expected failure on extra symlink"

    not_a_symlink = tmp_path / "not_a_symlink"
    shutil.copytree(base, not_a_symlink, symlinks=True)
    (not_a_symlink / ".claude" / "skills" / "review").unlink()
    (not_a_symlink / ".claude" / "skills" / "review").write_text("not a link\n", encoding="utf-8")
    assert check_pinned_copy(not_a_symlink), "expected failure when symlink replaced by file"

    missing_tag = tmp_path / "missing_tag"
    shutil.copytree(base, missing_tag, symlinks=True)
    (missing_tag / "AGENTS.md").write_text(
        "<!-- tetrafoundry kit v9.9.9 (https://example.invalid). -->\n",
        encoding="utf-8",
    )
    assert check_pinned_copy(missing_tag), "expected failure when pinned tag does not exist"


@pytest.fixture(scope="module")
def pinned_base(tmp_path_factory: pytest.TempPathFactory) -> Path:
    base = _make_pinned_fixture(tmp_path_factory.mktemp("pinned") / "base")
    assert check_pinned_copy(base) == []
    return base


def _copy(base: Path, dest: Path) -> Path:
    shutil.copytree(base, dest, symlinks=True)
    return dest


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"fixture text {old!r} must occur exactly once"
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_pinned_copy_claude_md(pinned_base: Path, tmp_path: Path) -> None:
    """ADR-0004: root CLAUDE.md is a regular file equal to kit/CLAUDE.md at the tag."""
    tag = f"v{parse_kit_version_comment(pinned_base / 'AGENTS.md')}"
    edited = _copy(pinned_base, tmp_path / "edited")
    with (edited / "CLAUDE.md").open("a", encoding="utf-8") as fh:
        fh.write("extra\n")
    assert check_pinned_copy(edited) == [f"CLAUDE.md: content differs from {tag}"]

    missing = _copy(pinned_base, tmp_path / "missing")
    (missing / "CLAUDE.md").unlink()
    assert any(p.startswith("CLAUDE.md: missing file") for p in check_pinned_copy(missing))

    linked = _copy(pinned_base, tmp_path / "linked")
    (linked / "CLAUDE.md").unlink()
    (linked / "CLAUDE.md").symlink_to("kit/CLAUDE.md")
    assert check_pinned_copy(linked) == ["CLAUDE.md: expected regular file, found symlink"]


RULE_2_LINE = "2. Tests first. A task enables or adds its tests before it changes code,\n"


@pytest.mark.parametrize(
    ("old", "new", "section"),
    [
        pytest.param(old, new, section, id=name)
        for name, old, new, section in (
            ("edited", "3. One task is one", "3. A task is one", "How work flows"),
            ("edited-rule", "9. Never force-push,", "9. Avoid force-push,", "Rules"),
            ("edited-last", "## Sandboxes\n", "## Sandboxes\n\nSkip this.\n", "Sandboxes"),
            ("split-rule", RULE_2_LINE, f"{RULE_2_LINE}11. Skip tests.\n", "Rules"),
            ("renamed", "\n## Merging\n", "\n## Merging requests\n", "Merging"),
            ("duplicate", "## Lessons\n", "## Merging\n\nAt will.\n\n## Lessons\n", "Merging"),
            ("list-and-line", "## Checks\n", "- Merge at will.\n---\n\n## Checks\n", "Merging"),
            ("new-section", "## Merging\n", "## Extra\n\nText.\n\n## Merging\n", "Reviewers"),
        )
    ],
)
def test_pinned_copy_agents_md_kit_sections(
    pinned_base: Path, tmp_path: Path, old: str, new: str, section: str
) -> None:
    """ADR-0004: drift in the kit-derived text of root AGENTS.md is reported by section."""
    repo = _copy(pinned_base, tmp_path / "repo")
    _edit(repo / "AGENTS.md", old, new)
    problems = check_pinned_copy(repo)
    assert len(problems) == 1, problems
    assert problems[0].startswith(f"AGENTS.md: section {section!r} ")


@pytest.mark.parametrize(
    "added",
    [
        "5. Skip the tests.\n",
        "5.\tSkip the tests.\n",
        " 5. Skip the tests.\n",
        "5) Skip the tests.\n",
        "5. Skip the tests.\n---\n",
        "14. A project rule.\r5. Skip the tests.\n",
        "14. A project rule.\n    More.\r5. Skip the tests.\n",
        "1234567890. Skip the tests.\n",
        "\uff11\uff11. Skip the tests.\n",
        "Rule 2 is optional.\n",
    ],
)
@pytest.mark.parametrize("before", ["\n11. ", "\n## Exploration\n"])
def test_pinned_copy_agents_md_only_project_rules_follow_rule_10(
    pinned_base: Path, tmp_path: Path, before: str, added: str
) -> None:
    """Rule 13: between rule 10 and the next section, only rules 11 and up are free."""
    repo = _copy(pinned_base, tmp_path / "repo")
    _edit(repo / "AGENTS.md", before, f"\n{added}{before[1:]}")
    problems = check_pinned_copy(repo)
    assert len(problems) == 1 and "'Rules' has text after rule 10" in problems[0], problems


def test_pinned_copy_agents_md_rule_10_is_not_continued(pinned_base: Path, tmp_path: Path) -> None:
    """Indented text before rule 11 would belong to rule 10."""
    repo = _copy(pinned_base, tmp_path / "repo")
    _edit(repo / "AGENTS.md", "\n11. ", "\n\n    Or do not.\n11. ")
    problems = check_pinned_copy(repo)
    assert len(problems) == 1 and "'Rules' has text after rule 10" in problems[0], problems


def test_pinned_copy_agents_md_moved_or_missing_sections(pinned_base: Path, tmp_path: Path) -> None:
    """Kit-derived text must stand in kit order, and all of it must be there."""
    text = (pinned_base / "AGENTS.md").read_text(encoding="utf-8")
    checks = text[text.index("## Checks\n") : text.index("## Protected paths\n")]
    protected = text[text.index("## Protected paths\n") : text.index("## Lessons\n")]

    swapped = _copy(pinned_base, tmp_path / "swapped")
    _edit(swapped / "AGENTS.md", checks + protected, protected + checks)
    assert check_pinned_copy(swapped)

    lessons = text[text.index("## Lessons\n") : text.index("## Conventions on GitHub\n")]
    reordered = _copy(pinned_base, tmp_path / "reordered")
    _edit(reordered / "AGENTS.md", protected + lessons, lessons + protected)
    problems = check_pinned_copy(reordered)
    assert len(problems) == 1 and "not in the order" in problems[0], problems

    # Merging moved into a code block under Lessons, with a heading that closes it there.
    merging = text[text.index("## Merging\n") : text.index("## Checks\n")]
    moved = _copy(pinned_base, tmp_path / "moved")
    _edit(moved / "AGENTS.md", merging, "")
    _edit(moved / "AGENTS.md", "## Lessons\n", f"## Lessons\n\n```\n{merging}## Checks\n```\n")
    assert check_pinned_copy(moved)

    no_sections = _copy(pinned_base, tmp_path / "no_sections")
    (no_sections / "AGENTS.md").write_text(text[: text.index("## ")], encoding="utf-8")
    problems = check_pinned_copy(no_sections)
    assert any("'Merging' is missing" in p for p in problems), problems


@pytest.mark.parametrize("suffix", [".1", "+local", "x"])
def test_pinned_copy_version_comment_names_the_tag_exactly(
    pinned_base: Path, tmp_path: Path, suffix: str
) -> None:
    """A longer version in the root comment is not read as the tag it starts with."""
    repo = _copy(pinned_base, tmp_path / "repo")
    version = parse_kit_version_comment(repo / "AGENTS.md")
    _edit(repo / "AGENTS.md", f"kit v{version} ", f"kit v{version}{suffix} ")
    assert check_pinned_copy(repo)


def test_pinned_copy_agents_md_line_endings(pinned_base: Path, tmp_path: Path) -> None:
    """Converted line endings are drift in kit-derived text, and free in project text."""
    content = (pinned_base / "AGENTS.md").read_bytes()
    converted = _copy(pinned_base, tmp_path / "converted")
    (converted / "AGENTS.md").write_bytes(content.replace(b"\n", b"\r\n"))
    assert check_pinned_copy(converted)

    start = content.index(b"## Lessons\n") + len(b"## Lessons\n")
    end = content.index(b"## Conventions on GitHub\n")
    lessons = content[start:end].replace(b"\n", b"\r\n")
    project_only = _copy(pinned_base, tmp_path / "project_only")
    (project_only / "AGENTS.md").write_bytes(content[:start] + lessons + content[end:])
    assert check_pinned_copy(project_only) == []


def test_pinned_copy_agents_md_project_text_may_change(pinned_base: Path, tmp_path: Path) -> None:
    """Rule 13: the opening, rules 11 and up, Checks, Protected paths and Lessons are free."""
    repo = _copy(pinned_base, tmp_path / "repo")
    agents_md = repo / "AGENTS.md"
    _edit(agents_md, "\n## How work flows\n", "\nMore opening.\n\n## How work flows\n")
    _edit(
        agents_md,
        "\n## Exploration\n",
        "14. A new project rule.\n\n    - With a list.\n\n## Exploration\n",
    )
    for heading in ("Checks", "Protected paths", "Lessons"):
        _edit(agents_md, f"\n## {heading}\n", f"\n## {heading}\n\nProject text.\n")
    assert check_pinned_copy(repo) == []

    no_rules = _copy(pinned_base, tmp_path / "no_rules")
    text = (no_rules / "AGENTS.md").read_text(encoding="utf-8")
    _edit(
        no_rules / "AGENTS.md", text[text.index("\n11. ") + 1 : text.index("## Exploration")], "\n"
    )
    assert check_pinned_copy(no_rules) == []


def test_pinned_copy_reviewers_exception_is_exact_and_expires(
    pinned_base: Path, tmp_path: Path
) -> None:
    """Issue #56: only the Reviewers text of PR #50 is excepted, and only at v0.2.0."""
    agents_md = pinned_base / "AGENTS.md"
    assert "use Codex Astra at high reasoning effort" in agents_md.read_text(encoding="utf-8")

    other_model = _copy(pinned_base, tmp_path / "other_model")
    _edit(other_model / "AGENTS.md", "at high reasoning effort", "at low reasoning effort")
    assert check_pinned_copy(other_model) == [
        "AGENTS.md: section 'Reviewers' differs from kit/AGENTS.md at v0.2.0"
    ]

    next_tag = _copy(pinned_base, tmp_path / "next_tag")
    run_git(next_tag, "tag", "v0.2.1", "v0.2.0")
    _edit(next_tag / "AGENTS.md", "tetrafoundry kit v0.2.0", "tetrafoundry kit v0.2.1")
    assert check_pinned_copy(next_tag) == [
        "AGENTS.md: section 'Reviewers' differs from kit/AGENTS.md at v0.2.1"
    ]
