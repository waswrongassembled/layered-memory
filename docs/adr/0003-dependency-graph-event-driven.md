# ADR-0003: Dependency graph and event-driven recomputation

Status: accepted (2026-12-01)

## Context
Stored conclusions go stale unnoticed when their basis changes. Agent
knowledge graphs today mostly use provenance only to delete directly
extracted facts, not the facts derived from them.

## Decision
- Every version stores its inputs as edges (`claim_inputs`).
- New versions and retractions produce outbox events.
- `invalidate_dependents` transitively marks all dependent versions as
  `stale` and creates jobs with a depth. Workers process lower depth first;
  a job waits as long as one of its inputs is itself `stale`.
- This corresponds to the layer-by-layer listeners of a data platform and,
  conceptually, to truth maintenance or incremental view maintenance.

## Rejected alternatives
- Recompute everything periodically: too expensive, and in between claims
  are silently out of date.
- Mark only direct dependents: users would keep seeing outdated claims
  further up as current until the wave arrives.
