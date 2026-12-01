# ADR-0004: Subscriptions over an ontology, gardener and spot checks

Status: proposed

## Context
Corrections to existing data travel along existing edges. New data has no
edge yet. For weather this is trivial (grid cell), for knowledge it is not:
one observation can touch several fields.

## Decision
Three mechanisms with decreasing precision:
1. **Subscriptions:** derivers subscribe to terms of the ontology
   (including sub-terms). Observations and claims are tagged when written.
   The router delivers like PubSub topics.
2. **Gardener:** searches by similarity for claims that might be affected
   but have no matching subscription. Hit → review item, confirmed hits →
   new edge or new subscription. The graph becomes denser over time.
3. **Spot checks:** fully re-derive random claims. Deviation = alarm that an
   edge is missing.

## Consequences
− The ontology is a commitment about content and must be maintained.
  It is the most critical part of the system (see open-questions.md).
