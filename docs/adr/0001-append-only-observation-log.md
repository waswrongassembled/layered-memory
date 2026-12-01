# ADR-0001: Immutable observation log as the source of truth

Status: accepted (2026-12-01)

## Decision
Anything the system cannot reproduce exactly by itself is an observation:
measurements, sources, experiments, episodes, human judgements.
`observations` allows INSERT only. Errors are superseded by a new observation
with `supersedes_observation_id`. Everything above it is derived and can be
recomputed at any time.

## Test question
"If I throw this away, can I restore it exactly?"
No → observation. Yes → claim.

## Consequences
+ Every earlier state of knowledge can be reconstructed (event sourcing).
+ Derivations can be discarded and rebuilt.
− Erasure obligations need their own mechanism (ADR-0009).
