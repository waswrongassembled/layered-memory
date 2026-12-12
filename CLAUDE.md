# CLAUDE.md – layered-memory

Short version for every session. Details live in `docs/`; this file only
points there.

## Goal

A traceable knowledge pool for AI agents: every statement can be traced
back to its source and is recomputed automatically when its basis changes.
Aimed at three weaknesses of today's models: losses when retrieving through
text, conclusions without a basis, echo chambers from pure self-checking.
→ `README.md`

## Positioning

The memory mechanism (history, provenance, cascade, checks) is well
researched in 2026 (PACMI, MemTX, StateFuse, MemoRepair, MAP-Graph,
MemClaw …): adopt it, don't reinvent it. Own contribution: raw observations
as the foundation, counting independent lineages (makes self-confirmation
visible; does not predict retractions, E4/ADR-0028), ontology subscriptions
for new data, agent memory and world knowledge in one model (agent memory as
state cards plus raw retrieval: fewer stale answers, not more accurate ones,
E5/ADR-0029).
→ `docs/prior-art.md`, `docs/research/`

## Architecture in brief

- **L0** `observations`: append only; errors are superseded by a new
  observation (`supersedes_observation_id`).
- **L1…Ln** `claims`/`claim_versions`: derived claims with evidence,
  versioned; edges `claim_inputs` with role
  `derived_from|supports|contradicts|condition`. Contradiction → `contested`.
- **Live**: at query time, not stored; answer with derivation path, decision
  rule (name@version) and where it was read from (live or release).
- Outbox → router (`route_outbox`, ontology subscriptions) → jobs by depth;
  retraction → `invalidate_dependents` (transitive). Gardener + samples for
  missing edges. New derivers: shadow → rollout over existing data → promote.
- Models: read via MCP (typed), write only as `proposals` with mandatory
  evidence.
- Scopes as a tree `public → org → project/user`; edges only to the own
  scope or ancestors. A claim lives in the deepest scope of its inputs;
  derivers read under row-level security of the job's scope.
- MCP: scope and actor only from an access token (stdio `LM_TOKEN`, HTTP
  bearer); free text only in `recall` (state cards + raw observations); raw
  data only via `record_observation` into a project scope with the token
  capability `ingest`.
- Public changes reach project claims through fan-out subscriptions
  (schema/030): one job per descendant scope, each reading under its own
  scope. Public content must never be selected by private data.

→ `docs/architecture.md`, `docs/adr/`, `docs/mcp-interface.md`,
`docs/validation.md`

## Decisions made (do not overturn without asking)

- Postgres first, one instance, outbox + worker. No graph database, no
  differential dataflow, no message queue unless measurements justify it.
  Apache AGE at most as an intermediate step if recursive queries get stuck.
- Claims with evidence instead of truths. No claim without evidence. No edge
  across scope boundaries.
- Test domains in this order: Wikidata → software security (OSV) → science
  with retractions (OpenAlex + Retraction Watch, the only model deriver).
  MemDerive as external benchmark.
- Most important measurement: benefit of the cascade (ablation,
  `docs/open-questions.md` #13). If PACMI's null result holds, a core
  argument wobbles.

Plan and countermeasures for the 8 known weaknesses: `docs/testbed-plan.md`.
Roadmap: `docs/roadmap.md`.

## Way of working

- Push back when an approach has weaknesses. Clarify wrong premises first.
- Don't guess: check versions, APIs, data formats, numbers. Mark assumptions
  as **Assumption**. Never invent sources, URLs or function names.
- Every architecture decision as a new ADR in `docs/adr/` (numbered
  sequentially; Status, Context, Decision, Consequences, Rejected
  alternatives).
- Change the schema only through new files `schema/0xx_…`; never rewrite
  existing ones.
- Deviations from the plan and open questions go into
  `docs/open-questions.md`; don't decide silently.
- Small commits with a working state. `scripts/test.sh` (core test, no
  network) and `make test` (Python tests) must be green after every commit.
  Push to `origin/main` after each completed milestone. GitHub Actions
  (`.github/workflows/ci.yml`) runs both plus a gitleaks scan on every push
  and pull request; "green" means CI green. Fix or report a red run at once.
- Language: all documents, code, identifiers, comments and commit messages
  in English (decided 2026-12-01). Older German code comments and SQL
  messages are translated when a file is touched. Conversation with the
  user is in German.
- Dates in documents as ISO (2026-12-01).
- Privacy: no personal data in the `public` scope, logs or embeddings; when
  fetching external data, fetch only what is needed.
- The repository is public. Every push runs `scripts/pre-push.sh` (install
  with `make hooks`): gitleaks plus a check against local secret values,
  project names/paths from `projects.json` and
  `~/.config/layered-memory/forbidden.txt`. Never commit client names,
  tokens, or content about other internal products.
- Be polite to external APIs: User-Agent with contact, rate limit, cache.
- Measure run times only without parallel load on the same Postgres
  instance.

## Commands

```bash
# Start Postgres 16 locally (Homebrew, no autostart at login)
brew services run postgresql@16
pg_isready

# Load schema + examples into a fresh DB; aborts on any error/assert
./scripts/test.sh lm_test        # drops and recreates the DB lm_test

# Interactive
psql -d lm_test

# Testbed (Python environment lives outside iCloud)
python3 -m venv ~/.venvs/layered-memory
~/.venvs/layered-memory/bin/pip install -r testbed/requirements.txt
export LM_CONTACT=<contact for User-Agent>   # required, never in the repo
export LM_DATA_DIR=~/layered-memory-data     # data outside the iCloud folder
~/.venvs/layered-memory/bin/python testbed/fetch.py all       # phase 1
LM_OFFLINE=1 ~/.venvs/layered-memory/bin/python testbed/fetch.py stream  # cache only

make test          # core test (scripts/test.sh) + Python unit tests
make hooks         # pre-push secret scan (needs: brew install gitleaks)
make testbed-l0    # new DB lm_testbed: schema, testbed/ontology.sql, stream → L0
make testbed-worker # run derivers until nothing is open
make testbed-crash # crash test (M2 acceptance)
make testbed-replay # phase 5: replay month by month + checks → testbed/results/
make testbed-mcp   # M4 acceptance: 10 questions, weakness 6, MCP smoke test
make testbed-faults # phase 6: five fault scenarios
make testbed-m5    # M5 acceptance: value contract, decision rules, gating
make testbed-rollout # rollout of new derivers over existing data (#22)
make viz           # generate the view and open it in the browser
make security-fetch  # domain 2: PyPI releases + advisory history (git clones in $LM_DATA_DIR/security/repos)
make security-replay # domain 2: new DB lm_security, replay day by day + checks
make security-accept # domain 2: retraction acceptance + OSV API cross-check (final state)
make test-security   # domain 2 end to end on synthetic data (part of make test)
make science-fetch   # domain 3: OpenAlex selection + works, Retraction Watch (needs LM_OPENALEX_KEY,
                     #   LM_LINEAGE_SALT at run time; both live in ~/.config/layered-memory, never in the repo)
make science-extract # domain 3: paper_claim extraction via claude -p, cached (rerun = no call)
make science-replay  # domain 3: new DB lm_science, replay month by month + checks
make test-science    # domain 3 end to end on synthetic data (part of make test)
make memderive-extract # MemDerive (ADR-0029): fact extraction per session via claude -p, cached
make memderive-replay  # new DB lm_memderive, replay all worlds, contexts at checkpoints + end
make memderive-answer  # answers (Haiku via claude -p, cached) for bm25, lm, hybrid
make memderive-score   # scores, maintenance metrics, paired tests → testbed/results/
make test-memderive    # MemDerive adapter smoke test, no network/model (part of make test)
# Screenshots for docs/img/: serve $LM_DATA_DIR/viz via `python -m http.server`
# (file:// is blocked for Playwright), capture sections, stop the server.

make deps-fetch      # M11: OSV exports Packagist + npm (conditional GET), FriendsOfPHP (git pull)
make deps-version-check # M11: Composer/npm version order + OSV/FriendsOfPHP ranges vs. composer and node-semver
make deps-db         # M11: new DB lm_deps (schema + deps ontology)
make test-deps       # M11: smoke test, synthetic data + temporary git repos (part of make test)
make test-docs       # prototype: documents from scanned pages, synthetic batch (part of make test)
make docs-bench      # prototype: regrouping cost per change, 10,000 pages, whole batch vs windows (ADR-0033)
~/.venvs/layered-memory/bin/python testbed/deps/cycle.py --db dbname=lm_pool [--config F]  # one operating cycle
~/.venvs/layered-memory/bin/python testbed/deps/audit_compare.py --db dbname=lm_deps --config F  # vs composer/npm audit
~/.venvs/layered-memory/bin/python testbed/deps/launchd.py --db dbname=lm_pool --hours 6 [--install]  # schedule
make pool-db         # M10: new DB lm_pool, schema + all four ontologies (ADR-0030)
make pool-replay     # M10: Wikidata, science, MemDerive (scope per world), security into lm_pool + pool worker
~/.venvs/layered-memory/bin/python testbed/pool_acceptance.py   # M10 acceptance on a copy of lm_pool
~/.venvs/layered-memory/bin/python testbed/load_test.py --db dbname=lm_pool --workload pool --out F  # no other load
~/.venvs/layered-memory/bin/python testbed/memderive/mcp_context_check.py  # recall vs E5 hybrid context, offline

# Access tokens (scope + actor come only from the token; printed once, stored as SHA-256;
# never put a token into the repo, logs or chat)
~/.venvs/layered-memory/bin/python scripts/issue_token.py --db dbname=lm_pool --scope <uuid> --actor <uuid> --label <text> [--capability ingest]
~/.venvs/layered-memory/bin/python scripts/issue_token.py --db dbname=lm_pool --list   # or --revoke <id>

# MCP server: stdio with LM_TOKEN, or streamable HTTP with a bearer token per request
claude mcp add layered-memory -e LM_DB=dbname=lm_pool -e LM_TOKEN=<token> -- \
    ~/.venvs/layered-memory/bin/python testbed/mcp_server.py
~/.venvs/layered-memory/bin/python testbed/mcp_server.py --http --port 8765
```

`scripts/test.sh` loads `schema/*.sql` and `examples/*.sql` in file name
order. New schema files and examples are tested automatically.

## Files

| Path | Contents |
|---|---|
| `schema/001_core.sql` | Tables |
| `schema/002_functions.sql` | Triggers, router, invalidation, check pipeline, provenance |
| `schema/003_rls.sql` | Row-level security per scope |
| `schema/004_…` ff. | Changes, one file per topic |
| `examples/` | Scenarios with `assert` (= tests) |
| `testbed/security/` | Domain 2 (PyPI + OSV): fetch, resolver, derivers, replay (ADR-0023) |
| `testbed/science/` | Domain 3 (OpenAlex + Retraction Watch): fetch, model extraction, derivers, replay, acceptance (ADR-0026) |
| `testbed/memderive/` | MemDerive benchmark: harness (BM25, prompt v9, scoring), extraction, derivers, replay, hybrid context, significance (ADR-0029) |
| `testbed/mcp_server.py`, `testbed/mcp_core.py` | MCP server (stdio/HTTP, token auth) and its tools incl. `recall`, proposals, contradictions (ADR-0030) |
| `testbed/review.py`, `testbed/pool.py` | Review pipeline for proposals (rule checkers); derivers of all domains for the pool worker |
| `scripts/issue_token.py` | Issue, list, revoke access tokens |
| `testbed/deps/` | M11 dependency security (Composer + npm): OSV + FriendsOfPHP advisories, version order, lockfiles, exposure, cycle, launchd (ADR-0031) |
| `testbed/docs/` | Prototype: pages as immutable L0, documents as a correctable grouping, corrections, undo, two-phase page deletion (ADR-0032); stable IDs in a lineage table, windows for large batches, cost measurement (ADR-0033) |
| `docs/img/<testbed>/` | Screenshots of the view per testbed |
| `docs/testbed-plan.md` | Testbeds, weaknesses, bottleneck measurement |
| `docs/open-questions.md` | Open decisions |
