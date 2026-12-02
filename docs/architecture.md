# Architecture

## 1. Two axes

The system has two axes that should not be confused.

**Derivation layers (vertical):** How far is a statement from the
observation? L0 log → L1…Ln derived claims → live layer.

**Memory types (horizontal):** What does an agent use the memory for?

| Type | Content | Where it lives |
|---|---|---|
| Working memory | current context of a task | context window, not persisted |
| Episodic | what happened in an interaction, with outcome | L0, observation kind `episode` |
| Semantic | statements about the world | L1…Ln, claim types of the ontology |
| Procedural | approaches that have demonstrably worked | L1…Ln, claim type `procedure`, evidence = successful episodes |
| Weights | knowledge consolidated into the model | outside this system (see §8) |

Consolidation here means: a deriver condenses episodes into semantic or
procedural claims, with edges to the episodes. This keeps it traceable which
experiences a rule was learned from, and the rule becomes invalid if those
experiences are retracted.

## 2. Layers

```
            ┌──────────────────────────────────────────────┐
  L3 Live   │ derivation at query time from L1…Ln (+ L0)   │  not stored,
            │ result with derivation path + release ID     │  reproducible via release
            └───────────────▲──────────────────────────────┘
            ┌───────────────┴──────────────────────────────┐
  Caches    │ latent index per model · full text · views   │  disposable
            └───────────────▲──────────────────────────────┘
            ┌───────────────┴──────────────────────────────┐
  L1…Ln     │ claims / claim_versions                      │  versioned,
            │ claim_inputs (supports/contradicts/derived)  │  invalidatable
            │ derivation_runs (deriver, version, inputs)   │
            └───────────────▲──────────────────────────────┘
                            │ outbox events → router → jobs
            ┌───────────────┴──────────────────────────────┐
  L0 Log    │ observations: measurement, source, experiment,│  append-only,
            │ episode, human judgement, retraction         │  truth of the system
            └──────────────────────────────────────────────┘
  Cross-cutting: scopes · ontology · review queue · releases · keys
```

The number of layers is not fixed. A layer is simply the depth in the
dependency graph. Example, materials research:
L0 measurement series → L1 calibrated measured value → L2 material property
under condition → L3 live: "Which material meets requirement A?"

Real example from the Wikidata testbed (more in
[`img/testbed-wikidata/`](img/testbed-wikidata/README.md)): L0 revisions on
the left, L1 yearly claims, L2 series, L3 growth rate on the right.

![Provenance tree from the Wikidata testbed](img/testbed-wikidata/provenance-tree-growth.png)

## 3. Terms

**Observation:** What the system cannot exactly reproduce by itself.
Immutable. Errors are superseded by new observations
(`supersedes_observation_id`), e.g. "instrument X was miscalibrated".
Every observation has a `lineage_key` (lineage: lab, study,
instrument), so that independent evidence can be distinguished from
dependent evidence.

**Claim:** Derived. Logical identity = (type, subject, conditions).
Versions hang beneath it. Status: `active`, `stale`, `contested`,
`superseded`, `retracted`.

**Edge:** Version → input (observation or other version) with role
`derived_from`, `supports`, `contradicts`, `condition`.

**Deriver:** Registered function with version and kind (`rule`, `model`,
`human`, `computation`). Every claim names its deriver.

**Ontology:** Terms with hierarchy and units. Claims and observations are
tagged with terms. For knowledge it replaces the grid of the weather world:
through it the router finds out who is responsible.

**Scope:** Visibility area with hierarchy (e.g. `public` → `org` →
`project`). Edges may only point to the own scope or ancestors.

**Release:** Frozen state of a set of versions. Responses refer to a release
so that they are reproducible and citable.

## 4. Flows

### 4.1 New observation

1. Insert into `observations` (terms, conditions, uncertainty, lineage).
2. A trigger writes an outbox event in the same transaction.
3. Router: `match_subscriptions` finds derivers whose subscription matches the
   term or a parent term → jobs.
4. Derivers compute new versions. Supporting and contradicting inputs are
   stored as edges with a role. If there is a contradiction, the version
   becomes `contested`.

### 4.2 Correction or retraction below

1. New observation with `supersedes_observation_id` (recall, calibration
   error, retracted study).
2. `invalidate_dependents` marks all dependent versions transitively as
   `stale` and creates jobs by depth (smaller first = layer by layer upwards,
   like the listeners of the weather platform).
3. New versions are created, old ones remain as history.

### 4.3 Model learns something

1. The model calls `propose_claim` (MCP) with a claim and cited evidence IDs.
2. Entry in `proposals`. Automatic checks run (`validation.md`).
3. Passed → accepted as a claim with deriver `proposal:<model>` and
   edges to the cited evidence. Failed → rejected with a reason.
   Unclear → review queue.
4. A claim without evidence cannot be accepted. This is the most important
   rule against hallucination in the memory.

### 4.4 Episode becomes experience

1. After a task the agent writes an `episode` observation
   (task, approach, result, measurable success).
2. A consolidation deriver condenses similar episodes into a `procedure`
   claim ("For problem P, approach V works, 7 of 8 cases").
3. If an episode is retracted or failures are added, the claim is
   re-evaluated.

### 4.5 Query

1. The model queries in a typed way via MCP (`query_claims` with term,
   conditions, point in time) and receives records with IDs, version,
   uncertainty, evidence summary.
2. For the live layer a deriver derives the result at query time
   and returns the derivation path and the release ID.
3. If needed: `get_provenance` down to the observations.

### 4.6 Gardener

Nightly run with three tasks:
- **Missing edges:** similarity search between new observations and
  existing claims without an edge → review item `missed_dependency`.
- **Samples:** re-derive random claims completely
  (`sample_for_audit`). If the result differs, an edge is missing somewhere.
- **Gaps:** thinly supported or contested claims → entry
  `evidence_needed` with a suggestion which observation would best
  settle the question.

## 5. Components

| Component | Task | Technology |
|---|---|---|
| Log | observations | Postgres, trigger forbids UPDATE/DELETE |
| Blob store | large raw data | S3-compatible |
| Outbox | events transactionally | table + `NOTIFY` as wake-up call |
| Router | event → subscription → job | worker, `FOR UPDATE SKIP LOCKED` |
| Deriver | computing | one worker per deriver, versioned |
| Invalidation | find dependents | recursive CTE |
| Checker | check proposals | pipeline of individual checks |
| Gardener | gaps and missing edges | nightly job |
| MCP server | access for models | `mcp-interface.md` |
| Latent index | fast access per model | pgvector, rebuildable |

## 6. Time

Bitemporal: `valid_from`/`valid_to` for validity in the domain,
`recorded_at`/`superseded_at` for the knowledge state of the system.
`claims_as_of` answers "What did we know on date X?".

## 7. Uncertainty

Claims carry `confidence` and `confidence_kind` (`deterministic`,
`calibrated`, `raw`). In addition, `claim_evidence` provides per version the
number of supporting, independent (different `lineage_key`) and
contradicting pieces of evidence. Ten pieces of evidence from the same study
count as one.

## 8. Limits

- **Weights:** Consolidation into the model (fine-tuning) is not part of the
  system. The memory can, however, supply training data with provenance.
- **Direct latent access:** Access from within the model's layers
  requires a model trained for it. The schema allows it; for now tool access
  is implemented.
- **Empirical truth:** The system does not decide what is true. It records
  what was observed, what follows from it and where contradictions are.
