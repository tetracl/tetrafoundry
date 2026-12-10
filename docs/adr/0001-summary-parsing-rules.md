# ADR-0001: Codify refinery.summary/1 parsing rules in design section 5

Status: Accepted
Date: 2026-12-10
Decision issue: #28
Raised by: M1 gate finding GA9 (`docs/reviews/M1.md`)

## Context

`docs/design.md` section 5 ("Kit change K1: task summary in every pull request", lines 145–157) specifies the four K1 headings, the 600-character trimmed limit, `"None."` as a valid body, and that:

> The parser matches headings exactly. Heading text in another case, at another level or in another order is reported as missing. It never guesses.

During M1.T2 (PR `#21`) and M1 gate triage (`GR3`, PR `#26`), implementing `tf-refinery parse-summary` and writing the kit K1 instructions surfaced seven concrete parsing and layout rules that section 5 left unspecified. All seven were decided with the maintainer during M1 (recorded in `docs/plans/M1.md` Decisions, lines 194–198 and 204) and implemented in `extensions/refinery/src/refinery/summary.py`, `kit/.agents/skills/implement-task/SKILL.md`, and `kit/AGENTS.md`:

1. **Strict literal heading syntax** (`summary.py:18-20,204`; `M1.md:198`): a K1 heading must be the exact literal line `## <title>` ignoring only trailing spaces and tabs (no leading indentation, extra internal spaces, trailing `#`, or punctuation).
2. **Section termination on any ATX heading** (`summary.py:21,215-217`; `M1.md:197`): any ATX heading (`#`–`######`, up to 3 leading spaces) outside fenced code blocks and HTML comments ends the current K1 section, so subheadings cannot appear inside a K1 section body.
3. **Fenced code blocks and HTML comments** (`summary.py:24-25,74-90,113-132,166-202`; `M1.md:204`; `docs/reviews/M1.md` `GR3`): lines inside fenced code blocks (`` ``` `` or `~~~`, including list/blockquote-prefixed fences) and HTML comments (`<!-- ... -->`) are ignored for heading detection. Non-fenced HTML comments inside a K1 section body are stripped before trimming and before `empty` / 600-character `too_long` checks, while fenced lines are kept verbatim.
4. **Out-of-order headings via LIS** (`summary.py:93-110,222-229`; `M1.md:195`): when present K1 headings appear out of canonical order, the parser keeps the longest strictly increasing subsequence in canonical order (breaking equal-length ties by the lexicographically smallest tuple of canonical indices) and reports only the headings outside that subsequence as `missing`.
5. **Duplicate headings keep first** (`summary.py:207-213`; `M1.md:196`): a duplicate K1 heading closes the active section and is ignored; the first occurrence is kept and no new `duplicate` problem kind is added to `refinery.summary/1`.
6. **Trailing standalone agent-session footer stripped** (`summary.py:10,135-143`; `M1.md:194`): after stripping non-fenced HTML comments and trailing blank lines, a final standalone non-fenced `*Posted by an agent session.*` line is stripped before trimming and before `empty` / `too_long` checks. (Handling of any text appended *after* that footer is decided separately in ADR-0002 / `GR6`.)
7. **Placement of non-summary PR and exploration sections** (`kit/.agents/skills/implement-task/SKILL.md:65-67`; `kit/AGENTS.md:98-100`): other PR description or exploration closing-comment parts must appear before the four summary sections, or each under its own ATX heading, so no plain text follows a summary section except the agent-session footer.

Because these rules live only in `docs/plans/M1.md` Decisions and code, `docs/design.md` section 5 is no longer the single authoritative specification for M2 (`collect github`, which embeds `refinery.summary/1` in every `TaskRecord`) and M3 (`digest`).

## Options

1. **Keep the design as written.** Leave `docs/design.md` section 5 at its current high-level summary and keep the seven detailed rules recorded only in `docs/plans/M1.md`, `summary.py`, and the kit files.
   - *Cost and consequences:* No documentation edits now, but `docs/design.md` remains incomplete as the source of truth for `refinery.summary/1`. Later milestones (M2, M3) and future reviewers checking code against design section 5 will repeatedly flag these rules as undocumented deviations or re-litigate edge cases already decided in M1.
2. **Add the seven M1 parsing and layout rules to `docs/design.md` section 5.** Record all seven rules concisely under `docs/design.md` section 5 ("Behaviour and invariants"), matching the already-decided and tested M1 implementation (and cross-referencing ADR-0002 if accepted for post-footer attribution).
   - *Cost and consequences:* Small documentation-only update to `docs/design.md` section 5 once accepted (plus an entry in `docs/adr/README.md`). No code, schema, or kit changes are required because `summary.py`, `extensions/refinery/tests/test_parse_summary.py`, `kit/.agents/skills/implement-task/SKILL.md`, and `kit/AGENTS.md` already implement and test all seven rules.

## Recommendation

Accept **Option 2**. All seven rules were explicitly decided by the maintainer during M1, are covered by unit tests in `extensions/refinery/tests/test_parse_summary.py`, and define the exact contract M2 (`collect github`) and M3 (`digest`) depend on. Recording them in `docs/design.md` section 5 keeps the design authoritative with zero code churn.

## Changes if accepted

- Design sections: `docs/design.md` section 5 ("Behaviour and invariants", lines 145–157) — add the seven parsing and layout rules above, marked `(ADR-0001)`.
- Interfaces and tests: none (`refinery.summary/1` schema, `extensions/refinery/src/refinery/summary.py`, `extensions/refinery/tests/test_parse_summary.py`, `kit/.agents/skills/implement-task/SKILL.md`, and `kit/AGENTS.md` already implement and test all seven rules).
- Plans and tasks affected: `docs/plans/M1.md` (Decisions table already records the M1 answers; no code task changes). Unblocks M2 planning (`collect github` consumption of `refinery.summary/1`) and M3 planning (`digest`).
- New tasks: none.

## Decision

Accepted (Option 2), 2026-12-10, said to the agent in a session:

> "ADR1-4 accepted as recommended."
