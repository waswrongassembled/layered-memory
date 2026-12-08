# MCP interface

The MCP server is the only access point for models. The scope comes from the
session (authentication), never from a tool parameter. Every response
contains IDs and versions so that citations can be checked.

## Authentication (ADR-0030)

An access token (`scripts/issue_token.py`) belongs to one actor and one
scope; only its SHA-256 is stored, with expiry and revocation
(`schema/027`). stdio: token in `LM_TOKEN`, checked at start. Streamable
HTTP (`mcp_server.py --http`): `Authorization: Bearer <token>` on every
request, checked per request, so a revoked token stops working at once.
The session reads as `lm_reader` with row-level security on its scope and
the scope's ancestors. A token may carry capabilities (`schema/031`, closed
set): `ingest` allows `record_observation`; reading needs none.

## Reading

### `query_claims`
Typed query, no free text.

| Parameter | Type | Meaning |
|---|---|---|
| `term` | string | Ontology term, subterms optional |
| `subject` | string? | e.g. `material:X` |
| `conditions` | object? | Filter on conditions, e.g. `{"temperature_K": 300}` |
| `as_of` | datetime? | State of knowledge at a point in time |
| `release` | uuid? | instead of `as_of`: frozen state |
| `include_contested` | bool | Default `true` |

Response per hit: `claim_id`, `version_id`, `value`, `conditions`,
`status`, `confidence`, `confidence_kind`, `supporting_lineages`,
`contradicting_lineages`, `deriver`, `recorded_at`.

### `get_provenance`
`version_id` → derivation path down to the observations (deriver, role,
lineage). Observation contents only if visible in the scope.

### `get_observations`
Targeted access to raw data (`term`, `subject`, time range, `lineage`).
Intended for the live layer and for recomputation.

### `get_history`
`claim_id` → all versions with status and timestamps.

### `list_terms`
Excerpt of the ontology, so the model knows valid terms.

### `recall` (agent memory, E5)
`question` (free text), `as_of` (knowledge time), `observed_until`
(observation time of raw data), `k_cards`, `k_observations`, `group_by`
(payload key, e.g. `session`), `within` (`visible` | `own`), `terms`.
Returns the best **state cards** (all current claims of one subject, with
`version_id`, lineages) and the best **raw observations** or groups of them
(with `observation_id`), ranked by BM25 (k1 1.5, b 0.75, as the E5
baseline) over document texts supplied per term by the domain modules
(`RECALL_TEXT`, otherwise the flattened values). `within=own` ranks over the
whole own scope; `within=visible` reranks the best Postgres full-text
candidates and subjects named in the question. MemDerive showed that cards
alone lose to raw retrieval and cards plus raw retrieval cut stale answers
(ADR-0029), so recall always returns both; on MemDerive, recall serves
exactly the E5 hybrid context (ADR-0030).

### `answer`, `list_rules`, `wave_status`
Decision by a named rule with alternatives (ADR-0018); the rules; whether a
recomputation is running (reads then come from the last release, ADR-0019).

## Writing (proposals only)

### `propose_claim`
`term`, `subject`, `conditions`, `value`, `evidence`
(`[{kind, id, role, locator?}]`, mandatory). Response: `proposal_id` and the
result of the checks (`accepted`/`rejected`/`needs_review`) with a reason.
The proposal lives in the session's scope. Where the term's contract sets
`evidence_check`, every evidence entry needs a locator with a quote and an
independent checker's verdict (`testbed/review.py`, ADR-0027); without a
registered checker the proposal goes to review, never accepted unchecked.

### `get_proposal`
Status and checks of a proposal of the session's scope.

### `record_episode`
After a task is finished: task, approach, result, success measure.
Stored as an `episode` observation in the session's scope, content encrypted
if it contains personal data.

### `record_observation` (ADR-0031)
`term`, `source`, `content`, `ref?`, `observed_at?`. Raw data (L0) into the
session's own **project** scope, only with a token that has the capability
`ingest`; never into public or an org. The term's ingest function (domain
module, `INGEST`) parses and checks the content on the server – for
`dep.lockfile` the text of a `composer.lock` or `package-lock.json`, with
`source` = its path in the repository and `ref` = the commit. A new version
supersedes the previous one of the same entity and the dependent claims are
recomputed; the same content under the same ref is stored once.
`observed_at` must not lie in the future.

### `report_contradiction`
`version_id` + contradicting evidence (+ optional value and reason). Creates
a proposal of kind `contradiction` with the same checks; it always ends in
review and never changes the claim by itself.

### `list_affected_episodes`
Episodes of the scope whose read claims have changed since (weakness 6).

## Not provided

No tool for directly writing, changing or deleting claims. Free text only
in `recall` (decided 2026-12-08, ADR-0030): it searches raw observations and
state cards and returns them with their IDs, so every citation stays
checkable with the typed tools. No tool takes a scope, actor or token.
