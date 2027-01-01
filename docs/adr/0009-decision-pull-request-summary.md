# ADR-0009: Record the summary of ADR pull requests

Status: Accepted
Date: 2027-01-01
Decision issue: #77
Raised by: M3.T1, review round 2 of pull request #76 (finding F2-F8)

## Context

The digest cannot explain an ADR pull request as section 13 asks.

- Section 13 ("Behaviour and invariants") says: "A pull request's ELI5 is written from its K1 summary. Without a K1 summary it says 'No summary (pull request predates kit 0.2.0)' instead of inventing one." Its section "Worth your attention" covers merged or ready pull requests, and ADR pull requests are among them.
- Section 9 ("Interface") gives `tasks[].pr` and `pulls[]` a field `summary`. `decisions[].pr` holds only `number`, `state` and `draft` (ADR-0006).
- `pulls` leaves out every pull request that is the `pr` of a decision (ADR-0008), so its summary is nowhere in `refinery.records/1`.
- The digest job therefore cannot tell an ADR pull request without a summary from one whose summary was not recorded. It would say "No summary" about both, and that can be false.

The decision skill of the kit does not ask for the four summary sections in an ADR pull request. Many ADR pull requests will have none, and for them the "No summary" line is correct, although the words "predates kit 0.2.0" are not.

## Options

1. **Keep the design as written.**
   - *Cost and consequences:* No change to the records. The digest lists ADR pull requests by title only, or makes a statement about their summary that it cannot check.

2. **Add `summary` to `decisions[].pr` (recommended).**
   - Section 9 reads: `"pr": {"number": int, "state": "open"|"closed"|"merged", "draft": bool, "summary": refinery.summary/1} | null`.
   - The summary comes from the description, which the list call for pull requests already returns (ADR-0008). There is no further request.
   - For an ADR pull request without a summary, the digest says "No summary" without the reason in brackets, because the kit does not ask for one there.
   - *Cost and consequences:* About 30 lines in `collect.py` and `claims.py`, with changed fixtures. Records without the field stay valid.

3. **Give `decisions[].pr` every field of `tasks[].pr`.**
   - This also adds `ready`, `merged_at` and `checks`.
   - *Cost and consequences:* One shape for both, and consumers of the records can see whether an ADR is ready. The digest does not need it: `digest data` already states readiness and checks in `needs_you`. More fields to keep in step, without a use today.

## Recommendation

Accept **Option 2**. It gives the digest what section 13 asks for, costs no request, and changes no existing field.

## Changes if accepted

- Design sections:
  - Section 9, "Interface": add `summary` to `decisions[].pr`.
  - Section 13, "Behaviour and invariants": an ADR pull request without a K1 summary says "No summary".
- Interfaces and tests:
  - `collect.py` (the decision records) and `claims.py` (`validate_records`, which accepts records without the field), with the `collect_github` fixtures and tests.
  - The digest job's test covers an ADR pull request with a summary and one without.
  - A row for ADR-0009 in `docs/adr/README.md`.
- Plans and tasks affected: M3.T2 in `docs/plans/M3.md` includes the work, and its "Touches" gains `collect.py` and `claims.py`. No change to the roadmap.
- New tasks: none.

## Decision

Accepted (Option 2), 2027-01-01, said to the agent in a session:

> "yes, merge PR #76, accept Option 2 and merge PR #78"
