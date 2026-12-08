# ADR-0030: Usable MCP server – shared pool, token auth, recall, proposals over MCP

Status: accepted (2026-12-08, roadmap M10). Pool layout, authentication
and the `recall` tool decided with the user on 2026-12-08.

## Context
M4 delivered a read-only MCP server for domain 1, with scope and actor
taken from environment variables of the server process. M10 asks for a
server that is usable across the three domains plus agent memory:
complete interface (`docs/mcp-interface.md`), review pipeline for
proposals, scope from authentication, reading from a release during a
wave, and an acceptance with ten questions per domain, weakness 1 over
MCP, scope tests of the MemClaw error class and a load test at E3 size.
E5 (ADR-0029) made "state cards plus raw retrieval" the default agent
memory; the M4 interface had no free-text tool and could not serve it.

Decided with the user on 2026-12-08 (all recommended options):
1. **One shared database `lm_pool`**: world knowledge of all domains in
   `public`, each MemDerive world as its own project scope below an org
   scope. One instance, as before (CLAUDE.md).
2. **Token table**: tokens bound to actor and scope, stored only as
   SHA-256, with expiry and revocation; stdio reads the token from
   `LM_TOKEN`, streamable HTTP takes a bearer token on every request.
3. **New tool `recall`**: state cards plus raw observations for a
   free-text question; the interface rule "no free text" is narrowed to
   "free text only in `recall`".

## Decision

### Authentication and scope (schema/027)
- `access_tokens(token_hash, actor_id, scope_id, label, expires_at,
  revoked_at, last_used_at)`. `issue_access_token(actor, scope, label,
  ttl)` returns the token once (`lm_` + 64 hex characters); only its
  SHA-256 is stored. `authenticate_token` checks hash, expiry and
  revocation; `revoke_access_token` takes effect on the next request.
  `lm_reader` has no access to the table or the functions.
- `scripts/issue_token.py` issues, lists and revokes tokens. Tokens never
  go into the repository, logs or chat.
- The MCP server (`testbed/mcp_server.py`, SDK mcp 2.3.0) derives scope
  and actor only from the token: stdio checks `LM_TOKEN` at start and
  fails fast; HTTP uses the SDK's `TokenVerifier` per request (401 for
  none, wrong, expired or revoked tokens). No tool takes a scope, actor
  or token parameter.

### Claim scope and derivers under row-level security
- A derived claim lives in the deepest scope of its inputs
  (`input_scope`/`deepest_scope`); inputs from scopes that are not on one
  path raise an error instead of creating an edge across a scope
  boundary.
- The worker runs derivers on a second connection as `lm_reader` with
  `app.scope` set to the job's scope, so a deriver reads only that scope
  and its ancestors – the same row-level security as a model session.
  `testbed/pool.py` combines the derivers of all domains for one worker
  over the pool.

### recall (schema/027, `mcp_core.recall`)
- BM25 (k1 1.5, b 0.75, tokens `[a-z0-9]+`), the ranking of the E5
  baseline and hybrid context. Document text per term from the domain
  modules (`RECALL_TEXT`: MemDerive renders state cards and sessions
  exactly as E5 does), otherwise the flattened string and number values.
- `within=own` (agent memory) ranks over the whole own scope, so the
  statistics are exact. `within=visible` (world knowledge in ancestor
  scopes) cannot load the whole corpus: it takes the 200 best Postgres
  full-text candidates (`jsonb_to_tsvector('english', …)`, GIN indexes,
  `ts_rank_cd`) plus subjects named in the question and reranks them
  with BM25, with IDF over the candidates only.
- Returns the best state cards (all current claims of one subject,
  `terms` filter, e.g. `md.state`) with version ids and lineages, and the
  best raw observations, optionally grouped by a payload key (`session`).
  `within=own|visible`, `observed_until` (observation time) and `as_of`
  (knowledge time) as in the typed tools. Every item carries its ids, so
  citations stay checkable with the typed tools.

### Proposals and contradictions over MCP (schema/027, 029; `review.py`)
- `propose_claim` and `report_contradiction` store a proposal in the
  session's scope; `review.py` lets registered rule checkers rate each
  evidence entry (verdicts as derivers of their own, never the
  proposer), then `evaluate_proposal` decides. A contradiction never
  changes a claim and always ends in review with the target version.
- Hardening after a security review of the M10 changes (schema/029):
  evidence the proposer's scope cannot see rejects the proposal at once,
  before any check reads its content, and lineages are counted only over
  visible observations, so a proposal cannot be used as an oracle on
  other scopes. Checkers rate only visible evidence and read only the
  proposal's scope and its ancestors.

### Read path at E3 size (schema/028)
- `claim_evidence_for(ids)` replaces the recursive `claim_evidence` view
  for given versions: the recursion is seeded with the ids, leaves are
  looked up laterally with an `offset 0` fence. Identical to the view on
  samples of 500 versions in three databases and on all versions of the
  core test. Partial indexes for open/failed jobs and stale versions per
  scope make `wave_status` cheap.

## Measurement

Pool (`make pool-db pool-replay`): Wikidata, science, MemDerive (one
scope per world) and security replayed into `lm_pool`, then one pool
worker until idle. 1,063 steps, all loss-free with provenance, 0 failed
jobs; 21,529 observations, 490,491 claim versions, 3.35 M edges, 2.9 GB.

Acceptance (`testbed/pool_acceptance.py` on a copy,
`testbed/results/pool-acceptance.json`), all eight checks pass:
- ten questions per domain over MCP, provenance checked against the raw
  observations read independently: Wikidata density reproduced from a
  population and an area leaf (0.5 %), every vulnerability of a package
  version found in an advisory leaf, science works and lab lineages
  equal to the paper leaves;
- weakness 1: two suitable papers from two labs accepted in the
  session's scope, a real but unsuitable paper rejected by
  `evidence_supports`; a contradiction backed by a paper with another
  role ends in review, one with unsuitable evidence is rejected; the
  public claim stays unchanged;
- scopes: a session of one MemDerive world reads nothing of another
  world, not even by direct id (claims, provenance, history,
  observations, proposals, recall), and cannot cite it as evidence;
- tokens: garbage, expired and revoked tokens refused; no tool takes a
  scope, actor or token; over HTTP a bearer token answers, none or a
  wrong one gives 401.

Load test (`testbed/load_test.py`, threads with their own token session
in one Python process, 30 s per level, no other load on the instance):

| Database, workload | Threads | ops/s | p50 / p99 per call |
|---|---|---|---|
| `lm_sec_x100` (E3 size: 1.34 M versions, 6.7 M edges), query_claims + get_provenance | 1 | 595 | 1.7 / 5.3 ms, 1.0 / 6.1 ms |
| | 4 | 3,422 | 1.3 / 2.8 ms, 0.7 / 2.8 ms |
| | 16 | 2,197 | 6.4 / 9.7 ms, 5.4 / 27.5 ms |
| `lm_pool`, mixed query_claims of three domains + recall (benchmark questions, own scope) | 1 | 173 | 1.1–1.5 / ≤ 5.5 ms, recall 18 / 24 ms |
| | 4 | 399 | 2.4–2.8 / ≤ 10.3 ms, recall 31 / 42 ms |
| | 16 | 371 | 12.3–13.1 / ≤ 28.1 ms, recall 135 / 181 ms |

The drop from 4 to 16 threads on `lm_sec_x100` is at least partly the
client (one Python process, GIL) on a 10-core machine; the test does not
separate client and server limits. On `lm_pool` this is visible: BM25 runs
in Python, so with 16 threads in one process throughput falls below the 4
thread level and every call waits for the interpreter; a deployment serves
more clients with several server processes. With `ts_rank_cd` ranking in
Postgres (first version) the same workload reached 693 ops/s at 16
threads, with recall at 32 ms for one thread. The load test found one planner trap
in `recall`: grouping hit sessions by joining them back to the
observations was planned as a nested loop (full-text estimate of one
row) and rescanned the scope once per group. Fetching the hit groups
first and aggregating them in one scan gives identical results on 289
questions of two worlds and cuts a call from 87 ms to 19 ms.

E5 transfer (MemDerive end questions, Haiku 5.5, prompt v9): does the
E5 default context survive the way through the MCP server, the shared
pool and a world's token scope? System `mcp` builds the hybrid context
(5 state cards + 10 sessions) from `recall` instead of the E5 code path.
- First version, `recall` ranked with Postgres `ts_rank_cd` (system
  `mcp_fts`, 1,503 answers): the contexts differed from E5 (mean Jaccard
  of the session sets 0.32, of the card subjects 0.25; all gold witness
  events in the context for 44.3 % of 1,462 questions vs. 48.6 % for the
  hybrid and 42.3 % for BM25). Answers correct 48.4 % vs. hybrid 56.0 %
  (McNemar p 2.3e-9) and BM25 57.8 % (p 1.6e-13); temporal (43 vs. 14
  discordant) and rules (61 vs. 24) lost most. Stale answers 15.2 % vs.
  17.2 % (p 0.045), but with fewer correct answers overall
  (`testbed/results/memderive-compare.json`, `-significance.json`).
- Cause: `ts_rank_cd` has no inverse document frequency; E5 fixed BM25.
  Decided with the user on 2026-12-08: implement the fixed design in
  `recall` (BM25 over the same texts) instead of accepting the loss. This
  is not tuning on the test set – no parameter was chosen by the result;
  the target is the context fixed before the E5 run.
- Second version (BM25): all 1,503 answer prompts of system `mcp` are
  byte-identical to system `hybrid`; mean Jaccard 1.0 for sessions and
  cards, witness coverage 48.6 % (`testbed/memderive/mcp_context_check.py`,
  `testbed/results/memderive-mcp-context.json`). With identical model
  input, the E5 result (56.0 %, fewer stale answers than BM25, p 0.003)
  holds for the MCP server by construction; no further model run was
  made, since a rerun would only measure the answer model's sampling
  noise.

## Consequences
- One server serves world knowledge and agent memory; scope and actor
  cannot be chosen by the caller. Revoking a token takes effect on the
  next HTTP request; a stdio server keeps its session until restarted.
- Derivers are subject to row-level security like models; a deriver that
  needs data from several scopes must be run per scope.
- `recall` is the only free-text entry point. Over the own scope it is
  exact BM25 and reproduces the E5 context; its cost grows with the size
  of the scope (all documents are loaded and ranked per call: 18 ms for a
  MemDerive world of ~470 events). Over visible scopes it is an
  approximation (candidates from Postgres full text). Both limits are
  open question #30.
- Contradictions and proposals for a term with `evidence_check` but no
  registered checker go to review ("evidence_unchecked"); only
  `finding.target` has a checker. Limits in `docs/open-questions.md` #30.

## Rejected alternatives
- **One database per domain or per agent**: no shared ontology and no
  agent memory next to world knowledge, which is the claim of the
  project; scopes and row-level security already separate agents.
- **Scope and actor as environment variables or tool parameters** (M4):
  any client could choose them; the MemClaw error class.
- **Plain tokens in the table, or JWTs**: a database leak would expose
  usable tokens; JWTs cannot be revoked without a deny list, which is a
  token table again.
- **OAuth authorisation server in front of the HTTP transport**: not
  needed for service tokens on one instance; the SDK's token verifier
  takes the same bearer tokens, an authorisation server can be added
  later.
- **No free-text tool** (keep "typed only"): E5 showed that state cards
  without raw retrieval lose to BM25; agents would fetch raw text outside
  the pool and lose provenance.
- **Postgres `ts_rank_cd` as the recall ranking** (first version): no
  IDF; measured 7.6 points below the E5 hybrid on MemDerive (above).
- **BM25 statistics in Postgres** (term and document frequencies per
  scope, kept up to date on write): would make `within=visible` exact and
  remove the per-call load of the own scope, at the cost of a statistics
  table per scope; not needed at the measured sizes (#30).
- **Embeddings for recall**: an extra model and index per write, personal
  data in vectors (CLAUDE.md), and no measured need yet.
- **Checkers that read every scope**: would let a proposal probe other
  scopes through its verdicts (security review, schema/029).
