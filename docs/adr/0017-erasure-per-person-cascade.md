# ADR-0017: Erasure with a key per person and cascade

Status: accepted (2026-12-01, open-questions #10; point 3 confirmed
2026-12-01). Refines ADR-0009, closes review A3 only with point 3.

## Context
ADR-0009: erasing = destroy the key + set dependent versions to
`retracted`. Two gaps: (a) episodes with several people have one key, so the
erasure of one person hits all; (b) review A3: derived values sit in
plaintext in `claim_versions.value` and `derivation_runs.output`;
`retracted` hides, it does not delete.

## Decision
1. **Key per affected person** (not per episode). An episode with several
   people stores the personal content separately encrypted per person; the
   non-personal part stays readable.
2. **Cascade like any correction:** erasure writes a `retraction`
   observation that supersedes the affected observation. This triggers the
   normal invalidation; dependents are recomputed (without the erased input)
   or retracted.
3. **Physically remove derived content (confirmed 2026-12-01):** versions
   and derivation runs that depend transitively on the erased observation
   are physically deleted after the recomputation (`value`, `output`; rows
   stay as a shell with the request ID for traceability). Reason: L1…Ln can
   be recomputed from L0 (ADR-0001), append-only applies only to L0.

## Implementation (2026-12-01)
`schema/015_erasure.sql`, test `examples/09_erasure.sql`:
`request_erasure` (key destroyed, retraction observations with the same key,
so that retracted versions with a copied value are also covered) and
`purge_erasure` (after the recomputation; refuses as long as a current
version depends on it). Removed are value, derivation output,
subject/conditions of fully affected claims, review items (also
`shadow_diff` of shadow versions and their runs), cache vectors. What stays
traceable: that erasure happened, when, with which request
(`erasure_request_id`). No content hash: hashes of small values can be
reversed by brute force (security finding, schema/016). Runs are found via
their inputs (`derivation_run_inputs`, schema/017), including shadow runs
without deviation; emptied only if no unaffected version points to them.
After the removal `subject_ref` is cleared so that request and person are no
longer linked.
`data_keys.subject_ref` holds a pseudonymous person reference.

Known limit: shadow runs created before schema/017 have no recorded inputs
and are not found by `purge_erasure`. No database of this project contains
such runs with personal inputs (only public Wikidata testbeds; erasure was
introduced together with 015–017). A database that ran shadow derivers on
personal data before 017 would need a one-off cleanup of those runs.

## Consequences
+ Erasure of one person hits only that person; A3 closed.
+ No special path: erasure uses invalidation and checks.
− Exception to append-only for derived layers; the provenance of these
  versions is afterwards visible only as a shell.
− Releases (ADR-0012) that contain erased versions are afterwards no longer
  fully reproducible; they are marked as changed.

## Rejected alternatives
- Key per episode: erases third parties too.
- Encrypt derived values with the key of the input (alternative from A3):
  with inputs from several people a value needs several keys; computing on
  encrypted values is not planned. Remains an option if point 3 is not
  legally sufficient.
