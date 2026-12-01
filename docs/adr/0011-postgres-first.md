# ADR-0011: Postgres first

Status: accepted (2026-12-01)

## Decision
Log, graph, outbox, review queue, full text and vectors (pgvector) in
Postgres. No graph database, no RDF store, no message queue in the first
step.

## Rationale
Transactional consistency between observation and event without a
distributed system. Truth maintenance is expensive on large data volumes,
but uncritical for a pilot.

## Exit points
- Outbox → queue via logical replication.
- Large graph → Datalog engine with incremental materialisation.
- Exchange format to the outside → nanopublications (export, not storage).
