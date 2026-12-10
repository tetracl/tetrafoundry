# ADR-0002: Handle trailing agent attribution after the agent-session footer

Status: Accepted
Date: 2026-12-10
Decision issue: #28
Raised by: M1 gate finding GR6 (`docs/reviews/M1.md`)

## Context

Kit rule 8 (`kit/AGENTS.md:57-59`) requires every pull request description and GitHub comment posted by an agent to end with the line `*Posted by an agent session.*`. `kit/.agents/skills/implement-task/SKILL.md:65-67` (and `kit/AGENTS.md:98-100`) states:

> Put the other description parts before the four summary sections, or each under its own `##` heading, so no plain text follows a summary section except the agent-session footer.

In `extensions/refinery/src/refinery/summary.py:135-143`, `_clean_section_body` strips `*Posted by an agent session.*` only when it is the **final** non-blank, non-fenced line after stripping non-fenced HTML comments (line 141):

```python
if end > 0 and not cleaned[end - 1][1] and cleaned[end - 1][0].strip() == AGENT_SESSION_FOOTER:
    end -= 1
```

In practice, coding-agent CLIs, wrappers, or default PR templates frequently append tool attribution lines at the very end of a pull request body or comment *after* the agent-session footer (for example, `🤖 Generated with [Claude Code](...)`, `Co-Authored-By: ...`, or a tool signature line). Because `Known issues and risks` is the fourth and final K1 section and no ATX heading follows it, any line appended after `*Posted by an agent session.*` prevents line 141 from matching. As a result, **both** `*Posted by an agent session.*` **and** the trailing attribution text remain inside `sections["issues"]`.

This has three concrete consequences for M2 (`collect github`, which embeds `refinery.summary/1` in `TaskRecord`) and M3 (`digest`):

- `sections["issues"]` carries agent metadata and attribution boilerplate instead of the task's actual issues/risks.
- A valid `Known issues and risks` section near the 600-character limit can fail with a spurious `too_long` problem because the footer and trailing attribution count toward its length.
- An empty `Known issues and risks` section followed by the footer and trailing attribution reports no `empty` problem and instead stores the footer and attribution as its body.

`docs/design.md` section 5 does not state how `tf-refinery parse-summary` or the kit should handle text appended after `*Posted by an agent session.*`.

## Options

1. **Keep the design as written.** Leave `docs/design.md` section 5 and `summary.py` unchanged (stripping `*Posted by an agent session.*` only when it is the final non-blank, non-comment line per ADR-0001), and rely on kit rule 8 ("End everything you post on GitHub with the line `*Posted by an agent session.*`").
   - *Cost and consequences:* Zero code or kit changes and no risk of silently dropping text if `*Posted by an agent session.*` is somehow written mid-section outside a code fence. However, any tool-appended attribution line after the footer leaks both the footer and the attribution into `Known issues and risks` in M2 records and M3 digests, and can trigger false `too_long` or missed `empty` diagnostics.
2. **Treat a standalone `*Posted by an agent session.*` line outside fenced code blocks and HTML comments as ending the active K1 section in `parse-summary`.** When `parse_summary` encounters a non-fenced, non-comment line whose stripped text equals `*Posted by an agent session.*`, it closes the active K1 section (`current_key = None`), excluding both the footer line and any trailing attribution text that follows it until the next ATX heading (if any). Optionally reinforce the wording in `kit/AGENTS.md` and `kit/.agents/skills/implement-task/SKILL.md` in the next kit release (M5, kit 0.3.0) so no immediate kit 0.2.1 patch release is required.
   - *Cost and consequences:* Small, deterministic change in `extensions/refinery/src/refinery/summary.py` (~5 lines, removing the trailing-only special case in `_clean_section_body` in favour of closing the active section in `parse_summary`) plus unit tests in `extensions/refinery/tests/test_parse_summary.py`. Backwards-compatible with all 8 M1 A6 fixtures and all existing footer tests (including preserving `*Posted by an agent session.*` inside fenced code blocks). Works retroactively on pull requests created under kit 0.2.0 and earlier without requiring a kit version bump now. Minor caveat: if an author ever writes `*Posted by an agent session.*` as a standalone non-fenced line mid-section, text after it in that section would be truncated (quoting it inline with backticks or inside a code fence avoids this); a horizontal rule (`---`) placed *before* the footer remains untouched unless a separate rule is added.
3. **Kit-only rule forbidding trailing attribution; leave `parse-summary` unchanged.** Update `kit/AGENTS.md` (rule 8 and Exploration rules) and `kit/.agents/skills/implement-task/SKILL.md` (step 5) to explicitly forbid appending any tool attribution or signature after `*Posted by an agent session.*`, while keeping `_clean_section_body`'s trailing-only footer check in `summary.py`.
   - *Cost and consequences:* Avoids silently discarding any post-footer text in the parser. However, instruction-only kit rules cannot prevent host CLIs, hooks, or external templates from appending attribution lines (see `WORKFLOW.md`, "What it does not do"), does not help with existing kit 0.2.0 pull requests, and requires editing `kit/` plus a `CHANGELOG.md` entry (and either a kit 0.2.1 release or waiting until M5 / kit 0.3.0).

## Recommendation

Accept **Option 2**. Treating a standalone non-fenced, non-comment `*Posted by an agent session.*` line as a section terminator in `parse-summary` cleanly eliminates trailing-attribution leakage for M2 and M3, stays deterministic with no `refinery.summary/1` schema change, preserves all existing A6 fixtures and fenced-footer behaviour, and avoids needing an immediate kit patch release. The kit wording can optionally be tightened alongside K2 in M5 (kit 0.3.0) to remind agents not to append attribution after the footer.

## Changes if accepted

- Design sections: `docs/design.md` section 5 ("Behaviour and invariants", lines 145–157) — specify that a standalone `*Posted by an agent session.*` line outside fenced code blocks and HTML comments ends the current K1 section, so neither the footer nor trailing attribution lines after it are captured in the section body, marked `(ADR-0002)` (replaces/refines rule 6 of ADR-0001).
- Interfaces and tests:
  - `extensions/refinery/src/refinery/summary.py`: in `parse_summary`, treat a standalone non-fenced, non-comment line matching `AGENT_SESSION_FOOTER` as closing `current_key = None` (and simplify `_clean_section_body` accordingly).
  - `extensions/refinery/tests/test_parse_summary.py`: add unit tests covering trailing attribution lines after `*Posted by an agent session.*` (normal body, empty body, 600-character boundary, and fenced footer still preserved).
  - No change to `refinery.summary/1` JSON schema or CLI exit codes.
- Plans and tasks affected: M2 (`collect github`, which consumes `parse_summary`) and M3 (`digest`); optionally M5 (kit 0.3.0 wording clarification in `kit/AGENTS.md` and `kit/.agents/skills/implement-task/SKILL.md`).
- New tasks: one small follow-up task (or first task of M2) to update `extensions/refinery/src/refinery/summary.py` and `extensions/refinery/tests/test_parse_summary.py`.

## Decision

Accepted (Option 2), 2026-12-10, said to the agent in a session:

> "ADR1-4 accepted as recommended."
