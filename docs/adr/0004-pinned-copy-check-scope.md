# ADR-0004: Clarify pinned-copy check scope in design section 4

Status: Accepted
Date: 2026-12-10
Decision issue: #28
Raised by: M1 gate finding GA11 (`docs/reviews/M1.md`)

## Context

`docs/design.md` section 4 ("Protected paths", line 113) currently reads:

| Path | What must not change | Check |
| --- | --- | --- |
| Root `.agents/`, `.claude/`, kit-derived sections of root `AGENTS.md` | That they equal `kit/` of the release named in the root version comment | Pinned-copy test: `git diff <tag> -- kit/.agents` against the root `.agents` is empty |

There is a mismatch both within row 4 itself and between row 4 and the M1 implementation in `tests/_repo_checks.py:292-372` (`check_pinned_copy`, called by `tests/test_pinned_copy.py::test_m1_pinned_copy_matches_tag`):

1. **Automated check vs. Check column:** `check_pinned_copy` extracts `git archive <tag> -- kit/.agents kit/.claude/skills` (`tests/_repo_checks.py:303`) and verifies every regular file under root `.agents/` and every symlink under root `.claude/skills/` against `<tag>` (ignoring git-ignored files). Row 4's Check column mentions only `.agents`.
2. **Root `AGENTS.md` and `CLAUDE.md` are not checked automatically:** `check_pinned_copy` does not check root `CLAUDE.md` (copied from `kit/CLAUDE.md`, containing `@AGENTS.md`) or the kit-derived sections of root `AGENTS.md`. Root `AGENTS.md` rule 13 forbids editing kit-derived sections outside a kit-update pull request, while explicitly allowing project sections (the opening, rules 11–13, `Checks`, `Protected paths`, `Lessons`) to change through normal pull requests.
3. **Current repository state on `main`:** Comparing `v0.1.0:kit/CLAUDE.md` against root `CLAUDE.md` shows zero diff, and comparing `v0.1.0:kit/AGENTS.md` against root `AGENTS.md` shows that every kit-derived section (`## How work flows`, `## Skills`, `## Rules` items 1–10, `## Orchestration`, `## Reviewers`, `## Merging`, `## Conventions on GitHub`, `## Stop and ask`, `## Sandboxes`) is byte-for-byte identical to `v0.1.0:kit/AGENTS.md`. Every difference lies inside the five project sections named in rule 13.
4. **M1 acceptance criterion A3** (`docs/roadmap.md:12`; `docs/plans/M1.md:28`) only requires the pinned-copy test to fail when any file under root `.agents/` differs from `kit/.agents/` at the pinned tag, and `WORKFLOW.md:294-296` notes that `AGENTS.md` is merged by hand when updating a project to a newer kit release.

Because row 4's Path column names kit-derived sections of root `AGENTS.md` (and omits `CLAUDE.md`) while its Check column names only `.agents` and the test covers `.agents/` and `.claude/skills/`, reviewers cannot tell whether `check_pinned_copy` has a missing check or whether root `AGENTS.md` and `CLAUDE.md` are intentionally left to code review.

## Options

1. **Keep the design as written.** Leave `docs/design.md` section 4 row 4 unchanged, and leave `check_pinned_copy` checking `.agents/` and `.claude/skills/` only.
   - *Cost and consequences:* Zero edits now, but the internal contradiction in row 4 remains unresolved. Future reviews and gates will continue flagging the gap between the Path column (`kit-derived sections of root AGENTS.md`), the Check column (`.agents` only), and `check_pinned_copy` (`.agents/` and `.claude/skills/`).
2. **Clarify `docs/design.md` section 4 row 4 to document the split between automated testing and review.** State that `check_pinned_copy` verifies root `.agents/` and `.claude/skills/` against `kit/` at `<tag>`, while root `CLAUDE.md` and the kit-derived sections of root `AGENTS.md` are protected by rule 13 and verified in review.
   - *Cost and consequences:* Documentation-only change to `docs/design.md` section 4 row 4 (and matching clarification in root `AGENTS.md` Protected paths row 4). Zero code changes; matches M1 A3 and avoids Markdown section-parsing logic in `tests/_repo_checks.py`. Trade-off: an accidental edit to a kit-derived section of root `AGENTS.md` (which agents already edit for `Checks`, `Protected paths`, and `Lessons`) or to `CLAUDE.md` is caught only by review, not by `quick`/`full` tests.
3. **Extend `docs/design.md` section 4 row 4 and `check_pinned_copy` to verify root `CLAUDE.md` and the kit-derived sections of root `AGENTS.md` against `<tag>`.** Keep verifying `.agents/` and `.claude/skills/`, add an exact comparison of root `CLAUDE.md` against `kit/CLAUDE.md` at `<tag>`, and verify that every `##` section of `kit/AGENTS.md` at `<tag>` except the project sections enumerated in rule 13 (opening before the first `##`, rules numbered `11+` under `## Rules`, `## Checks`, `## Protected paths`, `## Lessons`) matches root `AGENTS.md` verbatim.
   - *Cost and consequences:* Mechanically enforces rule 13 in every `quick`/`full` run, catching accidental edits to kit-derived rules or workflow sections in root `AGENTS.md` immediately. Because it compares every kit `##` section outside the fixed project-section allow-list, future kit sections (such as `## Exploration` in `0.2.0` and `## Runs` in `0.3.0`) are checked automatically once the root copy updates to that tag. Requires one small follow-up task (~50–80 lines in `tests/_repo_checks.py` and `tests/test_pinned_copy.py`, plus updating root `AGENTS.md` Protected paths row 4) and assumes kit-derived sections in root `AGENTS.md` remain verbatim copies of `kit/AGENTS.md` at `<tag>` (which is already true today).

## Recommendation

Accept **Option 3**. Because agents routinely edit root `AGENTS.md` for project sections (`Checks`, `Protected paths`, `Lessons`) and every kit-derived section in root `AGENTS.md` (as well as `CLAUDE.md`) already matches `v0.1.0:kit/` byte-for-byte, extending `check_pinned_copy` makes rule 13 mechanically enforceable with a small, self-contained check and no ambiguity. If the maintainer prefers zero code churn and wants to keep `AGENTS.md` and `CLAUDE.md` verification purely in review, **Option 2** is the clean documentation-only alternative.

## Changes if accepted

- Design sections: `docs/design.md` section 4 ("Protected paths", row 4, line 113) —
  - Under Option 3: include root `CLAUDE.md` in the Path column and state in the Check column that the pinned-copy test verifies root `.agents/`, `.claude/skills/`, `CLAUDE.md`, and the kit-derived sections of root `AGENTS.md` against `kit/` at the tag in the root version comment, marked `(ADR-0004)`.
  - Under Option 2: include root `CLAUDE.md` in the Path column and state in the Check column that the pinned-copy test verifies root `.agents/` and `.claude/skills/` against `kit/` at `<tag>`, while root `CLAUDE.md` and the kit-derived sections of root `AGENTS.md` are checked in review, marked `(ADR-0004)`.
- Interfaces and tests:
  - Under Option 3: extend `tests/_repo_checks.py::check_pinned_copy` and `tests/test_pinned_copy.py` to check root `CLAUDE.md` and kit-derived sections of root `AGENTS.md` against `<tag>` (with fixture tests for drift in both), and update root `AGENTS.md` Protected paths row 4 (a project section per rule 13) to describe the full scope.
  - Under Option 2: update root `AGENTS.md` Protected paths row 4 to reflect the test/review split; no Python test changes.
- Plans and tasks affected: none in M1 (A3 remains satisfied); independent of M2/M3 feature tasks.
- New tasks:
  - Under Option 3: one small follow-up task (before or alongside M2) to extend `tests/_repo_checks.py::check_pinned_copy`, add fixture tests in `tests/test_pinned_copy.py`, and update root `AGENTS.md` Protected paths row 4.
  - Under Option 2: none (or a one-line PR updating root `AGENTS.md` Protected paths row 4).

## Decision

Accepted (Option 3), 2026-12-10, said to the agent in a session:

> "ADR1-4 accepted as recommended."
