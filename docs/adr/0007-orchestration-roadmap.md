# ADR-0007: Plan optional project orchestration alongside Refinery

Status: Accepted
Date: 2026-12-31
Decision issue: #62
Raised by: Maintainer request for a parallel orchestration roadmap

## Context

The kit assumes the maintainer starts each task. Refinery reads GitHub
records but its accepted scope excludes dispatching work. Neither specifies
how to pass a task between coding agents when capacity changes, or how a
coordinator recovers after a session stops. Section 9 already provides
project records, but a record alone cannot prove a worker still owns a task.

## Options

1. Keep the design as written. The maintainer coordinates every handover.
2. Add dispatch to Refinery. This couples explanation jobs to write access
   and changes the accepted scope of proposal 0001.
3. Plan an optional Orchestrator that consumes the same records. This adds
   a separate worker lifecycle but preserves read-only reporting.

## Recommendation

Choose option 3. Start with a read-only pilot and test recovery before
delegating implementation.

## Changes if accepted

- Design sections 1 and 22: describe the optional extension, authority,
  state ownership, worker handover and the boundary with verification.
- Interfaces and tests: retain section 9 and all current interfaces.
  Proposal 0002 describes the pilot. Roadmap M9–M14 specify future fixture,
  recovery, review and delegation checks. No executable changes here.
- Plans and tasks affected: none. M1–M8 and their dependencies stay intact.
- New tasks: plan each milestone separately under the existing kit.
  O1–O6 are aliases so issue titles keep the M<n>.T<k> convention.
- Add the decision to the ADR index.

## Decision

Option 3, for roadmap planning only. Maintainer request (excerpt),
said to the agent in a session on 2026-12-31:

> make the proposed roadmap changes and merge back?
