# ADR-0006: Write path – proposal, validation, acceptance

Status: accepted (2026-12-01)

## Decision
- Models never write claims directly, only `proposals` with cited evidence
  (IDs of observations or versions).
- Validation pipeline (`validation.md`): mandatory evidence, formal check
  against ontology and units, recomputation where possible, contradiction
  search, independence of the evidence, scope check.
- Outcome: accepted (as a claim with deriver `proposal:<model>`), rejected
  with a reason, or review queue.
- No human has to see every entry. Humans only see what the mechanical
  checks cannot decide.

## Consequences
+ The memory cannot be filled with freehand assertions.
− Knowledge that only lives "in the model" and has no source does not get in.
  This is intended.
