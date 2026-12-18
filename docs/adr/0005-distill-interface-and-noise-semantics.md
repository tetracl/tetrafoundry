# ADR-0005: Align `tf-refinery distill` interface and fact-sheet `noise` semantics in design §§10, 12, and 16

Status: Accepted
Date: 2026-12-17
Decision issue: #58
Raised by: M2 gate findings `GR12` / `GA1` and `GA15` (`docs/reviews/M2.md`)

## Context

The M2 gate review (`docs/reviews/M2.md`, PR `#53`) confirmed two design-vs-implementation discrepancies across `docs/design.md` sections 10, 12, and 16:

1. **`tf-refinery distill` public interface (`GR12` / `GA1`):**
   - `docs/design.md` section 12 ("Interface", lines 470–479) specifies:
     - CLI: `tf-refinery distill <candidates.json> --facts <file>...` (no `--records <file>` flag).
     - Input file `candidates.json`, schema `refinery.candidates/1`: a bare JSON array `[{"id": str, ...}]`.
   - However, convention 3.3 (`docs/design.md`, lines 71–72) states that every Refinery JSON document carries a `schema` field of the form `refinery.<name>/<n>`, which a bare JSON array cannot carry. During M2 planning (`docs/plans/M2.md`, Decisions, PR `#36`), the maintainer approved the object envelope `{"schema": "refinery.candidates/1", "candidates": [...]}`.
   - Furthermore, section 12 requires `distill` to verify every candidate's `evidence` handles (convention 3.10: `pr:`, `issue:`, `commit:`, `file:`, `run:`, `fact:`, `fig:`, `adr:`), and section 10 resolves `pr:`, `issue:`, and `adr:` handles against `refinery.records/1`. Without `[--records <file>]`, `distill` cannot resolve pull-request, issue, or ADR handles from M3 digests or M2 task records. Plan M2 T6 included `[--records <file>]`, PR `#45` initially deferred it for a decision/ADR, and PR `#52` implemented it without yet amending section 12.

2. **Fact-sheet `noise` nullability and omitted keys (`GA15`):**
   - `docs/design.md` section 10 ("Interface", line 383) writes `"noise": {str: number}` (non-nullable numeric values on the same keys as `facts`), whereas section 16 ("Behaviour and invariants", lines 725–727) states: *"Noise is the standard deviation over repeated runs with the same parameters, or `null` when there is only one run."*
   - Section 12 ("Behaviour and invariants", lines 485–494) routes a point to **main** when *"the effect is larger than its noise, or there is no effect key"*, and ranks overflow by *"the larger effect-to-noise ratio"*, without specifying what happens when a numeric fact's `noise` entry is `null` or omitted, or when `noise == 0`.
   - In M2 (`docs/plans/M2.md` Decisions for `#42` and `#44`, implemented in `claims.py` and `distill.py`), `noise` accepts non-negative finite numbers or `null` on numeric fact keys (omitted keys allowed for non-numeric or unmeasured facts), `noise: null` and omitted `noise` both qualify any nonzero numeric effect (`|v| > 0`) for `main`, and deterministic 5-tier ranking orders `(1) noise == 0 & |v| > 0`, `(2) finite noise > 0` by `|v| / noise`, `(3) null/omitted noise & |v| > 0` by `|v|`, `(4) effect_key is null`, and `(5) missing/non-numeric/zero effect`, breaking ties by `id` ascending.

## Options

1. **Keep the design as written.**
   - *Cost and consequences:* Leaves section 12 contradicting convention 3.3 (no `schema` field on a bare JSON array) and leaves `tf-refinery distill` unable to resolve `pr:`, `issue:`, or `adr:` handles from `refinery.records/1` in M3 digests. Leaves section 10 contradicting section 16 on `noise: null`, and leaves `noise: null`, omitted `noise`, `noise == 0`, and tie-breaking unspecified. Would require breaking changes to `extensions/refinery/src/refinery/distill.py`, `cli.py`, `claims.py`, and M2 fixtures/tests.

2. **Amend design sections 10 and 12 to match the M2 interfaces and noise/ranking semantics (recommended).**
   - Update section 12 to specify:
     - CLI: `tf-refinery distill <candidates.json> --facts <file>... [--records <file>]`.
     - Input envelope `refinery.candidates/1`: `{"schema": "refinery.candidates/1", "candidates": [{"id": str, "text": str, "affects": [str], "changes_decision": "yes"|"no"|"unclear", "effect_key": str|null, "evidence": [str]}]}`.
     - Output envelope `refinery.routing/1`: explicitly include `"schema": "refinery.routing/1"` alongside `"main"`, `"appendix"`, `"dropped"`, `"reasons"` (matching convention 3.3).
     - Explicit `noise` and ranking rules: `noise: null` or an omitted noise key on a numeric fact is treated as unmeasured so any `|v| > 0` qualifies for `main` (ranked below measured finite-noise ratios and exact `noise == 0` effects), and deterministic 5-tier ranking with `id`-ascending tie-breaking orders `main` and `appendix`, while `dropped` and `reasons` contain only dropped candidate IDs sorted by `id` ascending.
   - Update section 10 to specify `"noise": {str: number|null}` (matching section 16, only for numeric fact keys, non-negative finite number or `null`, keys optional when unmeasured).
   - *Cost and consequences:* Aligns sections 10, 12, and 16 with convention 3.3 and the already-tested M2 implementation with zero breaking code changes. Unblocks M3 digests passing `--records` to `tf-refinery distill`. Minor cost: documentation update in `docs/design.md` and `docs/adr/README.md` once accepted.

3. **Adopt the `refinery.candidates/1` envelope and `--records` in section 12, but require measured finite numeric `noise` for `main` (routing `noise: null` / omitted `noise` to `appendix`).**
   - *Cost and consequences:* Resolves `GR12` / `GA1`, but prevents single-run metrics (`noise: null` per section 16) from ever reaching `main` in M5 analyses and requires changing `extensions/refinery/src/refinery/distill.py` and M2 tests (`A11`).

## Recommendation

Accept **Option 2**. It resolves the internal conflict between section 10 and section 16 on `noise: null`, aligns section 12 with convention 3.3 (`schema` field on every JSON document), enables `pr:`/`issue:`/`adr:` handle verification in `distill` for M3 digests via optional `--records`, and codifies the deterministic M2 routing and noise rules already approved in session and verified by M2 tests.

## Changes if accepted

- Design sections:
  - `docs/design.md` section 10 ("Interface", line 383): update `"noise": {str: number}` to `"noise": {str: number|null}` (keys must name numeric facts; non-negative finite number or `null`; omitted keys treated as unmeasured), marked `(ADR-0005)`.
  - `docs/design.md` section 12 ("Interface" and "Behaviour and invariants", lines 470–495): update `tf-refinery distill` CLI to include `[--records <file>]`, update `refinery.candidates/1` to the `{"schema": "refinery.candidates/1", "candidates": [...]}` envelope, show `"schema": "refinery.routing/1"` on `refinery.routing/1`, and document the `noise: null`/omitted-noise eligibility, 5-tier ranking, `id`-ascending tie-breaking, and dropped-only `reasons` scope, marked `(ADR-0005)`.
- Interfaces and tests:
  - No breaking changes to `extensions/refinery/src/refinery/cli.py`, `claims.py`, `distill.py`, or M2 acceptance tests `A6`, `A11`, `A12` (which already implement Option 2).
  - Add a row for `ADR-0005` in `docs/adr/README.md`.
- Plans and tasks affected:
  - `docs/plans/M2.md` (already matches Option 2; Decisions rows reference ADR-0005 once accepted).
  - M3 (`digest`) and M5 (`analyze`), which will invoke `tf-refinery distill` with `--records` and produce fact sheets with `noise: null` for single-run metrics.
- New tasks: none (M2 code and tests already implement Option 2; remaining `claims`/`distill` bug fixes are tracked separately in `#54`).

## Decision

Accepted (Option 2), 2026-12-18, said to the agent in a session:

> "1" (selecting option 1: "Mark ADR-0006 (Option 2) Accepted and apply its edits to docs/design.md and docs/adr/README.md in a second commit on PR #61 — and also mark ADR-0005 (Option 2) Accepted and apply its §§10/12 edits — then wait for your OK to merge")
