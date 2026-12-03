# ADR-0024: Cost per job independent of the history

Status: accepted (2026-12-03, roadmap M7). Amends ADR-0003 (event-driven dependency graph)
in operation, not in semantics.

## Context
Domain 2 (ADR-0023) replays 730 days with about 1 million jobs. In the
first full replay the time per job grew with the history, not with the
work: from 1.5 ms on the first days to 8.2 ms at the end, single days took
up to 93 s. Two causes, both in the core, not in the domain:

1. `invalidate_dependents` (schema/006) joined the recursive set of
   dependents with `claim_versions` and `derivation_runs` in one query.
   Postgres cannot estimate a recursive CTE (estimated 142,744 rows,
   actual 1) and chose hash joins over the whole of `derivation_runs`.
   Every write (`record_claim_version`, `carry_forward_claim_version`)
   paid time proportional to the history: 24 and 32 ms per call.
2. `jobs` and `outbox_events` keep every processed row. The queues are
   partial indexes on them. Each job leaving the queue leaves a dead
   index entry until vacuum; the default autovacuum threshold is 20 % of
   the table. After 730 days 189,000 dead rows: `claim_jobs` 6.4 ms per
   call (730 ms with a cold cache), 0.08 ms after a vacuum.

## Decision
1. schema/019: `invalidate_dependents` materialises the dependents first
   and looks up each one by primary key (LATERAL). Same semantics.
   Partial index `jobs_queued_target` for the job lookup by target.
2. schema/020: fixed autovacuum thresholds instead of a share of the
   table for `jobs` (5,000 dead rows), `outbox_events` (5,000) and
   `claim_versions` (10,000), so the number of dead queue entries stays
   bounded independent of the history.
3. Processed jobs stay in `jobs` (history, crash test, statistics). An
   archive table is only needed if vacuum itself becomes the bottleneck.

## Measurement (2026-12-02, 730 days, same data)
| run | total | ms/job days 0–299 | 300–582 | 583–729 | p95 day | max day |
|---|---|---|---|---|---|---|
| unbatched, before 020 | 1.44 h | 1.67 | 3.62 | 8.22 | 31.1 s | 91.6 s |
| unbatched, with 020 | 0.77 h | 1.67 | 2.38 | 3.49 | 13.2 s | 28.1 s |
| batch 500, before 020 | 0.73 h | 1.41 | 1.85 | 2.07 | 11.8 s | 23.1 s |
| batch 500, with 020 | 0.63 h | 0.98 | 1.43 | 2.05 | 11.2 s | 21.2 s |

All four runs: every day loss-free against the full recomputation, every
claim grounded, no failed job, identical final state (20,083 claims).
Files: `testbed/results/security-run-2026-12-02-{pre020,020,batch500-pre020,batch500-020}.csv`.
The remaining growth per job (1.7 → 3.5 ms unbatched) follows the graph:
later days have deeper and wider `pkg.vulnerable` closures.

## Consequences
- A queue on a table with history needs vacuum settings per table; every
  new queue-like table gets them in its schema file.
- Batching (weakness 8) saves claim and commit overhead per job; with 020
  its advantage shrinks from 2× to 1.2× in total time, it stays the
  default for large replays.
- Measurements before 2026-12-02 (domain 1) were taken without 019/020;
  their run times are not comparable with later ones.

## Rejected alternatives
- Move processed jobs into an archive table: more code paths (crash test,
  statistics, provenance of `trigger_ref`) for a problem vacuum solves.
- Vacuum from the worker after every n jobs: couples the worker to
  maintenance; autovacuum per table does the same without code.
- A graph database or message queue (CLAUDE.md, decisions made): the cause
  was a query plan and vacuum thresholds, not the data model.
