# ADR-0016: Own ontology with mapping to external identifiers

Status: accepted (2026-12-01, open-questions #2). Supplements ADR-0004.

## Context
Three test domains (Wikidata, OSV, OpenAlex) each have their own
identifiers. Using Wikidata properties directly does not fit OSV and
OpenAlex; a domain ontology per domain prevents cross-domain queries.
Subscriptions attach to terms (ADR-0004); a rename must not tear the graph
apart.

## Decision
- Own, lean terms (`place.population`), hierarchy via `terms.parent_id` as
  before.
- Mapping to external identifiers in its own table (term, system, external
  ID), e.g. `place.population` ↔ `wikidata:P1082`. Several mappings per
  term allowed.
- Terms are never renamed or deleted. A change = a new term + alias from the
  old one (`replaced_by`). Router and subscriptions resolve aliases;
  existing claims stay on the old term until they are recomputed.
- Value contract per term: ADR-0015.

## Consequences
+ Cross-domain queries, stable subscriptions.
+ External IDs make the mapping verifiable (counter-check against the
  source).
− Maintenance effort for terms and mappings; the ontology remains the most
  critical part (ADR-0004).

## Rejected alternatives
- External identifiers as terms: tied to the domain.
- Renaming in place: breaks subscriptions and provenance.
