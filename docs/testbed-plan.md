# Testbed plan: layered-memory with Wikidata

Assignment for Claude Code. Stored in the repo as `docs/testbed-plan.md`. Builds on the existing schema (`schema/001–003`) and changes it only where explicitly stated here.

Result of domain 1 (screenshots: [`img/testbed-wikidata/`](img/testbed-wikidata/README.md)):

![Provenance tree from the Wikidata testbed](img/testbed-wikidata/provenance-tree-growth.png)

## Preparation: state of research

The memory mechanism is being researched intensively in 2026 (overview in `docs/prior-art.md`). Read before phase 1 and record adoptions in `docs/open-questions.md`:

- PACMI (arXiv 2610.05732): truth maintenance over agent memory.
- MemTX (arXiv 2607.23929): transactions, validation pipeline, typed repair.
- StateFuse (arXiv 2607.05844): immutable history, visible conflicts.
- MemDerive (arXiv 2610.25373): benchmark with a reference derivation per query.

The testbed therefore does not only check whether the mechanics work, but above all what is missing there: raw observations as the foundation and independence of evidence.

## Goal

Show that the layered memory, when knowledge is fed in step by step,

1. derives **correctly**: every claim follows traceably from L0,
2. stays **loss-free**: the incrementally updated state is identical after every step to a complete recomputation from L0,
3. is **fast** enough: runtime per step is measured and logged,
4. is **usable**: questions are answered through the MCP tools, with provenance.

The system is tested, not the truth of the content. L0 records what Wikidata claimed, when, and with which source.

## Data selection

- Entities: capitals of the states of Europe (via Wikidata query: instance of capital, or capital property P36 of the European states). Freeze the list on the first run and commit it as `testbed/entities.json`.
- Properties:
  - P1082 population (with qualifier point in time P585 and sources)
  - P2046 area
  - P17 country
  - P6 head of government/mayor (with start and end time)
- Period: revisions of the last ten years.

## Phase 1: fetch data

Script `testbed/fetch.py` (Python 3.12, `requests`).

1. For each entity, fetch the revision history via the MediaWiki API of wikidata.org (`action=query&prop=revisions`, with `rvprop=ids|timestamp|user|comment|content`, `rvslots=main`, paginated via `rvcontinue`).
2. For each revision, extract the claims of the four properties and diff them against the previous revision. Result per change: statement ID, property, value, qualifiers, references, rank, kind of change (added, changed, removed).
3. Output as a chronological stream `testbed/data/stream.jsonl`, one line per change.
4. Fetch politely: meaningful `User-Agent` with contact, at most one request per second, cache results (`testbed/data/cache/`) so that repeated runs do not reload anything.
5. Do not commit `testbed/data/`, only `entities.json` and a manifest with the number of revisions and hash of the stream.

## Phase 2: mapping to L0

Each line of the stream becomes an observation:

| Field | Content |
| --- | --- |
| `kind` | `source` (added/changed) or `retraction` (removed, with `supersedes_observation_id` pointing to the previous observation of the same statement) |
| `term_id` | ontology term per property, e.g. `place.population` |
| `payload` | entity, value, unit, qualifiers, rank, revision ID |
| `conditions` | point in time from qualifier P585, otherwise empty |
| `lineage_key` | first reference (e.g. statistics office URL or `stated in`), otherwise `wikidata-user:<name>` |
| `observed_at` | timestamp of the revision |

Ontology in `testbed/ontology.sql`: `place`, `place.population`, `place.area`, `place.country`, `place.head_of_government`, plus the derived terms from phase 3.

## Phase 3: derivers

As registered `derivers`, each deterministic (`kind = computation` or `rule`):

**L1**

- `current_value`: per entity, property and point in time the currently valid value. Preferred rank before normal. If there are several values with different lineages and a deviation above 1 %, the claim becomes `contested`.
- `population_series`: time series of the population per city.

**L2**

- `population_density`: inhabitants / area, depends on both L1 claims.
- `growth_rate`: growth per city over the available points in time.
- `ranking_by_population`: ranking of the capitals per year. Depends on all cities and is therefore the stress test for broad invalidation.

**Live (not stored)**

- Answers queries such as: Which capital has grown the most since 2018? Who was mayor of Y at point in time X? Answer always with derivation path and release ID.

## Phase 4: worker

`testbed/worker.py`: a real worker instead of a simulation.

1. Loop: `route_outbox()`, then fetch jobs with `FOR UPDATE SKIP LOCKED`, smallest depth first.
2. A job waits as long as one of its inputs is itself `stale`.
3. Derivers as Python functions per `derivers.name`, result via `record_claim_version()`.
4. `NOTIFY outbox` as wake-up call, plus polling every 5 s as a fallback.

## Phase 5: replay and check

`testbed/replay.py` feeds in `stream.jsonl` in steps (default: one calendar month per step, selectable via parameter) and waits until no jobs are open. After each step four checks run:

| Check | Procedure | Passed if |
| --- | --- | --- |
| Loss-freeness | A second database `lm_ref` is recomputed completely from the L0 so far; compare active claims of both databases (term, subject, conditions, value, status) | identical |
| Provenance | For every active claim `provenance()` down to L0 | every claim has at least one non-retracted L0 root |
| Spot check | Sample of 20 current values against the Wikidata API at the revision time | matching |
| Runtime | Time from feeding in until no open jobs, number of jobs, maximum depth | logged, limit see acceptance |

Result per step as a row in `testbed/results/run-<date>.csv`: step, period, new observations, retractions, jobs, maximum depth, runtime in ms, result of each check.

## Phase 6: faults

After the regular run, dedicated cases as additional streams in `testbed/faults/`, each with an expected result:

1. **Vandalism:** population of a city multiplied by ten, reverted one revision later. Expected: density and ranking briefly wrong, afterwards identical again to the state before.
2. **Retraction of a source:** retract all observations of a lineage. Expected: only claims depending on it are recomputed, the rest untouched (check job count).
3. **Contradiction:** second value with a different lineage, 5 % deviation. Expected: `contested` and a review item.
4. **New property:** register a subscription for a new term, e.g. elevation (P2044), during the run. Expected: new observations reach the deriver without an existing edge.
5. **Model change simulation:** new version of a deriver in shadow mode. Expected: deviations as `shadow_diff`, active claims unchanged.

## Phase 7: use via MCP

Minimal MCP server `testbed/mcp_server.py` with `query_claims`, `get_provenance` and `get_history` according to `docs/mcp-interface.md`. Acceptance with ten fixed questions in `testbed/questions.md`, e.g. "Which capital had the highest population density on 2020-01-01, and what is that based on?" Every answer must name values and revision IDs that match `provenance()`.

## Acceptance

- All steps of the regular run: loss-freeness and provenance green.
- All five fault cases: expected result reached.
- Runtime: assumption ≤ 5 s per monthly step on a laptop; fix the value after the first run.
- `make testbed` runs everything from phase 1 to 6 reproducibly, `make testbed-offline` uses only the cache.

## Test domain 2: science with retractions

Goal: show how a retracted paper sends a wave through derived knowledge. Same phases and checks as above, own directory `testbed/science/`.

**Data**

- OpenAlex (works with references, concepts/topics, publication date), API without key, fetch politely.
- Retraction Watch database via Crossref (open CSV), with retraction date and reason.
- Selection: one delimited topic with known retractions (proposal: an OpenAlex topic with at least 30 retracted works in the period 2010–2025). Justify the choice and freeze it as `entities.json`.

**L0**

- `source`: per paper metadata, abstract, reference list; `lineage_key` = author group or lab (first and last authorship), so that self-citations count as one lineage.
- `retraction`: per retraction, `supersedes_observation_id` pointing to the paper, `observed_at` = retraction date.

**Derivers**

- L1 `paper_claim`: core statement per paper from the abstract. The only model deriver in the testbed (`kind = model`, prompt hash, `confidence_kind = raw`); reuse the result via the fingerprint.
- L1 `cites`: citation edge as a claim, deterministic.
- L2 `supported_finding`: claim supported by at least two papers with different lineage; grouping via topic and similarity of the L1 claims.
- L3 `research_basis`: per paper, how many still valid findings it rests on.

**Replay:** chronologically by publication, retractions at their date. In addition to the general checks:

- After each retraction: log the number of affected claims per depth.
- A `supported_finding` with only one lineage left must fall into the review queue.
- Count model calls; a repeated run with unchanged data must not produce a new call.

**Limit:** The core statements are model-generated and can be wrong. What is tested is the mechanics of the retraction wave, not the correctness of the content.

## Test domain 3: software security knowledge

Goal: real changes every day, deep dependency chains and direct benefit for agents that write code. Same phases and checks, own directory `testbed/security/`.

**Data**

- OSV (osv.dev): vulnerabilities with affected version ranges, change history via `modified`, retractions via `withdrawn`. Complete exports per ecosystem as ZIP.
- deps.dev or package registry (proposal: npm or PyPI) for package versions and dependencies.
- Selection: the 200 most used packages of an ecosystem with transitive dependencies, period two years.

**L0**

- `source`: per package version metadata and declared dependencies; per vulnerability every version of the OSV entry (new version when `modified` changes). `lineage_key` = reporting source (e.g. GitHub Advisory, PyPA, NVD).
- `retraction`: for `withdrawn` and for versions that narrow a version range.

**Derivers**

- L1 `resolved_dependencies`: resolved dependency tree per package version, deterministic according to the rules of the ecosystem (assumption: newest matching version at the point in time).
- L1 `affected`: whether a package version is directly affected by a vulnerability.
- L2 `transitively_affected`: affected via any dependency, with path.
- L3 `safe_upgrade`: smallest version without a known vulnerability of severity "high" or above.

**Replay:** day by day. In addition to the general checks:

- Spot check against the OSV query API for a sample of package versions at the respective state.
- Retraction of a vulnerability must resolve all `transitively_affected` above it, and nothing else.
- This is the main case for broad dependencies: a vulnerability in a base package affects thousands of claims. Measure batching here first.

**Limit:** Dependency resolution is simplified and does not exactly match the package manager. Document deviations, do not rebuild.

## Order of the test domains

First domain 1 (Wikidata) completely, because it makes the mechanics easiest to check. Then domain 3 (security) for breadth and depth of the graph, finally domain 2 (science) with the model deriver. The bottleneck measurement runs for all three, the report compares them.

## Weaknesses and countermeasures

Eight known weaknesses of the draft. Each countermeasure is implemented as its own schema file (`schema/005_…` ff.) and with its own test case in `testbed/weaknesses/`. Weaknesses 1 and 6 are critical, do them first.

| # | Weakness | Countermeasure | Test case |
| --- | --- | --- | --- |
| 1 | Cited evidence is checked only for existence, not for relevance | Evidence must point to a concrete location (field, value or text span). An independent checking deriver (other model or rule) rates each piece of evidence "supports / does not support"; computable claims are recomputed from the evidence. Hit rate per proposing model is tracked; models with a high error rate always land in the review queue | Proposal with real but unsuitable evidence must be rejected |
| 2 | Ingestion is already interpretation | Only the raw content is L0 (abstract, record). Every extraction is L1 and thus versioned and invalidatable. Two independent extractors per claim; deviation = `contested` | Change extractor version: only dependent claims change, L0 stays |
| 3 | Independence counted too naively | Provenance as a graph instead of a key: dataset, method, instrument and author group are observations of their own. Evidence is independent if it has disjoint ancestors. Sudden accumulations of identically worded evidence are flagged | Ten "labs" on the same dataset count as one lineage |
| 4 | Ontology as a single point of failure | Ontology changes are themselves observations. Terms are never deleted, only deprecated with a mapping to successors; the router uses old and new terms. The gardener proposes new terms when many observations find no matching one | Split a term: no subscription loses events |
| 5 | Identity of claims too strict | Conditions are canonicalised (units to SI, numbers normalised, tolerance classes per term). Equivalence of two claims is itself a derived, revocable claim (`same_as`) | 300 K and 300.0 K yield one claim, 300 K and 310 K two |
| 6 | Invisible dependencies through agents | The MCP server logs per session which versions were read (read set). `record_episode` takes over the read set automatically as edges. If knowledge that was read becomes invalid, the episode or agent gets a notification | Agent reads a claim, writes an episode; retraction of the claim marks the episode as affected |
| 7 | `contested` only shifts the decision | The live layer decides according to a named, versioned decision rule (e.g. "newest measurement", "most independent lineages"). The rule appears in the derivation path of the answer, alternatives are delivered along with it, an agent can request "strict" and then gets no decision | The same question with two rules yields traceably different answers |
| 8 | Cascade storms | Batching per claim and step; incremental aggregates (only account for the delta instead of summing anew); priority by usage; during a wave, reads come from the last consistent release; circuit breaker above a threshold of affected claims with a notification | Vulnerability in a base package (domain 3): reads stay consistent, runtime and job count are compared with and without batching |

**Limit:** There is no complete technical solution against targeted, coordinated manipulation with many real, seemingly independent sources. Measures 1 and 3 raise the effort and make anomalies visible.

## Comparison with the state of research

In addition to the three test domains:

1. **MemDerive as a benchmark:** adopt data and check scripts, connect layered-memory as the system under test. Report the result alongside the published values. The own loss-freeness test remains for the test domains. *Deviation (M9, open question 29): a different fixed answer model, so only BM25 in the same run is the yardstick, not the published values.*
2. **Benefit of the cascade:** PACMI found no significant effect of the cascade on final answers at small memory size. For each test domain, measure from which size and depth the cascade measurably improves answers compared with pure replacement without propagation (ablation: cascade off, direct dependents only, full).
3. **Independence of evidence:** in domain 2, measure how many `supported_finding` are downgraded when counting independent lineages instead of a simple evidence count, and whether this detects retracted findings earlier.

## Bottleneck measurement

The testbed should show in the very first run whether Postgres alone is sufficient. To be measured and reported in `testbed/results/bottlenecks.md`:

| Bottleneck | Measurement | Indication of need for action |
| --- | --- | --- |
| Broad dependencies | How often `ranking_by_population` is recomputed per step; share of jobs whose result is superseded again in the same step | more than one recomputation per claim and step |
| Diamonds in the graph | Claims that are recomputed several times in one wave; queries that see a half-updated state | every case |
| Consistency when reading | Compare queries during a running wave against the release state | every deviation without a release reference |
| Recursive search | Runtime of `invalidate_dependents` and `provenance` against edge count; additionally with the graph synthetically multiplied by 10 and 100 | disproportionate increase |
| Worker throughput | Jobs per second, waiting time in the queue | queue grows across steps |

Countermeasures only as prototypes and separately measurable: batching (combine jobs per claim and step, compute only after the smaller depth has finished) and, if the recursive search stalls, a comparison with Apache AGE. Do not build in a graph database or Differential Dataflow; the report should only say which bottleneck would justify a switch and from which size.

## Working method for Claude Code

- Phases in this order, one commit per phase with a working state.
- Schema changes only as a new file `schema/004_….sql`, do not rewrite existing files.
- Record deviations from the plan and open questions in `docs/open-questions.md`, do not decide silently.
- After phase 1 stop briefly and report the scope: number of entities, revisions and changes in the stream.
