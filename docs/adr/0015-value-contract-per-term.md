# ADR-0015: Value contract per term

Status: accepted (2026-12-01, open-questions #5, #14, #20); point 2 amended by
ADR-0022 (two tolerances)

## Context
Two places have so far compared exactly: the identity of a claim
(`claims` = term, subject, conditions as exact JSON) and the equivalence in
early cutoff (ADR-0014, `value` exactly equal). That is too strict: Wikidata
keeps "2016" and "2016-01-01" as two points in time (open-questions #20),
and 1,840,573 versus 1,840,574 inhabitants is, for practical purposes, the
same value. StateFuse proposes a contract per predicate for this
(`docs/research/statefuse.md`).

## Decision
Every term can have a value contract. It defines:
1. **Normalisation of conditions:** a function from observation conditions
   to claim conditions (e.g. point in time → year; coarser precision
   stays). Determines which observations concern the same claim.
2. **Equality of values:** `exact` (default), `relative` with a tolerance,
   or `set` (order irrelevant). Applies to early cutoff and to the
   classification as `supports`/`contradicts`.
3. **Semantic retraction:** when an observation retracts a claim, even
   without a statement being removed (e.g. an end time is set). To be worked
   out with domain 2.

The contract is data in the ontology (its own table, new schema file), not
code in the deriver, so that `record_claim_version` can apply it in SQL.
First case until then: `derivers.claim_conditions` (point in time → year)
in the testbed.

## Consequences
+ Fewer spurious changes, more carry-forwards (ADR-0014), fewer spurious
  contradictions.
+ One place for "same", instead of rules scattered per deriver.
− An overly generous contract swallows real changes. Counter-check:
  losslessness and spot checks compare with and without the contract.
− A contract change changes claim identities; it requires recomputing the
  term (like a deriver rollout in shadow mode).

## Rejected alternatives
- Global tolerance rules for all terms: does not fit versions (OSV) or
  identifiers.
- Contract in the deriver code: the SQL side (early cutoff) would not see it.
