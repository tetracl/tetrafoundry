# ADR-0006: Separate decision issue/PR state in `refinery.records/1` and clarify `file:` handle scope with `--repo`

Status: Accepted
Date: 2026-12-17
Decision issue: #57
Raised by: M2 gate findings `GR18` and `GA16` (`docs/reviews/M2.md`)

## Context

The M2 gate review (`docs/reviews/M2.md`, PR `#53`) identified two design gaps that affect M3 (`digest`) and M4 (`codemap` / atlas) planning and implementation:

1. **Merged `decisions` records hide separate issue and ADR PR state (`GR18`):**
   - `docs/design.md` section 9 ("Interface", lines 336–337) defines:
     `"decisions": [{"issue": int|null, "adr": str|null, "title": str, "state": "open"|"closed"}]`.
   - Under M2 (`docs/plans/M2.md` Decisions for `#40`, implemented in `extensions/refinery/src/refinery/collect.py`), when an `ADR-NNNN` pull request closes a `decision` issue, the collector merges them into one record with `"state": "open" if (issue["state"] == "open" or _pr_state(pr) == "open") else "closed"` and omits the PR number, draft flag, and individual issue/PR states.
   - However, `docs/design.md` section 13 ("Behaviour and invariants", lines 521–526) requires `tf-refinery digest data` (`needs_you`) to distinguish:
     - open issues labelled `decision`;
     - open pull requests whose title starts with `ADR-`;
     - tasks whose only open blockers are `decision` issues.
   - With a single OR'd `"state"` and no PR metadata, M3 `digest data` cannot tell whether a merged record has an open `decision` issue, an open `ADR-` PR (or draft PR), or both, nor cite `pr:<n>` for an open `ADR-` pull request.

2. **Uncited `file:` handles vs. convention 3.6 git-only repository reads (`GA16`):**
   - `docs/design.md` section 3.6 (lines 78–80) states: *"Refinery reads GitHub only through the `gh` command and repositories only through `git`."*
   - `docs/design.md` section 10 (lines 401–403) states: *"A handle resolves when its target exists: ... `file:` at the cited commit, `fig:` on disk."*
   - In M2 (`docs/plans/M2.md` Decisions for `#42` `F-F5`, implemented in `claims.py` and `distill.py`), `check-claims` and `distill` have no `--repo` flag; `base_dir` defaults to the draft or candidates file's parent directory, `commit:` checks git only when `base_dir/.git` exists, `file:` with a cited commit checks only that commit via `git`, and uncited `file:` checks `base_dir` directly on disk (which can match untracked repository files when a draft sits inside a checkout). M2 explicitly deferred `--repo` to a M3/M4 ADR.

## Options

1. **Keep the design as written.**
   - *Cost and consequences:* Leaves M3 `digest data` unable to separate open `decision` issues from open `ADR-` PRs (or cite `ADR-` PR numbers) without re-querying GitHub or breaking section 9's schema. Leaves section 3.6 contradicting M2's uncited `file:` disk checks and leaves `check-claims`/`distill` without a way to verify repository `commit:`/`file:` handles when drafts live outside a git checkout (such as in a vault or temporary staging directory in M3/M4).

2. **Extend merged `decisions` records with `issue_state` and `pr`, and clarify git-only `--repo` vs. local draft/bundle `file:` scope (recommended).**
   - **Section 9 (`GR18`):** Keep one merged record per decision/ADR pair, extending each entry in `decisions` to:
     `{"issue": int|null, "issue_state": "open"|"closed"|null, "adr": str|null, "pr": {"number": int, "state": "open"|"closed"|"merged", "draft": bool} | null, "title": str, "state": "open"|"closed"}`.
     - `issue_state` is `"open"` or `"closed"` when `issue` is non-null, and `null` when `issue` is `null`.
     - `pr` carries the linked `ADR-` pull request metadata (or `null` when no `ADR-` PR exists).
     - `state` remains `"open"` when either `issue_state == "open"` or `pr` is open, else `"closed"` (preserving backward compatibility for callers checking aggregate decision status).
   - **Sections 3.6, 10, and 12 (`GA16`):**
     - Clarify that convention 3.6's git-only rule governs all **repository** reads.
     - Add optional `[--repo <dir>]` to `tf-refinery check-claims` (section 10) and `tf-refinery distill` (section 12). When `--repo` is given, `commit:` handles and repository `file:` handles (those paired with a cited `commit:`) are verified strictly through `git` against `--repo` (never reading working-tree or untracked files in `--repo`).
     - Scope uncited `file:` handles (no `commit:` in the same sentence/evidence list) strictly to local draft/bundle assets under the draft/candidates directory (never resolving arbitrary untracked files inside a git repository passed via `--repo`, or when the draft directory is a git checkout).
   - *Cost and consequences:* Gives M3 `digest data` exact visibility into open `decision` issues, open `ADR-` PRs, and `pr:<n>` handles while preserving merged decision records and aggregate `state`. Resolves the §3.6 vs. §10 tension cleanly for M3 digests and M4 atlases (where drafts live outside the target project checkout). Requires updating `collect.py` + M2 collector fixtures/tests in an M3 task and adding `--repo` + git-checkout guard to `claims.py`/`distill.py`/`cli.py` in M3/M4.

3. **Unmerge `decisions` into separate issue/PR entries and require `git` for all `file:` handles.**
   - *Cost and consequences:* Emitting separate records for linked `decision` issues and `ADR-` PRs complicates downstream deduplication in digests and breaks M2's merged-decision decision and fixture expectations. Disallowing all non-git `file:` resolution breaks standalone drafts/bundles referencing local generated artifacts outside a git repo (including M2 fixture `A6`).

## Recommendation

Accept **Option 2**. It preserves merged decision records while giving M3 `needs_you` exact issue and PR visibility (`issue_state`, `pr`), cleanly separates git-backed repository verification (`--repo`) from local draft/bundle assets under convention 3.6, and avoids breaking M2's standalone draft fixtures.

*(Directional alignment given by the maintainer in session on 2026-12-17: Option 2 recommended for both `GR18` and `GA16`.)*

## Changes if accepted

- Design sections:
  - `docs/design.md` section 3.6 (lines 78–80): clarify that git-only reads apply to repository contents, while local draft/bundle assets and figures are read from their explicit input directories, marked `(ADR-0006)`.
  - `docs/design.md` section 9 ("Interface", lines 336–337): update `decisions` entry schema to include `"issue_state": "open"|"closed"|null` and `"pr": {"number": int, "state": "open"|"closed"|"merged", "draft": bool} | null` alongside `"issue"`, `"adr"`, `"title"`, and `"state"`, marked `(ADR-0006)`.
  - `docs/design.md` section 10 ("Interface" and "Behaviour and invariants", lines 386–403): add optional `[--repo <dir>]` to `tf-refinery check-claims`, specify that `commit:` and commit-cited `file:` handles read `--repo` strictly through `git`, and specify that uncited `file:` handles resolve only local draft/bundle assets (never untracked files inside a git repository), marked `(ADR-0006)`.
  - `docs/design.md` section 12 ("Interface", lines 470–471): add optional `[--repo <dir>]` to `tf-refinery distill`, marked `(ADR-0006)`.
  - `docs/design.md` section 13 ("Behaviour and invariants", lines 521–526): note that `needs_you` reads `decisions[].issue_state` for open `decision` issues and `decisions[].pr` for open `ADR-` pull requests, marked `(ADR-0006)`.
- Interfaces and tests:
  - Add a row for `ADR-0006` in `docs/adr/README.md`.
  - Update `extensions/refinery/src/refinery/collect.py`, `claims.py` (`validate_records`), and M2 `collect_github` fixtures/tests when implementing the M3 task.
  - Update `extensions/refinery/src/refinery/cli.py`, `claims.py`, `distill.py`, and tests for `[--repo <dir>]` and the untracked-repo-file guard when implementing M3/M4.
- Plans and tasks affected:
  - M3 (`Digest`) planning (`docs/plans/M3.md`) and M4 (`Code atlas`) planning (`docs/plans/M4.md`).
- New tasks:
  - M3 task: extend `collect_github` `decisions` schema (`issue_state`, `pr`) and update `validate_records` + fixtures before `digest data`.
  - M3/M4 task: add optional `[--repo <dir>]` to `check-claims` and `distill` and forbid uncited `file:` from resolving untracked files inside a git repository.

## Decision

Accepted (Option 2), 2026-12-18, said to the agent in a session:

> "1" (selecting option 1: "Mark ADR-0006 (Option 2) Accepted and apply its edits to docs/design.md and docs/adr/README.md in a second commit on PR #61 — and also mark ADR-0005 (Option 2) Accepted and apply its §§10/12 edits — then wait for your OK to merge")
