# StateFuse

"StateFuse: Deterministic Conflict-Preserving Memory for Multi-Agent
Systems", arXiv 2607.05844, v1 of 2026-07-07, cs.AI/cs.CL/cs.MA. No peer
review stated.

## Core mechanism

- Immutable log of operations with four object types (Section 3.2):
  Evidence, Claim (key namespace + subject + predicate; value, confidence,
  timestamp, evidence references, provenance), Retraction, Decision.
  Decisions never change the truth state.
- Merge is pure set union (Section 3.3), hence replica-independent.
- **Materialisation:** group active claims by key; for functional
  predicates with more than one value a `ConflictSet` arises. Retracted
  claims never enter a conflict.
- **Two kinds of retraction:** exact (one assertion via `claim_id`) or
  semantic (`claim_ref`, all equivalent assertions, including ones arriving
  later). "No-resurrection": a retraction that arrives before its target
  suppresses it anyway.
- **Identity:** `claim_ref` is a deterministic key made of the claim key and
  a value contract registered per predicate (`normalize`, `equal`,
  functional or multi-valued). A checking tool ensures that these functions
  are deterministic. Concrete normalisation rules: not found.
- **Projection** (Section 3.4): `build_view(state, constraints,
  resolver)` returns chosen claims, unresolved conflicts and rationales.
  Resolvers may choose, abstain or fail closed, but never change the base
  memory. An optional model resolver is restricted to structured JSON;
  invalid outputs remain unresolved.
- No bitemporal model (ordering via `op_id`). No counting of independent
  sources.

## Evaluation and results

- Conflict subset of MemoryAgentBench, 282 tasks (Table 3). Conservative
  StateFuse 64.9 % accuracy, same as a simple multi-value register and raw
  log; aggressive variant 97.5 % like "latest write". Conflict recall 100 %
  vs. 0 % for the raw log.
- Synthetic agent loop (50 tasks, Table 4): conservative variants after
  checking 100 % success, 0 % false certainty; "latest write" 60 % and
  40 % false certainty.
- Ablation of retraction handle (13 correction tasks, Table 5):
  `claim_id` 76.9 %, `claim_ref` 100 %.
- Stated explicitly by the authors: explicit conflict objects do not beat
  strong flat multi-value representations on answer accuracy; the benefit
  lies in false certainty and traceability.

## What we adopt

- **Value contract per term** for weakness 5: register `normalize`,
  `equal` (with tolerance class) and functional/multi-valued per ontology
  term; derive a canonical key from it. This replaces the exact JSON
  comparison in `claims (… conditions)` and the 1 % threshold in
  `current_value` (testbed phase 3) with a named rule per term. Check the
  determinism of the functions as StateFuse does.
- **Semantic retraction with no-resurrection:** a retraction on a canonical
  key instead of on an observation ID also suppresses equal values arriving
  later. Relevant for domain 1 (vandalism that recurs several times) and
  domain 3 (retracted vulnerability that comes back via another reporter).
  Must be decided deliberately because it suppresses future observations →
  ADR.
- **Resolvers may abstain and never write:** confirms weakness 7. The live
  layer gets the same signature: rule, result or abstention, rationale,
  alternatives.
- **False certainty as a metric** alongside accuracy, for phase 7 and the
  cascade ablation.

## What we do differently and why

- Conflicts with us do not arise only at projection but are stored as
  status `contested`, because dependents have to react to them
  (invalidation). StateFuse has no derived layers.
- Independence of sources counts into the conflict with us; at StateFuse
  all evidence is equal.
- No set union across replicas: we have one instance (ADR-0011).
  Replication is not a goal.

## What this means for our assumptions

- `contested` is not an accuracy gain. We should not claim that anywhere.
  The benefit is lower false certainty and auditability; this must be
  measured in phase 7, not assumed.
- A strong flat comparison (multi-value register) is mandatory in every
  evaluation of our own. For us: "return all values with source, model
  decides" as a comparison arm in phase 7.

## Code and data

`https://github.com/nZiben/statefuse`: public, Python ≥ 3.10, storage
InMemory, SQLite, JSONL, adapters for Mem0, LangGraph, Letta, Graphiti.
**No licence found.** Benchmark data not found in the repo (subfolders not
opened). No performance measurements.
