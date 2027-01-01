"""Repository check helpers for protected paths, checks tiers, and kit metadata."""

from __future__ import annotations

import hashlib
import io
import os
import re
import subprocess
import tarfile
from collections import Counter
from pathlib import Path

from tests._helpers import REPO_ROOT as REPO_ROOT
from tests._helpers import run_git

CHECKS_RECURSION_ENV = "TETRAFOUNDRY_IN_CHECKS_TEST"

EXPECTED_LICENSE_SHA256: dict[str, str] = {
    "LICENSE": "92f9736ae22dbff0b7b07ea98e91310b31c654df4ad95e947844f598b9b40f93",
    "LICENSE-KIT": "e35e3e08589d115ae3c373ecafcb6120fc2f4ee7f1b2936104af8c461ba74f18",
}

# The parts of kit/AGENTS.md that each project writes itself (root AGENTS.md rule 13): the
# opening, the rules numbered 11 and up, and the text under these three headings. Everything
# between them is kit-derived.
_PROJECT_HEADINGS = ("Checks", "Protected paths", "Lessons")
_PROJECT_TEXT_RE = re.compile(
    r"(?ms)(?:\A|^(?=11\. )|"
    + "|".join(rf"(?<=^## {heading}\n)" for heading in _PROJECT_HEADINGS)
    + r").*?(?=^## )"
)
_PROJECT_RULES_RE = re.compile(
    r"(?:\r?\n)*"
    r"(?:(?:1[1-9]|[2-9][0-9]|[1-9][0-9]{2,8})\. [^\r\n]*\r?\n(?:(?: {4}[^\r\n]*)?\r?\n)*)*"
)

# Drift the maintainer approved ahead of a kit release: (tag, section) -> SHA-256 of the exact
# section text. An entry stops applying once the root copy is pinned to a newer tag; remove it
# in that kit update.
_APPROVED_SECTION_DRIFT: dict[tuple[str, str], str] = {
    # Codex Astra as default reviewer: PR #50, docs/reviews/M2.md (GR11), issue #56.
    ("v0.2.0", "Reviewers"): "327897d6ae190c6eb147d3e02d60ef5fd7b1ef2f09b0ec6349081018afcfc891",
}

_KIT_VERSION_RE = re.compile(
    r"<!--\s*tetrafoundry\s+kit\s+v(?P<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\b[^>]*-->"
)
_CITATION_VERSION_RE = re.compile(
    r"(?m)^version:\s*(?:(['\"])(?P<quoted>[^'\"]+)\1|(?P<bare>[^\s#]+))\s*(?:#.*)?$"
)
_CHANGELOG_HEADING_RE = re.compile(r"(?m)^##\s+(.+?)\s*$")
_UNRELEASED_HEADING_RE = re.compile(r"^\[?unreleased\]?$", re.IGNORECASE)
_RELEASE_HEADING_RE = re.compile(
    r"^\[?(?P<version>\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\]?(?:\s+-\s+\d{4}-\d{2}-\d{2})?$"
)
_CHECKS_HEADING_RE = re.compile(r"(?m)^##\s+Checks\s*$")
_ANY_H2_RE = re.compile(r"(?m)^##\s+")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-+:?$")


def _split_markdown_row(line: str) -> list[str] | None:
    stripped = line.strip()
    if not stripped.startswith("|"):
        return None
    inner = stripped[1:]
    if inner.endswith("|") and not inner.endswith(r"\|"):
        inner = inner[:-1]
    parts = re.split(r"(?<!\\)\|", inner, maxsplit=1)
    return [p.replace(r"\|", "|").strip() for p in parts] if len(parts) == 2 else None


def _unwrap_code_span(value: str) -> str:
    text = value.strip()
    if len(text) >= 4 and text.startswith("``") and text.endswith("``"):
        return text[2:-2].strip()
    if len(text) >= 2 and text.startswith("`") and text.endswith("`") and text.count("`") == 2:
        return text[1:-1].strip()
    return text


def parse_agents_checks_table(agents_md: Path) -> dict[str, str]:
    """Parse the Checks tier table from a root AGENTS.md file."""
    text = agents_md.read_text(encoding="utf-8")
    heading = _CHECKS_HEADING_RE.search(text)
    if heading is None:
        return {}
    rest = text[heading.end() :]
    next_h2 = _ANY_H2_RE.search(rest)
    lines = (rest[: next_h2.start()] if next_h2 else rest).splitlines()

    tiers: dict[str, str] = {}
    for idx, line in enumerate(lines):
        header = _split_markdown_row(line)
        if header is None or (header[0].lower(), header[1].lower()) != ("tier", "command"):
            continue
        sep = _split_markdown_row(lines[idx + 1]) if idx + 1 < len(lines) else None
        if sep is None or not all(_TABLE_SEP_CELL_RE.match(cell) for cell in sep):
            continue
        for data_line in lines[idx + 2 :]:
            row = _split_markdown_row(data_line)
            if row is None:
                break
            if row[0]:
                tiers[row[0]] = _unwrap_code_span(row[1])
        break
    return tiers


def run_checks_tier(repo_root: Path, tier: str) -> int:
    """Run a named tier from root AGENTS.md and return its exit code."""
    command = parse_agents_checks_table(repo_root / "AGENTS.md").get(tier, "").strip()
    if not command:
        raise ValueError(f"Check tier {tier!r} is missing or empty in AGENTS.md")
    env = {**os.environ, CHECKS_RECURSION_ENV: "1"}
    return subprocess.run(command, cwd=repo_root, env=env, shell=True, check=False).returncode


def _parse_kit_version_text(text: str) -> str | None:
    match = _KIT_VERSION_RE.search(text)
    return match.group("version") if match else None


def parse_kit_version_comment(agents_md: Path) -> str:
    """Extract the kit version (e.g. '0.1.0') from an AGENTS.md version comment."""
    version = _parse_kit_version_text(agents_md.read_text(encoding="utf-8"))
    if version is None:
        raise ValueError(f"No tetrafoundry kit version comment found in {agents_md}")
    return version


def _parse_citation_version_text(text: str) -> str | None:
    match = _CITATION_VERSION_RE.search(text)
    return (match.group("quoted") or match.group("bare")) if match else None


def parse_citation_version(citation_cff: Path) -> str:
    """Extract the version field from a CITATION.cff file."""
    version = _parse_citation_version_text(citation_cff.read_text(encoding="utf-8"))
    if version is None:
        raise ValueError(f"CITATION.cff has no version field: {citation_cff}")
    return version


def _parse_changelog_sections(text: str) -> list[tuple[str, str]]:
    matches = list(_CHANGELOG_HEADING_RE.finditer(text))
    return [
        (
            m.group(1).strip(),
            text[m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)],
        )
        for i, m in enumerate(matches)
    ]


def _is_unreleased(heading: str) -> bool:
    return bool(_UNRELEASED_HEADING_RE.match(heading))


def _release_version(heading: str) -> str:
    match = _RELEASE_HEADING_RE.match(heading)
    return match.group("version") if match else heading


def parse_newest_changelog_version(changelog_md: Path) -> str:
    """Extract the newest released version heading from a CHANGELOG.md file."""
    released = [
        _release_version(h)
        for h, _ in _parse_changelog_sections(changelog_md.read_text(encoding="utf-8"))
        if not _is_unreleased(h)
    ]
    if not released:
        raise ValueError(f"CHANGELOG.md has no released version heading: {changelog_md}")
    return released[0]


def _meaningful_changelog_lines(body: str) -> list[str]:
    cleaned = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    return [
        s
        for line in cleaned.splitlines()
        if (s := line.strip()) and not s.startswith("#") and s.lstrip("-* ").strip()
    ]


def _read_text_at_ref(repo_root: Path, ref: str | None, rel_path: str) -> str | None:
    if ref is None:
        path = repo_root / rel_path
        return path.read_text(encoding="utf-8") if path.is_file() else None
    proc = run_git(repo_root, "show", f"{ref}:{rel_path}", check=False)
    return proc.stdout if proc.returncode == 0 else None


def _changed_kit_files(repo_root: Path, base_ref: str, head_ref: str | None) -> list[str] | str:
    diff_args = (
        ("diff", "--name-only", base_ref, "--", "kit")
        if head_ref is None
        else ("diff", "--name-only", base_ref, head_ref, "--", "kit")
    )
    diff_proc = run_git(repo_root, *diff_args, check=False)
    if diff_proc.returncode != 0:
        return f"git diff failed: {diff_proc.stderr.strip()}"
    lines = diff_proc.stdout.splitlines()
    if head_ref is None:
        untracked = run_git(
            repo_root, "ls-files", "--others", "--exclude-standard", "--", "kit", check=False
        )
        if untracked.returncode != 0:
            return f"git ls-files failed: {untracked.stderr.strip()}"
        lines.extend(untracked.stdout.splitlines())
    return sorted({line.strip() for line in lines if line.strip()})


def check_kit_changelog_consistency(
    repo_root: Path,
    *,
    base_ref: str,
    head_ref: str | None = "HEAD",
) -> list[str]:
    """Verify any change under kit/ has a matching CHANGELOG.md update (head_ref=None: worktree)."""
    changed_kit = _changed_kit_files(repo_root, base_ref, head_ref)
    if isinstance(changed_kit, str):
        return [changed_kit]
    if not changed_kit:
        return []

    head_changelog = _read_text_at_ref(repo_root, head_ref, "CHANGELOG.md")
    if head_changelog is None:
        return [f"Changes under kit/ ({', '.join(changed_kit)}) require CHANGELOG.md."]
    base_sections = _parse_changelog_sections(
        _read_text_at_ref(repo_root, base_ref, "CHANGELOG.md") or ""
    )
    head_sections = _parse_changelog_sections(head_changelog)

    base_unreleased = next((b for h, b in base_sections if _is_unreleased(h)), "")
    head_unreleased = next((b for h, b in head_sections if _is_unreleased(h)), None)
    if head_unreleased is not None:
        head_lines = _meaningful_changelog_lines(head_unreleased)
        if Counter(head_lines) - Counter(_meaningful_changelog_lines(base_unreleased)):
            return []

    base_ver = _parse_kit_version_text(
        _read_text_at_ref(repo_root, base_ref, "kit/AGENTS.md") or ""
    )
    head_ver = _parse_kit_version_text(
        _read_text_at_ref(repo_root, head_ref, "kit/AGENTS.md") or ""
    )
    citation_ver = _parse_citation_version_text(
        _read_text_at_ref(repo_root, head_ref, "CITATION.cff") or ""
    )
    base_released = {_release_version(h) for h, _ in base_sections if not _is_unreleased(h)}
    head_released = [(_release_version(h), b) for h, b in head_sections if not _is_unreleased(h)]
    if (
        head_ver is not None
        and head_ver != base_ver
        and citation_ver == head_ver
        and head_released
        and head_released[0][0] == head_ver
        and head_ver not in base_released
        and _meaningful_changelog_lines(head_released[0][1])
    ):
        return []

    return [
        f"Changes under kit/ ({', '.join(changed_kit)}) must add an entry under "
        "'## Unreleased' in CHANGELOG.md (or a new release heading matching bumped "
        "kit/AGENTS.md and CITATION.cff)."
    ]


def check_kit_version_alignment(
    repo_root: Path,
    *,
    expected_version: str | None = None,
) -> list[str]:
    """Verify kit/AGENTS.md, CITATION.cff, and CHANGELOG.md name the same version."""
    problems: list[str] = []
    versions: dict[str, str] = {}

    for label, path, parser in (
        ("kit/AGENTS.md", repo_root / "kit" / "AGENTS.md", parse_kit_version_comment),
        ("CITATION.cff", repo_root / "CITATION.cff", parse_citation_version),
        ("CHANGELOG.md", repo_root / "CHANGELOG.md", parse_newest_changelog_version),
    ):
        if not path.is_file():
            problems.append(f"{label} is missing")
            continue
        try:
            versions[label] = parser(path)
        except (OSError, ValueError) as exc:
            problems.append(f"{label}: {exc}")

    if len(versions) == 3 and len(set(versions.values())) != 1:
        summary = ", ".join(f"{name}={ver!r}" for name, ver in versions.items())
        problems.append(f"Version mismatch across kit metadata: {summary}")
    elif expected_version is not None:
        wrong = {name: ver for name, ver in versions.items() if ver != expected_version}
        if wrong:
            summary = ", ".join(f"{name}={ver!r}" for name, ver in wrong.items())
            problems.append(f"Expected kit metadata version {expected_version!r}, found {summary}")
    return problems


def _walk_tree(root: Path, rel_prefix: str) -> tuple[dict[str, Path], dict[str, Path]]:
    files: dict[str, Path] = {}
    symlinks: dict[str, Path] = {}

    def _visit(directory: Path, prefix: str) -> None:
        for entry in sorted(directory.iterdir(), key=lambda p: p.name):
            rel = f"{prefix}/{entry.name}"
            if entry.is_symlink():
                symlinks[rel] = entry
            elif entry.is_dir():
                _visit(entry, rel)
            else:
                files[rel] = entry

    if root.is_dir() and not root.is_symlink():
        _visit(root, rel_prefix)
    return files, symlinks


def _h2_sections(text: str) -> list[str]:
    """Split text before every line that starts with '## '."""
    return [section for section in re.split(r"(?m)^(?=## )", text) if section]


def _with_approved_drift(kit: str, root: str, tag: str) -> str:
    """Put each approved root section in place of the kit section it differs from."""
    for (approved_tag, heading), sha256 in _APPROVED_SECTION_DRIFT.items():
        start = f"## {heading}\n"
        found = [section for section in _h2_sections(root) if section.startswith(start)]
        if (
            approved_tag == tag
            and len(found) == 1
            and hashlib.sha256(found[0].encode("utf-8")).hexdigest() == sha256
        ):
            kit = "".join(found[0] if s.startswith(start) else s for s in _h2_sections(kit))
    return kit


def _check_agents_md(root: str, kit: str, tag: str) -> list[str]:
    """Verify that root AGENTS.md is the kit's text with only the project parts filled in.

    This compares text and does not interpret Markdown: what a project writes in its own
    parts is not judged.
    """
    opening, *blocks = _PROJECT_TEXT_RE.split(_with_approved_drift(kit, root, tag))
    if opening or len(blocks) != 2 + len(_PROJECT_HEADINGS):
        return [f"Cannot find the project parts of kit/AGENTS.md at {tag}"]

    root_lines = root.split("\n")
    problems: list[str] = []
    for block in blocks:
        sections = _h2_sections(block)
        for section, following in zip(sections, [*sections[1:], ""], strict=True):
            heading, next_heading = section.split("\n", 1)[0], following.split("\n", 1)[0]
            label = f"AGENTS.md: section {heading.removeprefix('## ')!r}"
            count = root_lines.count(heading)
            if count != 1:
                problems.append(
                    f"{label} occurs {count} times"
                    if count
                    else f"{label} is missing (expected from kit/AGENTS.md at {tag})"
                )
                continue
            if following and root_lines.count(next_heading) == 1:
                section += f"{next_heading}\n"
            if f"\n{section}" not in root:
                problems.append(f"{label} differs from kit/AGENTS.md at {tag}")
    if problems:
        return problems

    # Every section is there once. Check the order of the blocks and the text between them.
    end = 0
    for index, block in enumerate(blocks):
        start = root.find(f"\n{block}", max(end - 1, 0)) + 1
        if start == 0:
            return [f"AGENTS.md: sections are not in the order of kit/AGENTS.md at {tag}"]
        if index == 1 and not _PROJECT_RULES_RE.fullmatch(root, end, start):
            problems.append(
                "AGENTS.md: section 'Rules' has text after rule 10 that is not a rule "
                "numbered 11 or higher"
            )
        end = start + len(block)
    if end != len(root):
        last = _h2_sections(blocks[-1])[-1].split("\n", 1)[0].removeprefix("## ")
        problems.append(f"AGENTS.md: section {last!r} differs from kit/AGENTS.md at {tag}")
    return problems


def check_pinned_copy(repo_root: Path) -> list[str]:
    """Verify the root kit copy matches kit/ at the pinned version tag (ADR-0004).

    Covers .agents/, .claude/skills/, CLAUDE.md and the kit-derived sections of AGENTS.md.
    """
    try:
        tag = f"v{parse_kit_version_comment(repo_root / 'AGENTS.md')}"
        root_agents_md = (repo_root / "AGENTS.md").read_bytes().decode("utf-8")
    except (OSError, ValueError) as exc:
        return [f"Cannot read pinned kit version from AGENTS.md: {exc}"]
    if not re.search(rf"<!--\s*tetrafoundry\s+kit\s+{re.escape(tag)}(?=\s|-->)", root_agents_md):
        return [f"The version comment in AGENTS.md does not name exactly {tag!r}"]

    if (
        run_git(
            repo_root, "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}", check=False
        ).returncode
        != 0
    ):
        return [f"Pinned kit tag {tag!r} does not exist in repository"]

    archive_proc = run_git(
        repo_root,
        "archive",
        tag,
        "--",
        "kit/.agents",
        "kit/.claude/skills",
        "kit/AGENTS.md",
        "kit/CLAUDE.md",
        check=False,
        text=False,
    )
    if archive_proc.returncode != 0:
        err = archive_proc.stderr.decode("utf-8", errors="replace").strip()
        return [f"Failed to read the kit files at {tag!r}: {err}"]

    exp_files: dict[str, bytes] = {}
    exp_links: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(archive_proc.stdout)) as archive:
        for member in archive.getmembers():
            rel = member.name.removeprefix("kit/")
            if not rel.startswith((".agents/", ".claude/skills/", "AGENTS.md", "CLAUDE.md")):
                continue
            if member.issym():
                exp_links[rel] = member.linkname
            elif member.isfile() and (fh := archive.extractfile(member)) is not None:
                exp_files[rel] = fh.read()

    kit_agents_md = exp_files.pop("AGENTS.md", b"").decode("utf-8")

    problems: list[str] = []
    if not kit_agents_md:
        problems.append(f"No regular file kit/AGENTS.md at tag {tag!r}")
    if "CLAUDE.md" not in exp_files:
        problems.append(f"No regular file kit/CLAUDE.md at tag {tag!r}")
    if not any(r.startswith(".agents/") for r in exp_files):
        problems.append(f"No files found under kit/.agents/ at tag {tag!r}")
    if not any(r.startswith(".claude/skills/") for r in exp_links):
        problems.append(f"No symlinks found under kit/.claude/skills/ at tag {tag!r}")
    for rel_dir in (".agents", ".claude/skills"):
        d = repo_root / rel_dir
        if not d.is_dir() or d.is_symlink():
            problems.append(f"{rel_dir}/ is missing or not a directory")
    if problems:
        return problems

    ignored_args = ("ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--")
    ignored_proc = run_git(repo_root, *ignored_args, ".agents", ".claude/skills", check=False)
    ignored = set(ignored_proc.stdout.split("\0")) if ignored_proc.returncode == 0 else set()
    af, al = _walk_tree(repo_root / ".agents", ".agents")
    cf, cl = _walk_tree(repo_root / ".claude" / "skills", ".claude/skills")
    act_files = {rel: path for rel, path in {**af, **cf}.items() if rel not in ignored}
    act_links = {rel: path for rel, path in {**al, **cl}.items() if rel not in ignored}
    claude_md = repo_root / "CLAUDE.md"
    if claude_md.is_symlink():
        act_links["CLAUDE.md"] = claude_md
    elif claude_md.is_file():
        act_files["CLAUDE.md"] = claude_md

    for rel, exp_bytes in sorted(exp_files.items()):
        if rel in act_links:
            problems.append(f"{rel}: expected regular file, found symlink")
        elif rel not in act_files:
            problems.append(f"{rel}: missing file (expected from {tag})")
        elif act_files[rel].read_bytes() != exp_bytes:
            problems.append(f"{rel}: content differs from {tag}")

    for rel, exp_target in sorted(exp_links.items()):
        if rel in act_files:
            problems.append(f"{rel}: expected symlink to {exp_target!r}, found regular file")
        elif rel not in act_links:
            problems.append(f"{rel}: missing symlink (expected {exp_target!r} from {tag})")
        elif (act_target := os.readlink(act_links[rel])) != exp_target:
            problems.append(
                f"{rel}: symlink target {act_target!r} differs from {exp_target!r} at {tag}"
            )
        else:
            try:
                act_links[rel].resolve(strict=True)
            except OSError:
                problems.append(f"{rel}: broken symlink target {act_target!r}")

    for rel in sorted(set(act_files) - set(exp_files) - set(exp_links)):
        problems.append(f"{rel}: unexpected extra file not present in {tag}")
    for rel in sorted(set(act_links) - set(exp_links) - set(exp_files)):
        problems.append(f"{rel}: unexpected extra symlink not present in {tag}")

    return problems + _check_agents_md(root_agents_md, kit_agents_md, tag)


def check_license_checksums(repo_root: Path) -> list[str]:
    """Verify SHA-256 checksums of LICENSE and LICENSE-KIT."""
    problems: list[str] = []
    for filename, expected_sha in EXPECTED_LICENSE_SHA256.items():
        path = repo_root / filename
        if not path.is_file():
            problems.append(f"{filename} is missing")
            continue
        actual_sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            problems.append(
                f"{filename} SHA-256 mismatch: expected {expected_sha}, got {actual_sha}"
            )
    return problems
