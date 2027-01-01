# ADR-0008: Cover every pull request in the digest records

Status: Accepted
Date: 2027-01-01
Decision issue: #69
Raised by: planning M3 (`docs/plans/M3.md`)

## Context

Two statements of the design do not give the digest what section 13 asks for.

1. **Most pull requests outside the task flow are missing from the records.**
   - Section 13 ("Behaviour and invariants") lists "merged or ready pull requests routed to main" and "pull requests by bots grouped", and puts pull requests that are ready for review in `needs_you`.
   - Section 9 ("Interface") gives `refinery.records/1` no place for them. A pull request appears only as `tasks[].pr`, for an issue labelled `task`, or as `decisions[].pr`, for an `ADR-` title (ADR-0006). `collect_github` in `extensions/refinery/src/refinery/collect.py` follows this.
   - In this repository, pull requests #60, #64, #65, #67 and #68 would appear nowhere in a digest. Pull requests by bots never close a task issue, so the group "Routine" could never list one.
   - Section 10 resolves `pr:<n>` handles in the records, so a claim about such a pull request could not be checked either.

2. **A repository without CI has no ready pull requests.**
   - Section 13 lists pull requests "that are ready for review (not draft, checks passing)". Section 9 gives `checks` the value `none` when a pull request has no checks.
   - Read literally, a ready pull request in a repository without CI never reaches `needs_you`. This repository is one.

## Options

1. **Keep the design as written.**
   - *Cost and consequences:* No change. The digest covers task and ADR pull requests only, "Routine" stays empty, and repositories without CI never show a pull request that waits for the maintainer.

2. **Add a list `pulls` to `refinery.records/1`, and count `none` as not blocking (recommended).**
   - Section 9 gains, beside `decisions`:
     `"pulls": [{"number": int, "title": str, "bot": bool, "state": "open"|"closed"|"merged", "draft": bool, "ready": bool, "merged_at": str|null, "checks": "pass"|"fail"|"pending"|"none", "summary": refinery.summary/1, "updated": str}]`
   - `pulls` holds every pull request that is not the `pr` of a task or of a decision, so none is listed twice. `--since` applies to it as to tasks.
   - `bot` comes from `author.is_bot` of `gh pr list`. The author's name is not recorded.
   - The description comes from the same list call, so the limit of one list call per object type holds.
   - Section 13 reads "not draft, checks passing or none configured". The line in `needs_you` says when there are no checks.
   - *Cost and consequences:* About 150 lines in `collect.py` and `claims.py`, with changed fixtures. Consumers that want every pull request read three places. The list call returns more data.

3. **Put every pull request in `pulls`, and only its number in tasks and decisions.**
   - *Cost and consequences:* One place to read, and a cleaner schema. It breaks `refinery.records/1` for the M2 code, its fixtures and section 22, and needs `refinery.records/2`.

## Recommendation

Accept **Option 2**. It adds what section 13 needs without changing any existing field, and costs no further requests to GitHub.

## Changes if accepted

- Design sections:
  - Section 9, "Interface": add `pulls` as in Option 2. "Behaviour and invariants": which pull requests it holds, the source of `bot`, and that `--since` applies.
  - Section 10, "Behaviour and invariants": `pr:` also resolves against `pulls`.
  - Section 13, "Behaviour and invariants": the ready condition in `needs_you` becomes "not draft, checks passing or none configured".
- Interfaces and tests:
  - `collect.py` (`collect_github`) and `claims.py` (`validate_records`, `pr:` handles), with the `collect_github` fixtures and tests. `validate_records` accepts records without `pulls`.
  - A row for ADR-0008 in `docs/adr/README.md`.
- Plans and tasks affected: M3.T1 in `docs/plans/M3.md`. No change to the roadmap.
- New tasks: none. M3.T1 includes the work.

## Decision

Accepted (Option 2), 2027-01-01, said to the agent in a session:

> "yes" (answering "Do you accept ADR-0008 with Option 2, and shall I merge PR #70 and PR #71 and create the M3 issues?")
