# ADR-0014: Stopping the wave when the value is unchanged ("early cutoff")

Status: accepted (2026-12-01)

## Context
`record_claim_version` writes a new version on every recomputation and then
invalidates all dependents of the old one, even if value and status stayed
the same (review 2026-12-01, finding A4). A change that alters nothing at
the top still sends a wave through the whole graph above it. This enlarges
cascade storms (weakness 8) and distorts the cascade ablation
(open-questions #13). Incremental build systems solve the same problem with
"early cutoff": if the result of a node stayed the same, dependents are not
recomputed.

## Decision
1. Marking stays as in ADR-0003: on a change below, all transitive
   dependents immediately become `stale`.
2. If a recomputation yields the same value and status as the previous
   version, a new version with the new inputs is still written (provenance
   stays correct). It is noted as "equivalent"
   (`claim_versions.equivalent_to` = previous version).
3. A dependent whose replaced inputs were all replaced equivalently and
   which has no other `stale` inputs is not recomputed. It gets a new
   version with the same value, the same status and edges re-pointed to the
   successors, without calling the deriver
   (`carry_forward_claim_version`). This version is itself equivalent;
   dependents above it are carried forward in the same way.
   Jobs are still created (a consequence of the immediate marking under
   ADR-0003); what is saved is the deriver call. Jobs and deriver calls are
   therefore measured separately (`derivation_runs.carried_forward`).
4. Only permitted for derivers that read nothing but the values of their
   inputs. Derivers that read provenance (lineages, number of evidence
   items, e.g. `current_value` with `contested`, `supported_finding`) set
   `derivers.reads_provenance = true` and are always recomputed.
5. "Same" initially means: `value` identical as `jsonb` and same status.
   Later the value contract per term (weakness 5) replaces the exact
   comparison.
6. Can be switched off per deriver (`derivers.early_cutoff`, default `true`)
   so the cascade ablation (M6) can measure with and without.

## Consequences
+ Recomputation ends where nothing changes any more. The number of deriver
  calls drops for diamonds and wide aggregates; the number of jobs does not.
  If that becomes the bottleneck, batching (weakness 8) is the next step,
  not delayed marking.
+ `provenance()` always points to the current roots, because edges are
  re-pointed instead of reused.
− One new row per dependent, even without computation. Storage grows with
  the number of waves, not only the number of changes.
− The "equivalent" decision lies with the worker; an error there hides real
  changes. Counter-check: losslessness test against full recomputation
  (testbed phase 5).

## Rejected alternatives
- Reuse the old version of the dependent: its provenance pointed to
  superseded or retracted roots; the provenance check would become wrong.
- Do not mark dependents at all and only invalidate on a value change:
  readers would see outdated claims as current during the wave (rejected in
  ADR-0003).
- Equality via the input fingerprint: it changes with every new input, even
  if the value stays the same; it does not detect the case.
