---
name: refinery-distill
description: Decide which points about a project reach the main text, by scoring them and letting code sort them. Use before writing an explanation with more than a few points.
---

# Distill

Only points that would change a decision belong in the main text. You score each
point, and `refinery_distill` sorts them.

1. Write each point as one sentence.
2. Score it:

| Field | What to write |
| --- | --- |
| `id` | A short name without spaces, such as `pr:12` |
| `affects` | Who or what it affects, such as users, results, interfaces or plans. Empty when nobody has to know |
| `changes_decision` | `yes` only when the reader would do something differently because of it; `no` when not; `unclear` when the sources do not say |
| `effect_key` | `null`, unless a fact sheet measures the effect |
| `evidence` | The handles that show the point is true |

3. Call `refinery_distill` with the project and the points.
4. Put `main` in the text, and `appendix` in the details. List `dropped` in the
   provenance, each with its reason.

Score honestly. Do not raise a score to bring a point into the main text, and do
not move points after the sorting.
