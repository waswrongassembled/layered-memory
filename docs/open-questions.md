# Open questions

1. **Pilot domain:** see `use-cases.md`.
    → **Decided 2026-12-01:** test domains Wikidata → OSV → OpenAlex + Retraction Watch (briefing), MemDerive as benchmark.
2. **Ontology:** our own, an existing one (e.g. Wikidata, domain ontologies)
   or a mix? Who maintains it, and how are changes to terms handled without
   tearing the graph apart?
    → **Decided 2026-12-01:** our own lean terms with references to external IDs (e.g. `place.population` ↔ P1082); renaming only via a new term + alias, subscriptions follow aliases. → ADR-0016.
3. **Derivation logic:** Which derivers are rules, computations, models?
   How does a deriver decide on contradictory data: not at all
   (`contested`), weighted by uncertainty, or by lineage quality?
    → **Decided 2026-12-01:** flag, do not weight: a system rule picks the main value, a contradiction becomes `contested` + review item. Weighting by lineage quality at the earliest with data from domain 3.
4. **Ingesting unstructured sources:** Only structured raw data, or also
   automatic decomposition of texts (autoformalisation)? The second is
   considerably harder and the biggest source of loss.
    → **Decided 2026-12-01:** structured sources only for now. Texts at the earliest after M10, then as a model deriver via `proposals` with mandatory evidence, never directly into L0.
5. **Granularity of claims:** When are two conditions equal enough to be the
   same claim? Currently exact JSON comparison, which is too strict.
    → **Decided 2026-12-01:** normalisation of conditions per term, part of the value contract per term (with #14). → ADR-0015; first case: point in time → year (#20).
6. **Cost of invalidation:** At what graph size is the recursive CTE no
   longer enough? Measure before introducing a Datalog engine.
    → **Status 2026-12-01:** open, will be answered by the bottleneck measurement (domain 1: max. depth 3, no bottleneck in the CTE; synthetic multiplication still pending).
    → **Decided 2026-12-06 (E3, ADR-0025):** not reached up to 6.7 million edges (domain 2, 100-fold); `provenance()` and `invalidate_dependents()` follow the result size, not the graph size. Exit order and criterion in ADR-0025; `testbed/results/bottlenecks.md`.
7. **Confidence calibration:** Against which validation data are model
   derivers calibrated?
    → **Decided 2026-12-01:** Retraction Watch as the validation set for the model deriver in domain 3; calibration via reliability diagram, to be fixed before M8.
8. **Latent index:** Which embedding model, and is stage 2 worth it compared
   to typed queries at all? Decide only after measuring.
    → **Decided 2026-12-01:** measure first, from M4: MCP typed only for now; embeddings only if questions from `testbed/questions.md` cannot be answered with typed queries; local model preferred (GDPR).
9. **Consolidation into weights:** Deliberately left out. If later: only from
   claims with sufficient independent evidence, never from `user` scopes.
    → **Status 2026-12-01:** still left out.
10. **Erasure:** Granularity of data keys for episodes involving several
    people.
    → **Decided 2026-12-01:** one data key per affected person; episodes involving several people are encrypted per person. Erasure triggers normal invalidation, derived claims are recomputed or retracted. → ADR-0017 (proposed). **Open:** Retracting alone does not close A3, because derived values remain in plaintext; ADR-0017 proposes physically removing the derived content – to be confirmed.
11. **Scope inheritance:** strict rule "edges only upwards" (ADR-0008) or
    intersection of the source scopes as in MAP-Graph? The latter is more
    flexible but harder to verify.
    → **Decided 2026-12-01:** the strict rule from ADR-0008 stays; switch only for a concrete use case.
12. **Finer invalidation:** Before `stale`, check whether a claim is still
    supported via another, unaffected path (cf. Dependency-Guided Rollback
    Repair). Saves recomputations, makes invalidation more expensive.
    → **Decided 2026-12-01:** deferred; no need in domain 1 (max. depth 3, median 145 ms per month). Re-evaluate with OSV.
13. **Measure the benefit of the cascade:** PACMI found no significant effect
    on final answers at small memory size. Check explicitly in the testbed
    from what size and depth the cascade measurably improves answers.
    Refined after reading (`docs/research/pacmi.md`, `memderive.md`):
    The authors explain the null result by the new evidence almost always
    being in the answer context (explanation, not tested). The ablation should
    therefore additionally be split by whether the changed basis is in the
    context; target metric refresh on implicit changes (MemDerive).
    → **Decided 2026-12-01:** ablation with three variants (cascade on; L0 only + live computation; stale state), split by whether the changed basis is in the model context. Target metric: refresh on implicit changes (MemDerive).
14. **Adoptions from the research** (preparatory work per `testbed-plan.md`):
    value contract per term and semantic retraction (StateFuse →
    weakness 5), repair by type of dependent and gating of irreversible
    tools (MemTX → weaknesses 6 and 8), graded validity states (PACMI).
    Details and rationale in `docs/research/`; one ADR per adoption.
    → **Decided 2026-12-01:** adopt all four, each as its own ADR: value contract per term first (needed for #5 and early cutoff), repair by type of dependent with M5, gating of irreversible tools with M4, graded validity after that.
15. **Deviations from the testbed plan (decided 2026-12-01):** phase 1
    without `user`/`comment`, phase 2 `lineage_key` for unreferenced values
    `wikidata:unreferenced` (ADR-0013). Core corrections M0 before phase 2
    (`docs/roadmap.md`).
16. **Deviations in testbed phase 1 (2026-12-01), for confirmation:**
    - Python 3.15 instead of 3.12 (3.12 not installed); code written without
      3.13+ features.
    - Selection rule extended by "no dissolution date (P576)"; otherwise the
      historical Kingdom of Great Britain with London was included. Result:
      49 states, 49 capitals. Kosovo is included because Wikidata lists it as
      a sovereign state; transcontinental states only where Wikidata sets
      P30 = Europe. The rule is reproducible, but it is Wikidata's view, not
      ours.
    - Additionally fetched P2044 (elevation) so that fault scenario 4 runs
      on real data.
    - The cache does not store the full item JSON per revision, only the
      unchanged statements of the five properties (13.2 GB of raw content in
      the window, not sensible to keep locally). For L0 this is raw content
      in the sense of weakness 2; other properties require a new fetch.
    - Initial state: the last revision before the window start is carried
      along as `baseline`, otherwise unchanged values are missing.
    - Time window fixed: 2016-12-01 to 2026-12-01 (in `entities.json`).
    - Data directory via `LM_DATA_DIR` outside the repo, because the repo
      lives in iCloud Drive.
    → **Decided 2026-12-01:** all deviations confirmed.
17. **Mapping to L0 in testbed phase 2 (2026-12-01), for confirmation:**
    - Lineage from the first reference by precedence: "stated in"
      (P248) → `wd:<Q>`, "publisher" (P123) → `wd:<Q>`, URL (P854) → host
      only `url:<host>`, "imported from" (P143/P4656) → `imported:<…>`,
      otherwise `ref:<property>`; without a reference `wikidata:unreferenced`
      (ADR-0013). **Assumption:** The same source can appear under two keys
      (e.g. a statistics office as `wd:` and as `url:`); the count of
      independent lineages then overestimates. Reconciliation only once phase 3
      triggers `contested` too often.
    - Result: 385 lineages; 3,399 of 7,292 observations (47 %) without a
      reference, i.e. in one lineage. This considerably weakens the evidence
      for "independent lineages" in domain 1.
    - "Changed" also supersedes the previous observation of the same statement
      (the plan only mentions this for "removed"); otherwise old and new
      value counted as current at the same time. If a removed statement is
      created again later, the new observation supersedes nothing.
    - `references` itself not in the payload, only `reference_count` and the
      lineage (data minimisation; reference URLs are in the cache).
    - `conditions` only from P585, truncated by precision (`2011`,
      `2011-03`, `2011-03-01`). Start/end for P6 (P580/P582) stay in
      `payload.qualifiers`; phase 3 decides whether they become conditions.
    - Units not normalised (area in km², m², ha); phase 3 does that.
    - Driver `psycopg` 3.3.9.
    → **Decided 2026-12-01:** rule stays; reconciling the same source under two keys only once measurements show a distortion.
18. **Deriver rules in testbed phase 3 (2026-12-01), for confirmation**
    (`testbed/derivers.py`):
    - `current_value` per (term, city, point in time): `deprecated` and
      "no value" are dropped; preferred rank before normal; partial values with
      P518/P1539/P1540 (district, men only/women only) are dropped – otherwise
      Bern 2024 was reported with 4,419 instead of 146,455 inhabitants. For state
      and head of government, statements without an end time (P582) count, if
      present. Main value: referenced lineage before `wikidata:unreferenced`,
      then the most recent observation. **Assumption:** This selection is a
      system rule, not a statement of truth.
    - Other values: within 1 % → `supports`; above that and a different lineage →
      `contradicts` (→ `contested`); same lineage with a different value → no
      edge. Trial run: 12 of 1,312 claims `contested` (mainly Prague and
      Paris historically, elevation of Vienna and Riga).
    - Units only from a verified list (km², m², ha; m, ft; inhabitants,
      human); unknown units (e.g. "2021", "Metra" – input errors
      in Wikidata) and area values without units are discarded, not
      guessed. 34 targets without a valid value.
    - `current_value` reads provenance (`reads_provenance = true`), so it is
      never carried forward (ADR-0014); the four others read only values.
    - The plan lists `population_series` as L1; here it depends on the
      `current_value` claims (depth 2), so that rank and contradiction
      rules do not exist twice.
    - `population_density`: most recent point in time of the population
      divided by the most recent dated area, otherwise undated area.
    - `growth_rate` (term `place.population_growth`): CAGR from the most recent
      point in time to the most recent one at least 10 years earlier, otherwise to the
      earliest; year precision.
    - `ranking_by_population`: per year from 2010 (subject
      `capitals:europe`, condition `year`), per city the most precise point in time
      in the year. Cities without a value in the year are missing from the list.
    → **Decided 2026-12-01:** rules confirmed.
19. **Findings from testbed phase 4 (worker, 2026-12-01):**
    - One job = one transaction (`claim_jobs` with limit 1). Crash
      between and within jobs: same final state
      (`make testbed-crash`). The lease only takes effect with several processes.
    - Worker rules without schema change: an input job whose trigger
      is an equivalent version is skipped; a result equal to the
      current non-stale version (value + fingerprint) is not
      written; input jobs always recompute (carrying forward there would be
      wrong, because a new input has no edge yet).
    - **Early cutoff almost never applies when loading in one piece:**
      whole stream at once → 273 equivalent versions, but 0
      carry-forwards. Input jobs (depth 0) recompute the dependents
      before their invalidation job is due. The savings under ADR-0014
      therefore depend on the step size; phase 5 measures per month. Relevant
      for E2 (cascade ablation).
    - **Bottleneck `claim_jobs`:** checks `job_ready` for all waiting jobs
      before sorting and limiting → effort per job grows with the
      queue. Whole stream: 10,524 jobs in 126 s (12 ms/job),
      worker process 4 % CPU, so it is the database. Countermeasure (check
      first, then ready; batching) belongs to E1, not yet implemented.
    → **Decided 2026-12-01:** (E1) fix `claim_jobs`, runtime limit 5 s per monthly step.
20. **Duplicate years in population time series (finding from the view,
    2026-12-01):** Wikidata often lists the same city with point in time `2016`
    and `2016-01-01` as separate statements, sometimes with different
    values (Vienna 2016: 1,863,881 and 1,840,573 respectively). `current_value` treats
    this as two claims (condition differs), so no `contested`;
    `population_series` contains both points, `growth_rate` computes
    at year precision and can differ depending on the choice. Decision open:
    normalise points in time to the year (then `contested` on deviation)
    or leave as is. Extent: 26 pairs (city, year) with more than one
    population claim.
    → **Decided 2026-12-01:** truncate the points in time of the claims to the year (`derivers.claim_conditions`); L0 stays unchanged. Result: 1,445 instead of 1,471 claims, 28 instead of 12 `contested`, still loss-free.
21. **Findings and deviations from M4 (MCP, 2026-12-01):**
    - SDK `mcp` 2.3.0 (`mcp.server.mcpserver.MCPServer`), transport stdio.
      Scope and actor from the environment as a stand-in for
      authentication; real authentication is missing.
    - Reading via `lm_reader` with RLS; the server writes read set and episodes
      via an owner connection (no tool writes
      claims). **Assumption:** sufficient for the testbed; for operation a
      separate write role with only `record_episode`.
    - **The read set applies per task:** At first the session collected everything; after
      a broad query (all population figures) the next
      episode was attached to 1,104 claims and would have been reported as
      affected on almost every change. Now `record_episode` clears the read set.
      Open: broad queries stay coarse (whoever reads 1,000 values is attached to
      1,000); finer capture (only values actually used) needs
      cooperation from the agent.
    - `get_history` does not count towards the read set (history is not current
      knowledge); `get_provenance` does (all versions on the path).
    - Not implemented: `propose_claim`, `report_contradiction`,
      `find_similar`, releases as a read state. `as_of` returns the
      knowledge state of the database (`recorded_at`), in the testbed therefore
      replay time, not Wikidata time (review A6).
    - Episodes in the `public` scope are rejected (data protection);
      encryption under ADR-0017 not yet implemented.
22. **Findings from testbed phase 6 (fault scenarios, 2026-12-01):**
    - All five cases with the expected result (`make testbed-faults`).
    - A new subscription only reaches new observations; existing data
      is not derived retroactively (no backfill). This matches the
      plan, but is too little for operation: a new deriver
      needs a rollout over the existing data (job reason `rollout` exists in the
      schema, but is not used). Proposal: rollout command that creates targets
      from the existing data per subscription, with shadow mode first.
      → **Decided and implemented 2026-12-01:** ADR-0020, schema/014,
      `make testbed-rollout`.
    - Vandalism revert: values identical afterwards, but 5 new
      versions and no carry-forward – input jobs recompute (cf.
      #19). Provenance correctly points to the revert revision.
    - Shadow mode compares exactly: rounding to whole inhabitants/km² counts
      as a deviation. With a value contract (ADR-0015) a tolerance per term
      would be possible.

23. **Two tolerances instead of one (finding M5, value contract, 2026-12-01):**
    ADR-0015 provides one equality per term for early cutoff *and*
    supports/contradicts. In the testbed these do not fit together: with 1 %
    tolerance at the cutoff, density and growth would be carried forward from the old
    population figure and the check "loss-free against
    recomputation" would break, although nothing is wrong from a domain point of view. Implemented:
    contract for cutoff exact in the testbed; the 1 % for support stay in
    the deriver. Drift is guarded against (comparison against the anchor of the
    equivalence chain, example 6). Proposal: two fields in the
    contract (`agreement_tolerance` for support, `cutoff_tolerance` for
    carry-forward) and the loss-free check per contract instead of
    exact. Measurement for this in M6: How many recomputations does a
    cutoff tolerance save, and does it change answers?
    → **Decided 2026-12-01:** two tolerances (`agreement_tolerance`,
    `cutoff_tolerance`), loss-free check per contract, measure the effect in M6.
    New ADR, ADR-0015 amended.
    Implemented: ADR-0022, schema/018.
24. **Decision rules do not act on derived values (M5,
    ADR-0018):** `answer` with `latest_recorded@1` can return a
    different population figure for Vienna, but the density stays computed from the
    stored main value. Options: (a) leave it and flag it in the
    answer, (b) recompute dependent values live with the chosen
    alternative (only possible for pure computation derivers),
    (c) a separate L1 track per rule. Recommendation (a) now, (b) if agents
    actually need it in M6.
    → **Decided 2026-12-01:** (a) flag, (b) only on demand
    from M6.
25. **OSV has no history (M7 preparation, 2026-12-02):** the testbed plan
    assumed every version of an OSV entry is available ("new version when
    `modified` changes"). The per-ecosystem exports and the OSV API only
    serve the current state. Options: (a) git history of the advisory
    databases OSV imports from (PyPA, GitHub), (b) GitHub only, (c) current
    snapshot only, no replay. Also open: ecosystem (npm or PyPI), scope,
    resolution rules.
    → **Decided 2026-12-02:** (a) PyPA + GitHub reviewed advisories via
    git, ecosystem PyPI, top 200 + closure over two years day by day,
    fixed environment without extras. ADR-0023. Consequence: the
    cross-check against the OSV API is only possible for the final state.
26. **Vulnerability identity across sources (M7, 2026-12-03):** the OSV
    cross-check showed one vulnerability in two groups when only one
    source lists the other's id (GHSA without aliases, PYSEC with CVE and
    GHSA). Options: (a) alias closure computed by the deriver from the
    current advisories, (b) keep the group per record, document double
    counting.
    → **Decided 2026-12-03:** (a). ADR-0023 amendment.
27. **Science domain access, size and author privacy (M8, 2026-12-07):**
    OpenAlex requires an API key since 2026-02-13 (free key: $1 per day;
    without: $0.10 per day and no cursor paging); the Retraction Watch CSV
    (Crossref, GitLab) states no licence; author names are personal data
    (review A2, C13). Options: key vs. keyless vs. snapshot; ~300 / ~1,000
    / ~3,000 works; topic; lineage from hashed author ids vs. institution.
    → **Decided 2026-12-07:** free key at run time (`LM_OPENALEX_KEY`);
    ~1,000 works (132 retracted seeds, 390 citers, 480 controls), Haiku
    extraction with a ~200-work second extractor sample; topic T11057
    "Cardiac Ischemia and Reperfusion"; lineage from HMAC pseudonyms of
    author ids, salt outside the repository, no names stored. ADR-0026.
    Deviation from the plan: findings grouped by target symbol instead of
    embedding similarity (deterministic for the loss-free check).
28. **E4 inconclusive on the random sample (M8, 2026-12-07):** 911 labs
    on 1,002 works, so lineage counting can hardly downgrade anything
    (3 of 153 findings). Options: (a) lab-dense supplement (all works of
    the topic by the labs with a retraction and as many control labs,
    ~700 more extractions), (b) accept the null result, (c) report and
    retest in M9.
    → **Decided 2026-12-07:** (a). With it E4 stays negative for
    retractions (echo findings are found, 27 of 251, but do not predict
    retractions); positioning reformulated, not cut (ADR-0028).
29. **MemDerive: answer model, deriver scope, context form (M9,
    2026-12-07/08):** the paper's fixed external answer model is outside
    the budget (#6), so results cannot be placed next to the published
    values as `docs/testbed-plan.md` planned. Deriver scope: generic or
    per-world rules. After v1 (state cards only) lost clearly to BM25:
    (a) test a hybrid fixed in advance, (b) accept, (c) iterate further.
    → **Decided 2026-12-07:** one fixed Claude model (Haiku 5.5 via
    `claude -p`) for every system, BM25 run alongside as the yardstick;
    generic derivers only. **Decided 2026-12-08:** (a), then hybrid as
    the default agent-memory context and positioning as "complements
    retrieval, fewer stale answers" (ADR-0029). Open: the held-out worlds
    are spent; any further tuning needs a new split or benchmark version,
    and a second answer model would show whether the effect depends on
    Haiku.
30. **Limits of the M10 server (2026-12-08, ADR-0030):**
    - `recall` loads and ranks the whole own scope per call (exact BM25,
      18 ms for ~470 events); for agent memories of 10^5 observations it
      needs BM25 statistics in Postgres. Over visible scopes it reranks
      200 full-text candidates, so IDF is approximate and a document
      outside the candidates is never found.
    - BM25 runs in the server's Python process: one process saturates
      at a few hundred reads/s (load test, 16 threads).
    - Only `finding.target` has a rule checker; proposals and
      contradictions for other terms with `evidence_check` always go to
      human review. Review items have no MCP tool for the reviewer.
    - A derivation whose inputs come from several scopes not on one path
      fails instead of being split; derivers run per job scope.
    - The E5 transfer holds by construction (identical prompts) with one
      answer model; the open points of #29 remain.
31. **M11 open points (2026-12-08, ADR-0031):**
    - Real projects: the list of local checkouts
      (`~/.config/layered-memory/projects.json`) and the target database
      (`lm_pool` for the MCP server) are needed for the run over weeks.
    - npm pre-releases: our ranges follow OSV (pre-releases ordered
      normally, as `satisfies` with includePrerelease); plain `satisfies`
      differs on 7,775 pre-release cases. Whether `npm audit` reports such
      versions is untested (the fixtures lock no pre-releases).
    - Initial load cost grows with the number of scopes (one fan-out job
      per record and descendant scope: ~1 M jobs for 4 scopes, ~10 M for
      40). Option: fan out only to scopes that hold input data of the
      deriver.
    - Severity: GHSA's level only; Drupal, FriendsOfPHP and malware
      entries are UNKNOWN (CVSS vectors are not scored).
    - No notification: new exposures are visible over MCP and in
      `cycles.jsonl`, nobody is told.
    - Review items still have no MCP tool for the reviewer (#30).
32. **Document prototype open points (2026-12-12, ADR-0033):**
    - Corrections across a window boundary are ignored; a late page goes
      into the last window and cannot be moved into an earlier one. Option:
      a superseding page observation with the other window.
    - Whole-batch writes are dominated by input edges (10,000 per version,
      each through the edge-scope trigger). A claim over many inputs could
      reference a set of inputs instead of one edge per input.
    - The safe-cut rule for windows uses local signals only; its quality on
      real scans is unknown.
    - `doc_lineage` keeps region IDs and subjects after a purge, which is
      fine only for content-free IDs (batch + position). With batch IDs
      that can carry personal data, purge_erasure must also pseudonymise
      the lineage rows of the affected subject (a controlled exception to
      the append-only trigger).
