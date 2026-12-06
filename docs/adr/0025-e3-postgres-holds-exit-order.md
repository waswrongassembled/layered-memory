# ADR-0025: Decision point E3 – Postgres holds; order of exit paths

Status: accepted (2026-12-06, roadmap M7, decision point E3). Supplements
ADR-0011 (Postgres first); implements review finding B1.

## Context
ADR-0011 names a Datalog engine with incremental materialisation as the
exit for a large graph; `testbed-plan.md` names Apache AGE as an
intermediate step and a graph database at most as a read index (review
B1: the documents disagree on the order). Decision point E3 asks whether
Postgres holds once the graph is large and deep.

Measurement (`testbed/results/bottlenecks.md`): domain 2 with depth up to
6, 730 days, and the first 120 days multiplied 100-fold (6.7 million
edges, 1.3 million claim versions, 2.8 million jobs). After five fixes
(schema/019–022, one deriver query) the cost per job is flat at
1.9 ms from 1× to 100×; `provenance()` and `invalidate_dependents()`
stay at 1–2 ms median with 6.7 million edges; every check loss-free. All
five bottlenecks were query plans or queue maintenance, none was the
recursive search itself or the data model.

## Decision
1. Continue with Postgres as the only store. No AGE, no graph database,
   no Datalog engine, no message queue for M8–M10.
2. Order of measures if a bottleneck appears, each step only when the
   measurement shows the previous one is exhausted:
   1. query plans, indexes, vacuum settings, batching (weakness 8; the
      replay default for large replays);
   2. Apache AGE as a read index for recursive *search* (provenance,
      dependents), when `provenance()` or `invalidate_dependents()` grow
      with the graph rather than with the result;
   3. Datalog or incremental materialisation only when invalidation
      itself – the amount of recomputation, not the search – is the
      bottleneck.
3. Measurement criterion: cost per job and median/p95 of the two
   recursive core functions against edge count, as in
   `testbed/security/bench.py`; "disproportionate" means the cost per job
   or the median grows by more than 2× per 10× graph size.

## Consequences
- The scaling measurement (`multiply.py`, `bench.py`) stays as a tool and
  is rerun before M10 with the sizes of M8.
- New core SQL follows the rules in ADR-0024 (no plain join after a
  recursive CTE, no `NOT IN` over growing sets, vacuum settings for queue
  tables).
- Not shown: behaviour beyond 100× (about 7 million edges), with several
  workers in parallel, or with more `work_mem`. **Assumption:** domain 3 (M8) adds
  model calls whose latency will dominate the worker; the Postgres question is
  then less pressing than cost per call.

## Rejected alternatives
- AGE as a precaution now: adds an extension and a second query language
  for a search that is not a bottleneck.
- Datalog/differential dataflow (ADR-0011 exit): solves recomputation
  volume; the early cutoff already absorbs much of it (in domain 2,
  641,190 triggers skipped as equivalent and 168,750 versions carried
  forward without a deriver call, against 581,366 deriver calls).
- Larger `work_mem` instead of schema/022: hides the plan problem until
  the next size step.
