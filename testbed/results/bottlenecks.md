# Bottleneck report

Measurement plan: `docs/testbed-plan.md`, section "Bottleneck measurement".
Laptop, Postgres 16.15 local, default settings (`work_mem` 4 MB), one
worker process, no parallel load during measurements. Decision taken from
this report: ADR-0025 (decision point E3).

## Result in one sentence

Postgres holds. With the 100-fold domain 2 graph (6.7 million edges,
1.3 million claim versions, 2.8 million jobs in 120 days) the cost per job
is the same as with the original data (1.9 ms); every bottleneck found was
a query plan or queue maintenance, none needed a different data model.

## Domain 2 (PyPI + OSV, M7), 2026-12-06

Basis: 730 days (2024-12-02 to 2026-12-01), 7,511 observations, about
1.04 million jobs, 19,976 current claims, depth up to 6
(`security-run-2026-12-06.csv`). For scaling, the first 120 days with all
packages and advisories copied 10 and 100 times (`multiply.py`, copies
depend on each other like the originals), loss-free check every 30 days,
provenance check every day (`security-scale-x{1,10,100}-120d.csv`).
Graph size and core functions: `security-bench.jsonl`.

### Scaling, first 120 days

| scale | jobs | compute | ms/job | p95 day | max day | before fixes 021/022 and closure: compute, ms/job, max day |
|---|---|---|---|---|---|---|
| 1× | 40,279 | 0.02 h | 1.98 | 1.9 s | 3.6 s | 0.02 h, 2.14, 4.4 s |
| 10× | 292,765 | 0.15 h | 1.85 | 12.4 s | 47 s | 0.25 h, 3.04, 64 s |
| 100× | 2,837,912 | 1.52 h | 1.92 | 123 s | 367 s | 6.32 h, 8.02, 2,747 s |

All runs: every check loss-free against the full recomputation, every
claim grounded, no failed job, identical claim counts to the earlier runs.
Work grows linearly with the data (jobs ×7.3 and ×70; the 1× run has
relatively more depth-0 work per package). Before the fixes the cost per
job grew 4-fold from 1× to 100×; now it is flat. Wall time of the 100×
run including all checks: 1.67 h; before `schema/022` the daily
provenance check alone took over 30 minutes per call at day 98
(run stopped, `pre021/security-scale-x100-120d-021-stopped-day98.csv`).

### Recursive search against graph size

Median / p95 / max in ms over 200 random samples, `invalidate_dependents`
rolled back after each call.

| graph | edges | claim versions | `provenance()` | `invalidate_dependents()` |
|---|---|---|---|---|
| 1×, 120 days | 86,906 | 17,764 | 0.71 / 1.9 / 3.3 | 0.64 / 2.0 / 57 |
| 10×, 120 days | 686,422 | 137,375 | 0.08 / 0.4 / 2.0 | 0.44 / 2.2 / 5.1 |
| 100×, 120 days | 6,731,607 | 1,335,206 | 0.55 / 3.2 / 36 | 1.15 / 5.4 / 26 |
| 1×, 730 days | 3,040,766 | 446,227 | 0.08 / 0.4 / 1.8 | 1.76 / 8.9 / 67 |

The cost follows the size of the result (rows of the provenance tree,
number of dependents), not the size of the graph.

### Full replay, 730 days

| run | compute | ms/job | p95 day | max day |
|---|---|---|---|---|
| unbatched, before 020 (`2026-12-02-pre020`) | 1.44 h | – | 31.1 s | 91.6 s |
| unbatched, with 020 (`2026-12-02-020`) | 0.77 h | – | 13.2 s | 28.1 s |
| batch 500, with 020 (`2026-12-02-batch500-020`) | 0.63 h | – | 11.2 s | 21.2 s |
| unbatched, alias closure, before 021 (`pre021/2026-12-03-pre021`) | 0.96 h | 3.33 | 17.3 s | 46.6 s |
| unbatched, all fixes (`2026-12-06`) | 0.70 h | 2.42 | 12.2 s | 38.4 s |

The 2026-12-02 runs used the advisory history before the UTC fix and the
narrower vulnerability groups (ADR-0023 amendment); their work is not
identical to the later runs (7,514 vs. 7,511 observations). The alias
closure costs extra work on days where groups merge. Per-phase ms/job of
the 2026-12-02 runs: ADR-0024.

Acceptance on the final state: retracting the group `GHSA-hq85-5cpj-mr62`
(two advisories) removes 200 `pkg.affected` and changes exactly the 200
`pkg.vulnerable` above them, loss-free, 3.1 s. OSV API cross-check: 195
of 195 sampled groups agree.

### Bottlenecks per plan

| bottleneck | measurement | finding | action |
|---|---|---|---|
| Broad dependencies | `pkg.vulnerable` over the dependency closure; 641,190 triggers skipped as equivalent, 168,750 versions carried forward without deriver call (early cutoff, ADR-0014), 581,366 deriver calls | breadth is absorbed by the cutoff; heaviest day 5,526 jobs, 38 s | none |
| Diamonds | depth up to 6, many paths from one release to the same `pkg.vulnerable` | every day loss-free; longest-path depth (A5) holds | none |
| Consistency when reading | not measured again in domain 2 (measured in M4, domain 1) | – | – |
| Recursive search | table above, up to 6.7 million edges | flat; cost follows the result size | none |
| Worker throughput | ms/job across 1×/10×/100× and across 730 days | flat after the fixes below; every step ends with an empty queue | done |

### Bottlenecks found and fixed

All five were in the core, none in the domain; each was found by a rising
cost per job, located with `EXPLAIN (ANALYZE)` and per-function timing
and confirmed by a rerun with the same result.

| # | where | cause | fix | effect |
|---|---|---|---|---|
| 1 | `invalidate_dependents` | recursive CTE estimated at 142,744 rows (actual 1), hash joins over the whole history | `schema/019`: materialise dependents, LATERAL lookup by key | 24–32 ms per write before; afterwards cost per dependent, not per history |
| 2 | job and outbox queues | dead entries in the partial queue indexes; autovacuum threshold 20 % of a growing table | `schema/020`: fixed thresholds per table | unbatched replay 1.44 h → 0.77 h |
| 3 | `claim_jobs` | OR condition over queued and expired jobs: every call read and sorted the whole queue | `schema/021`: two ordered scans over a covering index | 13–17 ms → 0.4 ms per call at 50,000 queued jobs |
| 4 | `resolved_closure` (deriver, `derive.py`) | same pattern as 1: final join after the recursive CTE read all `pkg.resolved` | carry the claim through the recursion | 9.2 ms → 0.29 ms per call at 100× |
| 5 | `ungrounded_claim_versions` (provenance check) | `NOT IN` over a set larger than `work_mem` is not hashed: one scan of the set per row | `schema/022`: `NOT EXISTS` (hash anti join) | > 30 min → 7 s at 100× |

Lesson: on recursive CTEs Postgres cannot estimate the size of the
result. Any join after the recursion risks a plan over the whole table;
carry the needed columns through the recursion or look up by key. Queue
tables with history need vacuum settings per table.

### Remaining items, not a bottleneck yet

- `release_if_settled` (wave gating, `schema/012`) took 6.8 s per call
  at 100× (once per step, profile before 021). Not analysed further: at
  one call per step it is 10 % of the 100× compute. To be looked at if
  steps become more frequent.
- The loss-free check (full recomputation) dominates wall time of large
  replays; it is a test tool, not part of operation.
- Batching (weakness 8) was measured before 021 (ADR-0024: 1.2× faster
  in total with 020). Not repeated with all fixes.

## Domain 1 (Wikidata, M3/E1), 2026-12-01

Basis: `run-2026-12-01-e1.csv` (120 monthly steps, 7,292 observations,
`claim_jobs` from `schema/009`). Measured before schemas 019–022; run times
are not comparable with domain 2.

Postgres carried domain 1 without effort: median 127 ms per monthly step,
max 2.2 s (limit 5 s, E1), depth at most 3.

| run | median | p95 | max | step with max |
|---|---|---|---|---|
| `run-2026-12-01` (before E1 fix) | 134 ms | 1.0 s | 7.9 s | June 2018, 2,014 jobs |
| `run-2026-12-01-jahr` (cutoff dates to year) | 145 ms | – | 7.8 s | June 2018 |
| `run-2026-12-01-e1` (claim_jobs fixed) | 127 ms | 0.5 s | 2.2 s | June 2018, 2,002 jobs |

| bottleneck | finding | action |
|---|---|---|
| Broad dependencies | ranking: 645 versions for 17 yearly rankings over 120 steps; widest claim but cheap (≤ 49 inputs) | none |
| Diamonds | max depth 3; no half-updated state after idle (loss-free in every step) | none |
| Consistency when reading | measured in M4 (read sets, release reference) | – |
| Recursive search | `provenance()` of the widest ranking 4.4 ms; `invalidate_dependents` for a population 7.2 ms; 27,265 edges | none; multiplication done in domain 2 |
| Worker throughput | whole stream in one go: 12 ms/job, cause `job_ready` over the whole queue per `claim_jobs`; fixed in `schema/009`, ~1 ms/job | done |

Early cutoff (ADR-0014): with monthly steps 1,866 equivalent versions and
552 carry-forwards without deriver call, 14,736 deriver calls; loading in
one go 273, 0 and 9,275. The cutoff applies only when a dependent is
reached through invalidation alone, so step size must be reported with
cascade measurements.
