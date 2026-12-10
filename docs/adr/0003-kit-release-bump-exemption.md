# ADR-0003: Document release-bump exemption in design section 4

Status: Accepted
Date: 2026-12-10
Decision issue: #28
Raised by: M1 gate finding GA10 (`docs/reviews/M1.md`; related note GR8)

## Context

`docs/design.md` section 4 ("Protected paths", line 110) states:

| Path | What must not change | Check |
| --- | --- | --- |
| `kit/` | Anything, without a matching entry under "Unreleased" in `CHANGELOG.md` | The kit consistency test of section 5 fails if a pull request changes `kit/` and not `CHANGELOG.md` |

This rule cannot be satisfied literally by a kit release-preparation pull request (such as M1.T5, PR `#24`, preparing kit `0.2.0`, or the planned M5 task preparing kit `0.3.0`). Per `WORKFLOW.md` ("Versions and releases", lines 316–318) and `docs/plans/M1.md` T5 (lines 139–153), preparing a kit release edits `kit/AGENTS.md` (bumping its version comment), updates `CITATION.cff`, and moves the existing entries under `## Unreleased` in `CHANGELOG.md` under a new released version heading (leaving `## Unreleased` empty). Because `## Unreleased` loses entries instead of gaining one, a strict check requiring a new entry under `## Unreleased` would reject every release pull request.

To accommodate release pull requests, M1.T1 implemented a release-bump exemption in `tests/_repo_checks.py:206-226` (`check_kit_changelog_consistency`) and tested it in `tests/test_kit_consistency.py:78-128`. A diff modifying `kit/` passes without a new `## Unreleased` entry when all of the following hold:

- `kit/AGENTS.md` changes its version comment to a version `V` different from the base ref;
- `CITATION.cff` names `V`;
- the newest released heading in `CHANGELOG.md` names `V`, `V` was not already released in the base ref, and that new release section has at least one meaningful line.

Root `AGENTS.md` (Protected paths row 1, updated during M1 gate `GA8`) already summarises this as ``(`CHANGELOG.md` entry under "Unreleased" or matching release bump)``. M1 gate note `GR8` (`docs/reviews/M1.md:71`) also observed that the current release-bump branch in `tests/_repo_checks.py:206-226` permits any change under `kit/` once the version bump aligns across the three files (rather than restricting the changed `kit/` file set to `kit/AGENTS.md` only); `GR8` was accepted at the M1 gate and tracked alongside `GA10`.

## Options

1. **Keep the design as written.** Require every pull request touching `kit/` to add a new entry under `## Unreleased` in `CHANGELOG.md`, and remove the release-bump branch from `tests/_repo_checks.py` and `tests/test_kit_consistency.py`.
   - *Cost and consequences:* Breaks the documented release workflow (`WORKFLOW.md:316-318`) and M5's kit `0.3.0` release pull request. A release pull request could pass only by leaving a dummy bullet under `## Unreleased` or bypassing its own check (violating kit rule 3).
2. **Add the release-bump exemption to `docs/design.md` section 4 row 1 (matching current `tests/_repo_checks.py` behaviour).** State that a change under `kit/` requires either a new entry under `## Unreleased` in `CHANGELOG.md` or a matching release bump where `kit/AGENTS.md`, `CITATION.cff`, and a new non-empty top release heading in `CHANGELOG.md` all advance together to the same new version.
   - *Cost and consequences:* Aligns `docs/design.md` section 4 with `tests/_repo_checks.py:206-226`, `tests/test_kit_consistency.py`, root `AGENTS.md`, `WORKFLOW.md`, and M5 (kit `0.3.0`). Zero code changes required. Retains the `GR8` property that other `kit/` files edited in a release-bump PR pass the check as long as the new release heading is non-empty and versions align; review remains responsible for checking that any such edits are documented in the release heading.
3. **Add a narrower release-bump exemption restricted to `kit/AGENTS.md` version-comment-only changes.** Update `docs/design.md` section 4 row 1 and narrow `tests/_repo_checks.py:206-226` so the release-bump exemption applies only when `kit/AGENTS.md` is the sole modified file under `kit/` and only its version comment line changed.
   - *Cost and consequences:* Automatically prevents undocumented `kit/` feature or wording edits from piggybacking on a release-bump PR (closing `GR8` in code). Requires a follow-up code and test task touching protected-path verification (`tests/_repo_checks.py`, `tests/test_kit_consistency.py`), and would reject a release PR if a future kit version ever adds a second version-stamped file under `kit/`.

## Recommendation

Accept **Option 2**. It resolves the direct contradiction between `docs/design.md` section 4 row 1 and the release workflow (`WORKFLOW.md`, M1.T5, M5), matches the M1 gate acceptance of `GR8` and the already-tested implementation in `tests/_repo_checks.py`, and needs no code changes. If stricter mechanical enforcement of `GR8` is desired later, Option 3 remains a clean, self-contained refinement.

## Changes if accepted

- Design sections: `docs/design.md` section 4 ("Protected paths", row 1, line 110) — update the "What must not change" and "Check" cells to include the release-bump exemption (new non-empty release heading in `CHANGELOG.md` matching bumped `kit/AGENTS.md` version comment and `CITATION.cff`), marked `(ADR-0003)`.
- Interfaces and tests: none under Option 2 (`tests/_repo_checks.py:206-226` and `tests/test_kit_consistency.py:78-128` already implement and test this rule). Under Option 3, `tests/_repo_checks.py` (`check_kit_changelog_consistency`) and `tests/test_kit_consistency.py` would be narrowed to `kit/AGENTS.md` version-comment-only diffs.
- Plans and tasks affected: `docs/plans/M1.md` T1/T5 (already aligned); M5 kit `0.3.0` release task.
- New tasks: none under Option 2 (one small follow-up task for `tests/_repo_checks.py` and `tests/test_kit_consistency.py` if Option 3 is chosen instead).

## Decision

Accepted (Option 2), 2026-12-10, said to the agent in a session:

> "ADR1-4 accepted as recommended."
