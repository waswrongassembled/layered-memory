# Work log

Chronological. Per session: what was done, how, with which sources, which
findings, what is open. Decisions are in `docs/adr/`, open questions in
`docs/open-questions.md`; only the path leading to them is recorded here.

## 2026-12-01 – Takeover, tasks 1–4

**Starting point.** Repo with concept (README, architecture, 12 ADRs),
schema `001–003`, two SQL examples. `docs/testbed-plan.md` was initially
missing; work stopped and asked. The client supplied the file later,
committed unchanged (`c6c6bf1`).

**Environment.** Postgres 16.15 (Homebrew) was installed but not running.
Started with `brew services run postgresql@16` (no autostart at login).
`./scripts/test.sh lm_test` green afterwards.

**Task 1 – CLAUDE.md** (`137f749`). Short version with references to
`docs/`. Plus `.gitignore` for `.DS_Store` and `testbed/data/` (not to be
committed according to the testbed plan).

**Task 2 – consistency check** (`94656bc`, `docs/review-2026-12-01.md`).
Approach: read all documents, schema and examples in full and compared
them against each other; suspected cases in the schema justified from the
code, one demonstrated on the database. Result: 9 findings of severity A,
11 of severity B, 14 of severity C. Most important:

- A1 demonstrated: the role `lm_reader` with scope "project B" can use
  `invalidate_dependents` (security definer, granted for all functions) to
  set versions in project A to `stale` and create jobs. Test: `set role
  lm_reader; set app.scope = <project B>; select
  invalidate_dependents(p_observation_id => <public observation>)` → 4
  affected versions, 2 of them in project A. The test DB `lm_test` is
  modified afterwards; `scripts/test.sh` rebuilds it.
- A2: the testbed plan writes Wikidata user names into `lineage_key` in
  the `public` scope (privacy).
- A4/A5: no stop rule on unchanged value; job depth = shortest instead of
  longest path. Both distort the cascade and diamond measurements.
- A7: corrections without `kind = retraction` still count as evidence; the
  provenance check in phase 5 would be trivially green.
- A8: shadow mode overwrites active claims.
None of this is implemented; decision lies with the client.

**Task 3 – state of research** (`docs/research/`). Approach: four readers
in parallel on arXiv abstract + HTML version, instruction: only
substantiated statements with section/table, anything unsubstantiated as
"not found". Code and data links from the papers were followed. Limits:
the HTML versions were partly truncated; statements from appendices and
late sections come from a summary and are marked as such in the files.
PDFs not read.

Checked: all four arXiv IDs exist and match the description in
`prior-art.md`. Findings:

- PACMI: cascade ablation 3 vs. 11 errors, p = 0.057, with 6 entries per
  case; new evidence in 98.7% of contexts. No code published.
- MemTX: no read sets (contrary to what `prior-art.md` suggests under
  "weakness 6"); evidence check only via thresholds. Ablation of cascading
  rollback about −11 points (summary only). Code public, no licence.
- StateFuse: conflicts at projection, resolvers abstain; no accuracy gain
  over a multi-value register (authors' own statement). Code public, no
  licence.
- MemDerive: synthetic, natural-language input, Datalog reference, fixed
  external answering model; refresh on implicit changes 41.1%. Data only
  on an anonymous host, content not readable.

Consequence for our assumptions: the cascade has to be measured where the
changed basis is not in the answer context. Entered in
`open-questions.md` #13 and #14; `prior-art.md` updated.

**Task 4 – roadmap** (`docs/roadmap.md`). M0 core fixes from the review
placed before the testbed, because A4, A5, A7 and A8 would distort the
measurements. Minimal MCP with read sets (M4) pulled ahead of the fault
scenarios, because weakness 6 cannot be tested without a server. Five
decision points E1–E5; E2 (cascade ablation) decides the further path.

**Open for the client**: see the report at the end of the session and
`docs/roadmap.md`, section "Decisions".

## 2026-12-01 – Client decisions, A1 fixed

**Decided:** (1) Privacy Wikidata as recommended → ADR-0013. (2) M0 before
testbed phase 2, close the scope gap immediately. (4) ADRs 0001, 0002,
0003, 0006, 0008, 0011 accepted. (5) `scripts/test.sh` stays the core
test, `make test` from M2.

**A1 fixed.** `schema/004_function_privileges.sql`: execute right on all
functions revoked from `PUBLIC` and `lm_reader`, also for future
functions; `lm_reader` gets back only reading functions;
`invalidate_dependents` with a fixed `search_path`. Besides the `grant` in
`003`, the cause was the default right of `PUBLIC` on functions.
Regression test `examples/03_function_privileges.sql`: red without `004`
("lm_reader was allowed to execute: select invalidate_dependents…"), green
with `004`. The trigger path (retraction → wave) keeps working. Open:
there is no dedicated worker role with write rights yet; until M2 the DB
owner writes.

**Open (3): recommendation on A4 "stop on unchanged value".** Model:
"early cutoff" in incremental build systems. Proposal:
- Marking stays as in ADR-0003: immediately and transitively `stale`
  (readers never see anything stale as current).
- If recomputing a claim yields the same value and status, a new version
  with the new edges is still written (provenance stays honest).
- A dependent whose changed inputs are all "replaced equivalently" is not
  recomputed but gets a new version with the same value and re-attached
  edges, without calling the deriver. The wave stops there, and
  `provenance()` points to the current roots.
- Only permitted for derivers that read nothing but the values of their
  inputs. Derivers that read lineages (`current_value` with `contested`,
  `supported_finding`) declare this and are always recomputed.
- "Same" is initially an exact JSON comparison, later a value contract per
  term (weakness 5).
- Can be switched off, so the cascade ablation (M6) can measure with and
  without.
Rejected: keep using the old version (provenance then points to retracted
roots); do not mark dependents at all (contradicts ADR-0003).

**Open (6): where costs arise.** Only with model calls; data sources and
Postgres cost nothing besides compute time and disk (OpenAlex and OSV
terms not yet checked):
- M6 cascade ablation: fixed answering model across all arms and
  questions.
- M8 science: extraction per paper (two extractors per weakness 2),
  relevance check per piece of evidence (weakness 1).
- M9 MemDerive: the benchmark's fixed external answering model (GPT-5.6
  Sol); according to the paper two-digit dollar amounts per run and system
  (summary only read).
Amounts can only be estimated once the number of questions or the topic
subset is fixed; no prices from memory.

## 2026-12-01 – ADR-0014, M0, testbed phase 1

**Approval:** ADR-0014 as recommended, then M0 and phase 1.

**Security note on `004`** (automatic check): `alter default privileges in
schema public revoke … from public` is ineffective, because schema-level
default privileges cannot revoke PUBLIC's global right. Confirmed:
`examples/99_privilege_allowlist.sql` is red without the fix. Fixed with
`schema/005_default_privileges.sql` (global entry for the migration role).
The allowlist check runs as the last example and fails as soon as
`lm_reader` may execute a function that is not allowed.

**M0** (`5bb0cd4`): `006` (A5 depth, A7 `observation_is_current`, A10),
`007` (jobs with lease, readiness, lost update from C10), `008`
(ADR-0014, shadow path A8, `retract_claim` A9). New finding A10 while
working on A7: `claim_evidence` ran as a view with owner rights,
`lm_reader` from project B saw 8 instead of 6 versions. Regression tests
in `examples/04_core_fixes.sql`. One test failure was an artefact: `now()`
is constant within a transaction, so a lease of 0 s never expires within
the same `DO` block; the test now uses a negative lease. Cross-check "red
without the fix" only done for A1, A10 (on the DB) and the allowlist; for
A4/A5/A7/A8/A9 the tests exercise new functions that did not exist before.
Open from M0: A3 (erasure of derived content) needs an ADR and a decision;
A6 (status history) is not part of M0.

**Phase 1:**
- Environment: Python 3.12 missing, 3.15 used; venv under
  `~/.venvs/layered-memory`; data under `~/layered-memory-data`, because
  the repo lives in iCloud Drive.
- API limits checked beforehand (`action=paraminfo`): `rvlimit` up to 500,
  with content 50 per request.
- Entities: the first rule returned 50 pairs, including the historical
  Kingdom of Great Britain (Q161885) with London. Rule extended with
  P576, frozen again: 49 states, 49 capitals.
- Survey without content (172 requests): 50,209 revisions in the window
  2016-12-01 to 2026-12-01, 13.17 GB raw content. Largest items: Q1085
  (0.97 GB), Q649 (0.88 GB), Q90 (0.79 GB). Runtime 50 min instead of about
  3 min due to a local network outage (DNS error at 07:37); the retry
  worked.
- Trial run with content (Q1844, Q1848): 762 revisions, 18 requests, 47 s,
  104 KB cache, 44 changes in the stream. Full run started afterwards
  (with `caffeinate`).
- Full run finished (until 09:48, 97.7 min, exit 0): 49 capitals, 1,171
  network requests, 50,209 revisions in the window, 3 of them unreadable
  (hidden). Stream: 7,292 rows (733 initial state; added 2,826, changed
  3,643, removed 823). By property: P1082 4,962, P17 961, P6 914, P2046
  304, P2044 151. Disk: cache 203 MB, stream 7.6 MB (instead of 13.17 GB
  raw content). sha256 of the stream in the manifest. The stream contains
  no user or comment fields (checked with grep).
- Notable: P1082 makes up 68% of the stream; P6 (head of government) is
  personal data, but a public office and a Wikidata item – relevant for
  ADR-0013 only if lineages were derived from it.

## 2026-12-01 – Testbed phase 2 (L0)

- `testbed/load_l0.py`: stream → `observations`, IDs via uuid5 from
  statement, revision and kind of change, so that runs and `lm_ref` have
  the same IDs. `testbed/ontology.sql` with six terms under `place`.
  `Makefile` with `test` and `testbed-l0`.
- Run: 7,292 observations in 4 s (6,469 `source`, 823 `retraction`),
  2,003 current `source` observations, 385 lineages, DB 18.6 MB. A second
  run inserts nothing (idempotent). No jobs yet, because no derivers are
  subscribed yet.
- Finding: 47% without reference → one lineage `wikidata:unreferenced`.
  Most frequent lineages: statistiques.public.lu, grao.bg, two Wikidata
  items as "stated in". Details and assumptions: open-questions #17.

## 2026-12-01 – View (stage 1)

- Wish: be able to look at the whole thing visually. Decision: a local,
  self-contained HTML file from the testbed DB (`testbed/viz.py` +
  `viz_template.html`, `make viz`), without server and without external
  libraries; data stays under `$LM_DATA_DIR/viz/`. Place names in
  `testbed/labels.json` (one API request, `wbgetentities`, labels de/en
  only).
- Stage 1 shows L0: key figures, observations per month by property, city
  × year (click opens the city), provenance strands per statement with
  supersession chain, retractions, point in time and lineage.
- First insights from the view: peaks in early 2018 and late 2025 are mass
  edits (Vienna: all historical population figures changed in one step in
  2018); Luxembourg has the most observations with 766. Such waves are
  the natural stress test for the cascade.
- Planned: stage 2 (after phase 3) layer graph L0 → L1 → L2 for one claim
  with `provenance()`; stage 3 (after phase 5) waves per replay step
  (which claims `stale`, jobs, deriver calls vs. carry-forwards per
  ADR-0014).

## 2026-12-01 – Testbed phase 3 (derivers)

- `testbed/derivers.py`: five derivers (current_value, population_series,
  population_density, growth_rate, ranking_by_population), each with
  `targets`/`gather`/`compute`; `compute` pure and tested without DB
  (`test_derivers.py`, 17 tests). Idempotent registration from Python
  (`register`), subscriptions without subterms. New terms and index
  `observations_term_entity` in `testbed/ontology.sql`.
- Trial run of current_value over all 1,346 targets (without writing):
  initially Bern 2024 = 4,419 inhabitants, because district values (P518)
  counted as the total. Rule added (exclude P518/P1539/P1540). Afterwards
  1,312 claims, 34 without a valid value, 12 `contested`. Rules:
  open-questions #18.
- Unit QIDs checked via `wbgetentities` instead of from memory; two input
  errors found in Wikidata along the way ("2021", "Metra" as unit).

## 2026-12-01 – Testbed phase 4 (worker)

- `testbed/worker.py`: `route_outbox` → `claim_jobs` (limit 1) → deriver →
  `record_claim_version`/`retract_claim`/`carry_forward_claim_version` →
  `complete_job`, one transaction per job; errors via `fail_job` (the
  attempt is counted again after rollback). `--until-idle` for replay,
  otherwise `LISTEN outbox` + polling every 5 s.
- Initial state + Dec 2016 (837 observations): 1,825 jobs, 576 claims,
  4.8 s, nothing `stale`, no open or failed jobs.
- Whole stream afterwards in one go (6,455 observations): 10,524 jobs in
  126 s; end state 1,522 claims (1,156 population figures, 49 each of
  series/densities/states/heads of government, 47 growth rates, 17
  rankings), 12 `contested`, 51 retracted, 0 without an L0 root.
- Crash test (M2 acceptance): abort after 700 jobs and in the 900th job
  before the commit → restart → same end state (md5 over all current
  claims). `make testbed-crash`.
- Findings (early cutoff does not take effect when loading in one go;
  `claim_jobs` scales with the queue): open-questions #19.

## 2026-12-01 – View stage 2 (provenance tree)

- `viz.py` additionally exports current claims and their edges (1,471
  claims, 2,945 edges). New section "Provenance tree": one claim on the
  right, layers to the left down to L0, edges coloured by role, a click
  makes a claim the root.
- Example Vienna: density 4,890 /km² rests on 2 observations of one
  lineage (statistik.at); growth 1.23 %/year on 30 claims and 29
  observations from 3 lineages, most of them from a mass edit (rev.
  681482569, 2018-05-19) without reference.
- Finding: duplicate years in time series (26 pairs), open-questions #20.

## 2026-12-01 – Testbed phase 5 (replay and checks)

- `testbed/replay.py`: stream month by month (120 steps, first step =
  initial state + Dec 2016), per step load, worker until idle, four
  checks, a row in `testbed/results/run-<date>.csv`.
- Deviation from the plan: loss-free check not against a second DB
  `lm_ref`, but against a complete recomputation in memory
  (`testbed/reference.py`) with the same pure compute functions, without
  jobs/cascade. It checks exactly the incremental part (routing,
  invalidation, carry-forward, worker) and takes 0.2 s instead of ~1 min
  per step.
- Deviation from the plan: cross-check offline against the cached Wikidata
  revisions at the end of the step (20 per step, 2,400 in total) instead
  of 2,400 API requests. Checks diff → L0 → current value against the
  Wikidata state (= extraction check, review B7).
- Run 1 (points in time as in Wikidata): all 120 steps loss-free, with L0
  root, check 2,400/2,400. 19,397 jobs, 15,078 deriver calls, 548
  carry-forwards without a call (ADR-0014 takes effect with monthly
  steps, unlike when loading in one go), 0 errors. Median 134 ms/month,
  p95 1.0 s, max 7.9 s (June 2018, Vienna mass edit, 2,014 jobs).
- Joint review of open-questions with the user (multiple choice with
  recommendations): all recommendations accepted, for #14 all four
  adoptions. Decisions noted directly in open-questions.
- #20 implemented (point in time → year in `derivers.claim_conditions`).
  Run 2: still all green, 1,445 claims, 28 `contested` (previously 12),
  552 carry-forwards, median 145 ms, max 7.8 s.

## 2026-12-01 – E1: claim_jobs, bottleneck report

- `schema/009_claim_jobs_scaling.sql`: candidates in order (depth, ID),
  `job_ready` only up to the limit. Run `run-2026-12-01-e1`: max 7.8 s
  → 2.2 s, first step 4.3 s → 1.2 s, median 127 ms, same result, all
  checks green. Limit of 5 s per month met (E1).
- `testbed/results/bottlenecks.md`: Postgres carries domain 1; no reason
  for a graph database/queue. Early cutoff only takes effect in steps (552
  carry-forwards month by month, 0 in one go). Measurement gaps: repeated
  computation per step, reading during a wave (M4), synthetic
  multiplication (#6).
- Mishap while measuring: `EXPLAIN ANALYZE select
  invalidate_dependents(…)` executes the function and set claims in
  `lm_testbed` to `stale`. Test data only; worker until idle, loss-free
  afterwards. Lesson: measure writing functions only in a transaction with
  rollback. Incidentally an example for ADR-0014: 9 jobs, 1 deriver call,
  4 carry-forwards, 50 ms.

## 2026-12-01 – M4: minimal MCP with read sets

- SDK checked instead of assumed: `mcp` 2.3.0, API `MCPServer`/`@tool`/
  `run("stdio")`; the client attribute is called `structured_content`.
- `schema/010_read_sets.sql`: sessions, read sets, edges episode → read
  version (with scope rule), `record_episode`, trigger reports affected
  episodes on a non-equivalent new version or retraction, also across
  equivalent chains (v1 ≡ v2 → v3). Test `examples/05_read_sets.sql`.
- `testbed/mcp_core.py` (logic), `mcp_server.py` (7 tools),
  `questions.md` (10 questions), `mcp_acceptance.py` (on a DB copy),
  `mcp_smoke.py` (real stdio). Acceptance: 10/10 questions, revision IDs
  via MCP = `provenance()` as owner; reading as `lm_reader`; weakness 6:
  changed Vienna population → both claims of the episode that were read
  reported as `changed`.
- Finding and fix: read set over the whole session too coarse (1,104 edges
  after one broad query) → now applies per task. open-questions #21.

## 2026-12-01 – M5 (part): fault scenarios

- Worker resolves derivers by (name, version), so that shadow versions have
  their own code (`derivers.BY_KEY`).
- `testbed/faults.py`, one copy of `lm_testbed` per case:
  1. Vandalism (Vienna 2025 ×10, then back): density 4,890 → 48,900,
     Vienna briefly rank 1 in the 2025 ranking; afterwards all values
     identical.
  2. Retraction of the lineage `url:pop-stat.mashke.org` (26
     observations): 38 dependent claims changed, 0 outside, 144 jobs.
  3. Contradiction (+5%, other lineage): `contested` + 1 review item.
  4. New subscription (elevation level) during the run: only the city with
     a new observation gets a claim (no backfill, #22).
  5. Density v2 in shadow: `shadow_diff` 4,892 vs. 4,892.447, active claim
     stays from v1.
- Open in M5: implement the value contract (weakness 5, ADR-0015), named
  decision rule of the live layer (weakness 7), gating when reading during
  a wave.

## 2026-12-01 – M5 complete: value contract, decision rules, gating

- **Value contract (ADR-0015, weakness 5):**
  `schema/011_value_contracts.sql` with `term_contracts`,
  `unit_conversions`, `canonical_conditions` (rules `year`, `number`,
  `quantity`), `values_equivalent` (`exact`, `relative`, `set`).
  `record_claim_version` and the shadow comparison use both. Relative
  tolerance compares against the anchor of the equivalence chain, not
  against the predecessor, otherwise drift (1,000 → 1,005 → 1,009 → 1,012
  would each be < 1%). Test `examples/06`: 300 K, 300.0 K and 26.85 °C one
  claim, 310 K a second.
- Testbed: contract for `place.population` (point in time → year) does not
  replace the rule from `derivers.claim_conditions`, but makes it binding
  in SQL. Values stay exact (#23).
- **Decision rules (ADR-0018, weakness 7):** `testbed/live.py`, MCP tools
  `answer`, `list_rules`. Rules `deriver_primary@1`, `latest_recorded@1`,
  `most_lineages@1`, `most_lineages@2`.
- **Gating (ADR-0019):** `schema/012_wave_gating.sql` with `wave_status`
  (for lm_reader, allowlist extended) and `release_if_settled`; the worker
  creates a release when idle; `query_claims`/`answer` with `consistency`
  (auto|live|release) and `read_from` per row. Test `examples/07`.
- **Measurement** (`results/run-2026-12-01-m5.csv`, run without external
  load): results of all 120 steps identical to E1, runtime +3% (sum 22.7 s
  instead of 21.9 s, max 2.2 s). 119 releases, 131,619 member rows. A
  first run in parallel with the core tests showed up to 13 s per step:
  external load on the same instance, not the contract. Lesson: measure
  runtimes only without parallel tests.
- **Acceptance M5** (`make testbed-m5`, on a copy):
  - Weakness 5: 1,506 claims, all conditions canonical.
  - Weakness 7: 26 contested population figures. Finding: the rules hardly
    differ on this data. `latest_recorded@1` always agrees with the
    deriver (which already picks "referenced, then most recent");
    `most_lineages@1` does not decide 25 times (1:1 lineages), once
    differently (Prague 1880: 162,323 according to the deriver, 350,000
    from two lineages, one of them unreferenced); `most_lineages@2` does
    not decide there. Contested values here are almost always a tie
    between two lineages.
  - Gating: in the middle of the wave (Vienna ×10, one job computed)
    `live` returns population 20,282,890 and no density (stale), `auto`
    from the release population 2,028,289 and density 4,890 – consistent
    with each other. After the wave a new release, `auto` reads live.
- Regression: M4 acceptance, smoke test (10 tools), five fault scenarios
  green.

## 2026-12-01 – Erasure, rollout, English docs, M6 cascade ablation

- **Erasure per person** (ADR-0017 point 3, schema/015–017, example 9):
  request → retractions with the same data key → recomputation → purge of
  derived values, run outputs, review items, cache vectors. Three rounds of
  security review findings fixed (shadow runs without claim versions,
  reversible content hashes, link from request to person); runs are now
  found through `derivation_run_inputs`. Known limit: shadow runs from
  before 017.
- **wave_status** only for the reader's own scope (schema/013, finding from
  the push review).
- **Rollout** (#22, ADR-0020, schema/014): elevation band reaches 45/45
  cities; density v2 shadow → promote → all 46 densities from v2.
- **Two tolerances** (#23, ADR-0022, schema/018). Replay with 1 % cutoff
  tolerance on population: −1.8 % computations, 43 derived claims deviate
  (density ≤ 0.82 %, growth ≤ 0.11 pp), 18/120 steps loss-free. Not worth
  it here; cutoff stays exact.
- **Docs in English**, README with screenshots of the view
  (`docs/img/testbed-wikidata/`).
- **M6 cascade ablation** (ADR-0021, `testbed/ablation.py`): 100 real
  changes (40 densities, 30 growth rates at depth 2, 30 rankings), 7 prompts
  each, Haiku 5.5 via `claude -p`; Sonnet 5.5 on 20 items. Pilot v1 found a
  ranking measurement problem (model's own definition of "European
  capital", outside knowledge); fixed, pilot v2 counted.

  Stale-answer rate, Haiku (n = 100 per cell):

  | arm | basis in context | no basis |
  |---|---|---|
  | full (cascade) | 0 % | 0 % |
  | direct only | 4 % | 30 % (growth, depth 2: 100 %) |
  | off (stale) | 7 % | 100 % |
  | raw (L0 only, model computes) | 0 % stale, 98 % fresh | – |

  Exact McNemar, stale yes/no, paired: with basis full vs. off 0:7,
  p = 0.016; full vs. direct 0:4, p = 0.125; without basis full vs. off
  0:100, full vs. direct 0:30, both p < 0.001. Sonnet (20 items) same
  pattern: with basis off 2/20 stale (p = 0.5), without basis 20/20.

  Findings:
  - H1 holds (by construction): if only the derived claim is served, no
    cascade means stale answers, every time, for both models.
  - H3 holds: "direct dependents only" leaves every depth-2 growth rate
    stale without basis. Depth matters.
  - H2 holds weakly: with the new basis in the context the model recomputes
    almost always (density: always). The residual 7 % stale answers come
    from two patterns: the stale ranking contains a city the new inputs no
    longer list and the model merges it in; or the basis is not enough to
    recompute (series without a 10-year span) and the model falls back to
    the stale derived value. PACMI's explanation is confirmed: with the
    basis in context the cascade adds little.
  - H4 mostly not as expected: raw L0 + model computation reaches 98 %
    fresh even for growth and ranking, at 2–5× the context (median 1,654
    vs. 344 characters for growth, 2,036 vs. 622 for ranking).
  - Consequence for the core argument (#13): the cascade's answer benefit
    is real where the basis is **not** delivered with the claim; at depth 1–2
    with small inputs a model can recompute from raw data. The case for the
    cascade therefore rests on (a) answers that cite derived claims without
    their full basis, (b) depth and breadth where raw context does not fit
    or cannot be recomputed by the model (domain 3), (c) cost per answer,
    (d) traceable state independent of the answer model. To be tested in
    domains 2 and 3, not assumed.
  - Limits: one domain with depth ≤ 2, small model plus a 20-item
    cross-check, one run, temperature not controlled, harness context that
    Claude Code adds (constant across arms).

## 2026-12-02 to 2026-12-06 – M7: security domain (PyPI + OSV), E3

**Data** (ADR-0023, open questions #25, #26). OSV serves no history, so
the advisory history comes from the git repositories OSV imports from
(PyPA, GitHub reviewed); releases from the PyPI JSON API for the top 200
packages plus their resolver closure; 2024-12-02 to 2026-12-01 day by
day. Final L0: 7,511 observations, 333 of them retractions. Data fixes on
the way: YAML scalars kept as strings, file moves within one commit,
`requires_dist` null as no dependencies (marked as assumption), commit
times compared in UTC (195 deleted advisories had stayed alive).

**Derivers**: `pkg.affected` (L1), `pkg.resolved` (L1), `pkg.vulnerable`
(L2+, recursive over the dependency graph, cycles expanded inline),
`pkg.safe_upgrade` (L3). Final state: 9,629 `pkg.affected` (276
contested between PyPA and GHSA), 5,074 `pkg.resolved`, 5,074
`pkg.vulnerable`, 199 `pkg.safe_upgrade`; claim depth up to 6.

**Vulnerability identity**: the OSV cross-check first disagreed in 20 of
197 groups. Causes: the UTC sort bug, groups split when only one source
lists the other's id, aliases OSV adds from sources not read here. Fixed
by the alias closure at derivation time (user decision, #26) and an
alias-aware cross-check: 195 of 195 agree.

**Acceptance** (`make security-accept`): retracting the group
`GHSA-hq85-5cpj-mr62` (two advisories) removes 200 `pkg.affected` and
changes exactly the 200 `pkg.vulnerable` above them, loss-free.

**Replay**: all 730 days loss-free against the full recomputation, every
claim grounded, no failed job; 1.04 million jobs, 0.70 h compute
(`security-run-2026-12-06.csv`). Batching (weakness 8, `--batch`)
measured before the later fixes: 1.2× faster in total (ADR-0024).

**Bottleneck measurement, E3** (`testbed/results/bottlenecks.md`,
ADR-0024, ADR-0025). The cost per job rose with the history and with the
graph size. Five causes, all in the core or in one deriver query, each
found from a rising ms/job, located with `EXPLAIN (ANALYZE)` and confirmed
by a rerun with the same result: invalidation plan after a recursive CTE
(019), dead entries in the queue indexes (020), `claim_jobs` sorting the
whole queue (021), the resolved closure joining after the recursion
(deriver), `NOT IN` over the grounded set past `work_mem` (022). After
the fixes: 1.98 / 1.85 / 1.92 ms per job at 1× / 10× / 100× (2.8 million
jobs, 6.7 million edges); `provenance()` and `invalidate_dependents()`
1–2 ms median at every size. E3: Postgres holds; exit order AGE as read
index → Datalog only when recomputation volume is the bottleneck
(ADR-0025).

Process notes: a first claim that 019 had fixed the slowdown was wrong
(the main cause was queue bloat, 020); a 10× measurement was discarded
because PEP 503 canonicalisation folded the copy suffix `--x` away and
the copies had no dependency edges (`multiply.py` now uses `-x<i>`); the
first 100× rerun was stopped after 22 h when the daily provenance check
turned out to scan quadratically (022).

Open: `release_if_settled` 6.8 s per call at 100× (not analysed);
weakness 3 (lineage independence of PyPA and GHSA) reported, not
corrected; batching not remeasured with all fixes; domain 1 run times
predate 019–022.

## 2026-12-07 – M8: science domain (OpenAlex + Retraction Watch), E4

**Access** (open question #27, ADR-0026). OpenAlex needs an API key since
2026-02-13 (free key, $1 per day; read at run time, never stored). The
Retraction Watch CSV (Crossref, GitLab) states no licence; Crossref asks
for a citation (**Assumption:** local research use without redistribution
is fine). Author names never stored: author ids become HMAC pseudonyms
before caching; Retraction Watch is reduced to ids, dates, nature, reasons.
Whole fetch: about 60 requests, under $0.01.

**Selection.** Topic T11057 "Cardiac Ischemia and Reperfusion": 132
retracted works with a Retraction Watch record, 390 citers, 480 controls
(1,002); later a lab-dense supplement of 900 works (#28). Retraction
notices and errata excluded after a first pull showed 38 notices among
the "citers".

**Model deriver.** `paper_claim` via `claude -p` (Haiku 5.5): core finding
plus up to three targets (HGNC symbol, role protective/harmful/unclear).
Pilot 47/47 parsed; full run 1,880/1,880, 0 failures, median 4.6 s per
call; a rerun makes no call (cache by extractor, prompt hash, work,
abstract hash). Sonnet 5.5 on 200 works: same target set in 138, roles
agree for 286 of 299 shared targets.

**Core changes.** schema/023/024 lineage gate (`evidence_needed` when a
finding falls below two lineages; first version gated every single-lab
finding, 346 of 496 – fixed to "on a drop"); schema/025 evidence locator,
checker verdicts and proposer error rate (weakness 1); schema/026
independent evidence groups by shared ancestors (weakness 3); worker
writes the deriver's confidence kind (`raw` for the model). ADR-0027.

**Replay** (1,902 works, 203 monthly steps): every step loss-free and
grounded, no model call; 132 retractions produce 710 / 898 / 1,255 /
18,041 new versions of claim / cites / finding / basis in their steps;
24 findings fell below two lineages and went to review. Acceptance
(`testbed/science/acceptance.py`): weakness 1 – proposal with a suitable
and a real but unsuitable paper rejected, two suitable papers accepted;
weakness 2 – another extractor version for one work leaves L0 unchanged
and changes only claims downstream of it; weakness 3 – author groups
lower than lineages for 70 of 251 findings.

**E4** (ADR-0028). Random sample: lineage counting downgrades 3 of 153
findings; too thin (911 labs on 1,002 works). With the lab-dense
supplement: 27 of 251 downgraded (echo), but echo findings do not contain
retracted papers more often, also per paper count (2 papers: 1 of 17 vs.
22 of 70); 1 of 214 retraction cases flagged earlier. 50 of the 132
retractions are paper-mill cases with different author names by design.
Positioning reformulated with the user: lineages make self-confirmation
visible, they do not detect coordinated fabrication.

Open: the second extractor measures agreement but does not feed
`contested`; "sudden accumulations of identically worded evidence"
(weakness 3) not detected; one topic only.

## 2026-12-07 to 2026-12-08 – M9: MemDerive integration, E5

**Prerequisites.** DeriveMem formal-set-v1.16 snapshot (data CC BY 4.0,
code Apache-2.0; DerivEval prompts MIT) under `$LM_DATA_DIR/memderive/`
with SHA-256. Decided with the user: Haiku 5.5 via `claude -p` as the one
fixed answer model for every system (the paper's model is outside the
budget, open question 29); generic derivers only.

**Harness.** DerivEval reimplemented where needed (BM25 over session
documents, k = 15; answer prompt v9; snapshot `score.py` and
`checkpoint_metrics.py` unchanged). Answers cached per system, model,
prompt hash and question; reruns make no call.

**Extraction and replay.** One call per session into typed facts (state,
retract, policy, complete): 781 sessions, 0 failures. `md.facts` and
`md.state` (history with the retracting event). All 10 worlds (4,692
events) replayed session by session: loss-free and grounded at every
step, 0 extraction misses.

**v1 – state cards only.** First context (flat state entries) gave 29 %
on the dev world tripops_w1; subject cards with linked subjects raised it
to 46 % there and were frozen before the held-out worlds. Over all 10
worlds: 49.4 % vs. BM25 57.8 % (236 vs. 110 discordant questions, p
1e-11), lower in every family and domain, worst on eduops (47.8 vs.
67.6 %). Fewer stale beliefs (15.9 vs. 19.6 %), refresh 44.4 vs. 41.7 %
(n.s.). The dev-world tuning did not carry over: the extraction loses
wording and side facts that set and semantic questions need.

**Hybrid.** Fixed and committed before its run: the first 5 subject cards
of v1, then the 10 best BM25 sessions (k = 15). 56.0 % vs. 57.8 % (118 vs.
90, p 0.06), stale beliefs 17.2 vs. 19.6 % (52 vs. 88 questions, p 0.003),
refresh 48.7 vs. 41.7 % (14 vs. 6 cells, p 0.12), preservation 83.4 vs.
87.8 % (unchanged cells p 0.69). Semantic family lower (p 0.04, one of
five tested).

**E5** (ADR-0029), decided with the user: worthwhile in the hybrid form.
Agent memory = state cards plus raw retrieval; positioning "complements
retrieval, fewer stale answers", not "more accurate". v1 reported as
negative. Paired tests in `testbed/memderive/significance.py`, results in
`testbed/results/memderive-*.json`.

Open: one answer model; held-out worlds now spent for tuning; the rules
family needs world rules that generic derivers do not have.

## 2026-12-08 – M10: usable MCP server over one pool

**Decisions** (with the user): one shared database `lm_pool` (world
knowledge in `public`, one project scope per MemDerive world), access
tokens bound to actor and scope (SHA-256 only, expiry, revocation; stdio
`LM_TOKEN`, HTTP bearer), new tool `recall` as the only free-text entry
point. ADR-0030.

**Schema.** 027: tokens, claims in the deepest scope of their inputs,
full-text indexes, proposal kind `contradiction`. 028: `claim_evidence_for`
(seeded recursion, lateral leaf lookup with an `offset 0` fence; the view
took > 2 min on the 100-fold graph, the function 26 ms) and partial
indexes for `wave_status` (590 → 1.5 ms). 029, after a security review of
the changes: proposals citing evidence outside their scope are rejected
before any check reads it, lineages count only visible observations,
derivers read under row-level security of the job's scope.

**Pool.** Wikidata, science, MemDerive and security replayed into
`lm_pool`, then one worker over the derivers of all domains: 1,063 steps,
all loss-free with provenance, 0 failed jobs. Each domain's loss-free
check had to be limited to its own terms first.

**Acceptance** (8/8). Two failures on the first run were in the
acceptance script (Wikidata area units, a contradiction with the
contradicted role as its "alternative") and one in the code: the
`finding.target` checker read `value.role`, but a contradiction stores the
alternative one level deeper, so every contradiction on a checked term was
rejected. Fixed in `review.py`.

**Load.** Without other load: 595–3,422 reads/s on the 100-fold security
graph (p50 1–2 ms). The load test found a planner trap in grouped recall
(a nested loop rescanning the scope per session: 87 → 19 ms after
fetching hit groups first).

**E5 transfer.** The hybrid context built from `recall` instead of the E5
code path. First version with Postgres `ts_rank_cd`: 48.4 % vs. hybrid
56.0 % (p 2e-9), contexts only 30 % overlapping – no IDF. Decided with the
user to implement the fixed design: `recall` now ranks with BM25 over
texts rendered by the domain modules; all 1,503 prompts are byte-identical
to the hybrid's, so the E5 result holds through the server without a new
model run. Cost of BM25 in Python: recall 18 ms, but one server process
saturates earlier (open question 30).

## 2026-12-08 – M11: continuous operation with dependency security

**Decisions** (with the user): use case dependency security, Composer +
npm, lockfiles from local git checkouts (configured outside the repo), all
advisories in public. ADR-0031.

**Versions.** Lockfiles pin versions and OSV gives events, so an order is
enough. Checked against the installed Composer 2.11 and npm's node-semver
on every version of the OSV exports: 0 mismatches in order and ranges once
Packagist bounds were read as Composer reads GHSA constraints (`>= X` and
`< X` take `X-dev`) and branch aliases (`8.x-dev`) were normalised. OSV's
own enumeration disagrees with Composer on 492 pre-release cases.

**Fan-out.** A public advisory could not reach a project's exposure:
jobs run under their event's scope with row-level security (ADR-0030).
schema/030 lets a subscription fan out into descendant scopes, one job per
scope, isolation kept.

**Security review, twice.** (1) The first sync loaded only advisories of
packages found in lockfiles – into public, so the selection leaked which
packages some project uses. Decided: all ~242,000 advisories in public.
(2) `record_observation` let any non-public token write and built the
entity from the scope name; now the capability `ingest` (schema/031) and a
project scope are required, and lockfiles count only in the job's own
scope. Found on the way: `scripts/issue_token.py` passed scope and actor
swapped since M10.

**Acceptance.** Two fixture projects with old dependencies: `npm audit`
81/81 at once; `composer audit` 46/61 – the 15 missing came only from
FriendsOfPHP, which OSV does not import. Added as a source (COMPOSER range
type, 55,999 cases against `Semver::satisfies`, 0 mismatches): 61/61, no
extra findings. Initial load 33 s sync + 959,866 fan-out jobs in 379 s; a
full cycle with network 40 s.

Open: real projects and the run over weeks (#31).
