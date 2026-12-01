# MCP interface

The MCP server is the only access point for models. The scope comes from the
session (authentication), never from a tool parameter. Every response
contains IDs and versions so that citations can be checked.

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

## Writing (proposals only)

### `propose_claim`
`term`, `subject`, `conditions`, `value`, `evidence`
(`[{kind, id, role}]`, mandatory). Response: `proposal_id` and the result of
the checks (`accepted`/`rejected`/`needs_review`) with a reason.

### `record_episode`
After a task is finished: task, approach, result, success measure.
Stored as an `episode` observation in the session's scope, content encrypted
if it contains personal data.

### `report_contradiction`
`version_id` + contradicting evidence. Creates a proposal, not a direct
change.

## Not provided

No tool for directly writing, changing or deleting claims. No free-text
search tool as the default; a similarity search (`find_similar`) returns only
IDs, which are then queried in a typed way.
