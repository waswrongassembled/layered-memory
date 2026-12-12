# Roadmap

As of 2026-12-01. From the current concept state to a usable MCP server
across the three test domains. Basis: `docs/testbed-plan.md`,
`docs/review-2026-12-01.md`, `docs/research/`. Time estimates are
deliberately absent; they can only be made reliably after M1 (scope of
Wikidata) and M3 (runtime per step).

**Status 2026-12-08:** M11 (continuous operation, dependency security)
built and accepted on fixture projects; the run on real projects over
weeks is open (ADR-0031). M0–M10 complete (evidence in `docs/journal.md`,
measurement data in `testbed/results/`). M10 result: one MCP server over
a shared pool of all domains and the MemDerive agent memories, scope from
access tokens, acceptance passed, E3-size load at 1–2 ms per read, and
`recall` reproduces the E5 hybrid context exactly (ADR-0030).
E5 result: state cards alone lose to BM25 on MemDerive; state cards plus
retrieval match its accuracy with significantly fewer stale answers –
hybrid context is the default (ADR-0029). E4 result:
lineages show self-confirmation, not retractions (ADR-0028). M6
result: the cascade's answer benefit is where the basis is not delivered
with the claim (ADR-0021). E3 result: Postgres holds up to the 100-fold
domain 2 graph, cost per job flat at 1.9 ms (ADR-0025,
`testbed/results/bottlenecks.md`).

Each milestone ends with a green `scripts/test.sh`, an entry in
`docs/journal.md` and, where a decision was made, an ADR.

## Overview

```
M0 Core fixes ──────┐
M1 Fetch Wikidata ──┴─▶ M2 L0 + derivers + worker ─▶ M3 Replay + checks ─▶ E1
                                                       │
                          M4 Minimal MCP + read sets ◀─┘
                                   │
                          M5 Fault scenarios + weaknesses 5/6/7
                                   │
                          M6 Cascade ablation domain 1 ─▶ E2 (most important)
                                   │
                          M7 Security domain (OSV) ─▶ E3 bottleneck report
                                   │
                          M8 Science domain ─▶ E4 independence
                                   │
                          M9 MemDerive integration ─▶ E5
                                   │
                          M10 Usable MCP server
```

## Milestones

### M0 – Core fixes before the testbed

Why first: several findings from the review would distort the testbed's
measurements. Without A5 the diamond measurement is an artefact, without
A7 the provenance check is trivially green, without A4 the cascade
ablation measures missing stop rules instead of the cascade, without A8
fault scenario 5 cannot be run.

Content (`schema/004_…` ff.): A1 rights of `lm_reader`, A5 job depth
`max`, A7 uniform "superseded" rule, A9 `retract_claim`, A8 shadow path,
job lease (C10). A4 (stop on unchanged value) and A3 (erasure of derived
content) each first as an ADR, then implement.

Acceptance:
- Regression test per finding in `examples/03_…` ff., first red, then
  green.
- A1: `lm_reader` cannot execute any writing function.
- A5: diamond A → B → C, A → C: C is computed after B.
- A7: a correction without `retraction` removes the old observation from
  `claim_evidence`.

Dependencies: none. Runs in parallel with M1.

### M1 – Fetch Wikidata (testbed phase 1)

Content: `testbed/fetch.py`, `entities.json`, manifest. Beforehand a trial
run on 2–3 items, measure size per revision, extrapolate (review B8).
Privacy per review A2: do not fetch `user` and `comment`.

Acceptance:
- Selection rule "European states" fixed in the manifest.
- A second run downloads nothing new (cache).
- At most 1 request/s, User-Agent with contact.
- **Stop and report:** entities, revisions, changes in the stream, size
  on disk.

Dependencies: approval by the client; decision on A2.

### M2 – L0 mapping, derivers, real worker (phases 2–4)

Content: `testbed/ontology.sql`, mapping stream → `observations`, L1/L2
derivers, `testbed/worker.py` with `FOR UPDATE SKIP LOCKED`, wait rule
"input `stale`", `NOTIFY` + polling.

Acceptance:
- One month loaded, no open jobs, no `stale` claims.
- Worker crash in the middle of a wave: same end state after restart.
- Python unit tests per deriver run without network.

Dependencies: M0, M1.

### M3 – Replay and checks (phase 5)

Content: `testbed/replay.py`, reference DB `lm_ref`, four checks,
`testbed/results/run-<date>.csv`, first bottleneck report.

Acceptance:
- Loss-free and provenance checks green in all steps.
- Extraction check (review B7) green.
- Runtime per step logged.

**Decision point E1 – runtime limit and first bottleneck.** Set the limit
from the first run (plan: assumption ≤ 5 s per month). If domain 1
already exceeds the limit: build batching as a prototype before M7, not
only there.

### M4 – Minimal MCP with read sets (phase 7 + weakness 6)

Brought forward because weakness 6 (critical) cannot be tested without an
MCP server and M6 needs an answer layer.

Content: `query_claims`, `get_provenance`, `get_history`; scope from the
session; read set logged per session; `record_episode` takes over the
read set as edges. Beforehand: fix and verify the Python MCP SDK and its
version (review C14).

Acceptance:
- Ten questions from `testbed/questions.md`: values and revision IDs
  match `provenance()`.
- Test case weakness 6: retracting a claim that was read marks the
  episode as affected.
- Reading via the role `lm_reader` (not as superuser).

Dependencies: M3.

### M5 – Fault scenarios and weaknesses 5, 7 (phase 6)

Content: five fault scenarios; value contract per term (weakness 5, from
StateFuse); named decision rule in the live layer (weakness 7); gating
when reading during a wave (MemTX).

Acceptance: all five fault scenarios with the expected result; test cases
for weaknesses 5 and 7 from the testbed plan green.

Dependencies: M4.

### M6 – Cascade ablation domain 1

Content: three arms (off, direct dependents only, full) × two conditions
(changed basis included in the answer context / not included). Fixed
answering model, questions about derived values (density, growth,
ranking) over time. Target measures: rate of stale answers,
refresh/preservation (as in MemDerive), false certainty (as in
StateFuse). Comparison arm: all raw values with source, model decides.
Fix the experimental design as an ADR before the measurement (hypothesis,
sample size, test, stopping criterion).

**Decision point E2 – does the core argument hold?** This is the most
important measurement of the project (open-questions #13).
- Cascade clearly improves answers when the basis is not in the context →
  argument holds, continue with M7.
- No effect, even without the basis in the context → core argument
  wobbles. Stop, revise the positioning (benefit then only traceability
  and correct state), re-evaluate the effort for M7–M9.
- Effect only at great depth → test specifically in M7, where the chains
  are deeper.

Dependencies: M5. External model calls → budget and approval needed.

### M7 – Software security domain (OSV)

Content: `testbed/security/` per plan; measure batching (weakness 8) with
and without; bottleneck report on a graph multiplied 10-fold and
100-fold. Beforehand: fix and verify the formats of the OSV exports and
the ecosystem (npm or PyPI).

Acceptance: general checks green; retracting a vulnerability resolves
exactly the `transitively_affected` above it; cross-check against the OSV
API.

**Decision point E3 – does Postgres hold?** The bottleneck report
decides: continue with Postgres, batching as default, AGE as a read index
for recursive search or (only after that) Datalog/incremental
materialisation. Order per review B1 as an ADR.

Dependencies: M6 (E2 not negative), M0.

**Done 2026-12-06.** 730 days loss-free, retraction acceptance and OSV
cross-check (195/195) green; batching measured (ADR-0024); E3: Postgres
holds, exit order in ADR-0025.

### M8 – Science domain (OpenAlex + Retraction Watch)

Content: `testbed/science/` per plan; the only model deriver
(`paper_claim`); weakness 1 (relevance check of evidence), 2 (extraction
as L1, two extractors), 3 (provenance as a graph). Beforehand: check
access and licence of the Retraction Watch data and the OpenAlex terms
(review C13); privacy question on author linkage (review A2).

Acceptance: general checks green; second run without new model calls;
test cases for weaknesses 1–3 green.

**Decision point E4 – does counting independent lineages help?**
Measurement 3 of the plan: are retracted findings detected earlier when
lineages rather than citations are counted? This is the second core of
the positioning. No effect → shorten the positioning by this point.

Dependencies: M7.

**Done 2026-12-07.** 1,902 works, 203 monthly steps loss-free, no model
call on rerun, weaknesses 1–3 green (ADR-0026, ADR-0027). E4 negative for
retractions: lineage counting downgrades 11 % of multi-paper findings as
self-confirmation but does not predict retractions; positioning
reformulated (ADR-0028).

### M9 – MemDerive integration

Content: adapter that delivers claims and derivation paths as k = 15
context entries with event IDs; extraction of the natural-language events
via the model deriver from M8. Comparison with BM25 as the yardstick.

**Decision point E5 – is the integration worthwhile?** Clarify
beforehand: data permanently available and licensed (so far only an
anonymous host); cost of the fixed external answering model. Without
both: postpone, do not improvise.

Dependencies: M8 (extractor).

**Done 2026-12-08.** DeriveMem formal-set-v1.16, 10 worlds, Haiku 5.5 as
fixed answerer via the subscription (not the paper's model). Every world
replayed loss-free. layered-memory alone 49.4 % vs. BM25 57.8 % (p 1e-11);
hybrid (5 state cards + 10 BM25 sessions) 56.0 % (p 0.06) with fewer
stale answers (p 0.003). E5: worthwhile in the hybrid form (ADR-0029).

### M10 – Usable MCP server across three domains

Content: complete interface per `docs/mcp-interface.md`
(`get_observations`, `list_terms`, `propose_claim`,
`report_contradiction`, `record_episode`), review pipeline with relevance
check, scope from authentication, reading from a release during a wave,
gating.

Acceptance:
- Ten fixed questions per domain with correct provenance.
- A proposal with real but unsuitable evidence is rejected (weakness 1).
- Scope tests: no access to foreign scopes, not even by direct ID
  (MemClaw error class).
- Load test with the sizes from E3.

Done 2026-12-08 (ADR-0030): all four acceptance points pass
(`testbed/pool_acceptance.py`, `testbed/load_test.py`); additionally token
auth over stdio and HTTP, `recall` for agent memory and the E5 transfer
through the server.

### M11 – Continuous operation: dependency security (Composer + npm)

Content (ADR-0031): advisories of OSV (Packagist, npm) and FriendsOfPHP in
public, lockfiles of local git checkouts in project scopes, exposure per
lockfile, fan-out of public changes into project scopes, raw data over MCP
(`record_observation`, capability `ingest`), an operating cycle with a
latency log and a launchd schedule.

Acceptance:
- Version order and ranges identical to Composer and node-semver on every
  version of the OSV exports. Done 2026-12-08.
- Exposure equal to `composer audit` and `npm audit` on fixture projects.
  Done 2026-12-08 (61/61, 81/81).
- Real projects over at least four weeks: latency from publication to
  claim, false alarms and misses against the audits per cycle, correct
  retraction of withdrawn advisories. Open (needs the project list).

### M12 – Input sets for claims with many inputs (planned, later)

Decided 2026-12-12 (open question #32): a claim over thousands of inputs
(a document grouping of a whole batch) writes one edge per input and
version; at 10,000 pages that is the main cost of a change (ADR-0033).
Content: an input set referenced by the claim version instead of one edge
per input, with invalidation, provenance and purge unchanged in behaviour.

Acceptance:
- Same results as today on all test domains (`make test`).
- Measured with `make docs-bench`: edges and time per change of the whole
  batch against the current state.

## Decisions that must be made before or during M0/M1

As of 2026-12-01: 1, 2, 4, 5 decided (see column), 3 and 6 open.

| # | Question | Decision |
|---|---|---|
| 1 | Privacy Wikidata | omit `user`/`comment`, `wikidata:unreferenced` (ADR-0013) |
| 2 | M0 before testbed phase 2 | yes; A1 implemented immediately (`schema/004`) |
| 3 | Stop on unchanged value | open, recommendation see `docs/journal.md` 2026-12-01 |
| 4 | ADR status | 0001, 0002, 0003, 0006, 0008, 0011 accepted |
| 5 | Test rule | `scripts/test.sh` core test without network, additionally `make test` from M2 |
| 6 | Budget for model calls | open |

Original questions:

1. Privacy Wikidata (review A2): omit `user`/`comment` and treat
   `wikidata:unreferenced` as one lineage, or salted hash?
2. M0 before testbed phase 2 (recommendation) or let the findings be
   measured first?
3. Stop on unchanged value (A4): ADR with which variant?
4. Status of ADRs 0001, 0002, 0003, 0006, 0008, 0011 to "accepted"?
5. Test rule: `scripts/test.sh` as a fast core test plus `make test`
   (review B5)?
6. Budget for external model calls in M6, M8, M9.
