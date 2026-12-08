# ADR-0029: MemDerive integration and decision point E5 – hybrid context as default

Status: accepted (2026-12-08, roadmap M9, decision point E5). Answer
model and deriver scope decided with the user on 2026-12-07; the hybrid
test and the E5 outcome decided with the user on 2026-12-08.

## Context
M9 connects layered-memory to the MemDerive benchmark (arXiv 2610.25373)
as an external yardstick for agent memory: natural-language event logs
("worlds"), questions with a Datalog reference answer, a maintenance panel
asked at five checkpoints, deterministic scoring. Decision point E5 asks
whether the integration is worthwhile, i.e. whether layered-memory as the
memory of an agent gives better answers than plain retrieval.

Prerequisites clarified before the run (roadmap M9):
- Data and licence: DeriveMem formal-set-v1.16 (data CC BY 4.0, code
  Apache-2.0), DerivEval prompts (MIT). Snapshot ZIPs with SHA-256 under
  `$LM_DATA_DIR/memderive/`, nothing vendored except the answer prompt
  (attribution in `testbed/memderive/harness.py`).
- Answer model: the paper's fixed external model is not available within
  the budget. Decided 2026-12-07: one fixed Claude model via `claude -p`
  (subscription), Haiku 5.5, identical for every system. Numbers are
  therefore not comparable with the paper's tables; BM25 runs alongside
  as the in-run yardstick.
- Deriver scope: generic only (decided 2026-12-07). No hand-written world
  rules; the rules family is expected to be weak and is reported as such.

## Design
- **Harness** (`testbed/memderive/harness.py`): reimplements the parts of
  DerivEval that are needed instead of running it: BM25 over one document
  per session (tokens `[a-z0-9]+`, k1 1.5, b 0.75, sessions finished by
  the question time, k = 15), answer prompt v9 in memory mode, answers
  cached per (system, model, prompt hash, question), scoring with the
  snapshot's `score.py` and `checkpoint_metrics.py` unchanged.
- **Extraction** (`extract.py`): one model call per session, in
  chronological order, into typed facts `state | retract | policy |
  complete` with subject, attribute and value; attribute names already
  used in the world are passed along. Cached per (world, session, prompt
  hash, session text hash): 781 sessions, 0 failures, a rerun makes no
  call.
- **Derivers** (`derive.py`, `ontology.sql`): `md.facts` per session
  (model, confidence kind `raw`), `md.state` per normalised
  subject|attribute, folding facts in time order and keeping the history
  with the retracting event (`retracted_by`).
- **Replay** (`replay.py`): session by session through the normal worker
  and cascade; at every checkpoint and at the end the context is built
  from the state as of that time. All 10 worlds (4,692 events): every
  step loss-free and grounded, 0 extraction misses.
- **Context variants**, each k = 15 entries with event ids:
  - *v1 (layered-memory only)*: subject cards (all current and retracted
    attributes of a subject with their history and event ids) ranked by
    the question, plus linked subjects and a few raw sessions. Tuned on
    the dev world tripops_w1 only, frozen before the held-out worlds.
  - *Hybrid*: the first 5 subject cards of v1, followed by the 10 best
    BM25 sessions. Fixed and committed before its run (75bf40b), no
    tuning afterwards.
- **Significance** (`significance.py`): exact McNemar on the discordant
  pairs of the same questions.

## Measurement
Haiku 5.5 as answerer, 10 worlds (dev: tripops_w1, shopops_w1, eduops_w1;
7 held out), 1,503 end questions, maintenance panel 132 questions × 5
checkpoints. `testbed/results/memderive-compare.json`,
`memderive-maintenance-{bm25,lm,hybrid}.json`,
`memderive-significance.json`.

| | BM25 | v1 | Hybrid |
|---|---|---|---|
| answer correct | 57.8 % | 49.4 % | 56.0 % |
| – held-out worlds | 57.5 % | 48.5 % | 55.5 % |
| witnessed (answer + evidence) | 45.0 % | 33.0 % | 42.2 % |
| stale-belief hit (lower is better) | 19.6 % | 15.9 % | 17.2 % |
| refresh (n = 115) | 41.7 % | 44.4 % | 48.7 % |
| preservation | 87.8 % | 82.1 % | 83.4 % |

Paired tests against BM25 (questions only one system got right / p):

| | v1 | Hybrid |
|---|---|---|
| answer correct | BM25 236, v1 110, p 1e-11 | BM25 118, hybrid 90, p 0.06 |
| held-out only | 166 vs. 71, p < 1e-9 | 87 vs. 66, p 0.11 |
| stale belief (fewer is better) | BM25 131, v1 75, p 1e-4 | BM25 88, hybrid 52, p 0.003 |
| refresh | 11 vs. 14, p 0.69 | 6 vs. 14, p 0.12 |
| unchanged panel cells | 44 vs. 31, p 0.17 | 30 vs. 26, p 0.69 |

Hybrid vs. v1: 168 vs. 70 questions, p 2e-10. By family the hybrid is
within a few points of BM25 everywhere; semantic is lower (51.7 vs.
56.3 %, p 0.04 – one of five families tested, not robust). By domain v1
loses most on eduops (47.8 vs. 67.6 %), the hybrid recovers most of it
(62.7 %).

Reading: state cards alone lose information that raw sessions keep
(wording, side facts, set questions over many entities) – the
extraction is the bottleneck, as the losslessness argument predicts for
any derived layer. As an addition to retrieval, the state layer
significantly lowers stale beliefs at statistically indistinguishable
accuracy, and refresh tends upwards (not significant at n = 115).

## Decision (E5)
The integration is worthwhile in the hybrid form; decided with the user
on 2026-12-08:
- Agent memory = state cards from layered-memory **plus** raw retrieval
  over L0, not cards instead of retrieval. This is the default context
  for M10.
- Positioning: layered-memory complements retrieval with a maintained
  state and its history; it reduces answers based on outdated facts. It
  does not replace retrieval and does not raise answer accuracy on its
  own.
- v1's negative result is reported openly next to the hybrid.

## Consequences
- M10's MCP read path delivers both: current state with history and
  provenance, and raw observations by relevance (the `get_observations`
  tool already planned in `docs/mcp-interface.md`).
- The cascade's benefit in agent memory shows as fewer stale beliefs, in
  line with M6 (the benefit is where the basis is not in the context).
- Limits: one answer model (Haiku 5.5), generic derivers only, one
  extraction model; the held-out worlds are now used, so further tuning
  on this set would no longer be a clean measurement (open question 29).
- Benchmark harness stays in `make test` only as the smoke test (no
  network, no model).

## Rejected alternatives
- Run DerivEval itself with the paper's external model: no budget
  (open question 6); a reimplementation with the same scoring is
  checkable against the snapshot.
- World-specific derivers (rules per world): would measure hand work, not
  the system; excluded on 2026-12-07.
- Not claiming agent memory at all: the stale-belief reduction is
  significant and fits the core argument; dropping it would under-report.
- Further iteration on card count or extraction now: the held-out worlds
  are spent; a clean retest needs a new split or benchmark version.
