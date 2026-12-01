# ADR-0022: Two tolerances in the value contract

Status: accepted (2026-12-01, open-questions #23). Amends ADR-0015.

## Context
ADR-0015 gave each term one notion of "equal" for both early cutoff and the
classification of observed values as supporting or contradicting. In the
testbed these pull in different directions: values within 1 % should
support each other (two statistics offices rounding differently), but if a
1 % change counts as "equivalent" for early cutoff, density, growth rate and
ranking keep values computed from the old population figure, and the
loss-free check against a full recomputation fails, although nothing is
wrong by the term's own standard.

## Decision
1. The value contract has two tolerances (schema/018):
   - `agreement_tolerance`: two observed values agree (supports) if they
     are within it; `values_agree(term, a, b)`. Used by the derivers
     (`derivers.agreement_tolerance`) and the live layer when grouping
     alternatives.
   - `cutoff_tolerance` (formerly `tolerance`): a new value is equivalent
     for early cutoff (ADR-0014) if it is within it of the chain's anchor;
     `values_equivalent`.
2. Testbed: agreement 1 % for population, area and elevation (as before,
   now as data); cutoff exact.
3. A cutoff tolerance trades exactness of dependents for saved work. Its
   effect is measured, not assumed: replay with 1 % cutoff on population
   vs. exact (`testbed/results/run-2026-12-01-cutoff1pct.csv`, journal).
4. With a cutoff tolerance the loss-free check has to be read "per
   contract": deviations of dependents must stay within what the
   tolerance allows; the replay reports deviations instead of a plain
   yes/no.

## Measurement (2026-12-01)
Replay of all 120 steps with `cutoff_tolerance` 1 % on population vs. exact:
computations 14,736 → 14,468 (−1.8 %), carry-forwards 552 → 638, but only
18 of 120 steps identical to a full recomputation (exact: 120). 43 derived
claims deviate at some point: densities by up to 0.82 %, growth rates by up
to 0.11 percentage points; ranking order never changed. In this domain the
saving does not justify the deviation; the testbed keeps an exact cutoff.

## Consequences
+ The 1 % rule for contradictions is data in the ontology, not a constant
  in deriver code.
+ Cutoff tolerance can be switched on per term where saved work matters
  more than exact dependents.
− Two knobs per term; a contract with only one of them set behaves exactly
  for the other.
− For dependents of tolerant terms, "loss-free" is no longer a binary
  property.

## Rejected alternatives
- One tolerance for both (ADR-0015 as written): breaks the loss-free check
  or makes contradictions too strict.
- Tolerance only in deriver code: the SQL side (early cutoff) would not see
  it (same reason as in ADR-0015).
