# Digest 2026-12-10

On 2026-12-10 (kit v0.2.0, schema 0.2.0), the solver is 2.1x faster (fact:speedup.n2048, pr:10, issue:2).

1. Memory dropped by 15% with error 1.2e-6 (fig:figures/speedup.svg, file:src/solver.py:3).
2. Progress: 3 of 4 tasks closed under adr:0001.

An earlier draft claimed 2.3x speedup and that performance improves (pr:999, fact:missing.key, fig:figures/missing.svg, run:run-001).

Quoted code `999.9x faster pr:777` is ignored.

```python
speedup = 888.8  # slower fact:not_checked
```
