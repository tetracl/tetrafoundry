# Proposal 0002: Orchestrator

Accepted for roadmap planning in [ADR-0007](../docs/adr/0007-orchestration-roadmap.md).
[Design section 22](../docs/design.md#22-optional-orchestrator-adr-0007)
defines the boundaries. The [roadmap](../docs/roadmap.md) defines acceptance.

## The first question

Which task could I start next, what blocks the others, and what needs my
decision? Start with one maintainer project. Compare the answers with the
actual issues before giving the system any ability to start work.

## A pilot from recommendation to handover

1. A portfolio Hermes profile collects priorities and requests an overview.
   A project Hermes profile reads the full set of records and follows the
   links to plans, decisions and stop notes. Return issue links, blockers,
   unknowns and a recommendation. Refinery continues to write the digest.
2. Restart the project profile with no conversation history. Compare the
   two reports against the same snapshot. Then close a fixture issue and
   ensure that the earlier recommendation is withdrawn.
3. For an approved investigation, send a bounded brief to a local Rex
   session. Try Claude Code, Codex and Antigravity CLI where configured.
   Compare the files and revisions they cite. Record unavailable tools
   separately. The maintainer can declare capacity manually when provider
   usage cannot be read reliably.
4. For a task the maintainer starts, reserve a slot and follow the project's
   kit. To switch providers, confirm the first worker has stopped and
   cannot resume writing. Reconcile the branch and worktree changes with
   the issue stop note before transferring ownership. If uncertain, stop.
   Have fresh reviewers inspect the resulting pull request.
5. Add a second project. When one project needs an upstream change, pass
   the requirement and both issue links through the portfolio coordinator.
   The receiving project validates scope and authority independently.
   Report unresolved priorities to the maintainer.

## What crosses a boundary

A worker receives the issue reference, approved scope, base revision, plan
section, permitted operations and expected evidence. Its handover identifies
the attempt, branch and revision, remaining local edits, checks attempted,
results, blockers and next action. Keep machine-specific details private.
Follow the kit's public stop-note rules. Never copy credentials or raw
terminal transcripts into project records.

## What this decision leaves open

Choose the transport, storage and supported CLI versions during milestone
planning. Keep deployment names and account details out of the kit.
Milestone-wide starts need a separate kit decision and opt-in. The pilot
does not change branch rules, CI, benchmark access or the publication of
scientific results.
