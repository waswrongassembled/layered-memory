# ADR-0027: Relevance and independence of evidence (weaknesses 1 and 3)

Status: accepted (2026-12-07, roadmap M8). Supplements ADR-0006 (write
path via proposals) and ADR-0007 (external grounding).

## Context
The testbed plan lists two weaknesses of the evidence checks:

1. Cited evidence is checked only for existence, not for relevance.
   `evaluate_proposal` (schema/002) accepts a proposal whose evidence
   exists and comes from two lineages, even if the cited papers are about
   something else. Plan test case: a proposal with real but unsuitable
   evidence must be rejected.
3. Independence is counted as distinct `lineage_key` values. Ten labs
   that analyse the same dataset count as ten. Plan test case: they must
   count as one.

Domain 3 (ADR-0026) is the first domain with model output and with
evidence whose relevance is not obvious, so both are needed now.

## Decision
**Relevance (schema/025).** Opt-in per term through
`term_contracts.evidence_check`. For such terms `evaluate_proposal`
additionally requires:
- a locator per evidence entry, `{"path": [...], "quote": "..."}`, whose
  quote occurs in that field of the cited observation payload or claim
  version value (case and whitespace ignored) – otherwise rejected;
- a verdict per evidence entry from an independent checker (a deriver,
  table `evidence_verdicts`): one `not_supports` rejects, a missing
  verdict sends the proposal to review (`evidence_unchecked`);
- proposers with more than 30 % rejected of at least 5 decided proposals
  always go to review (`proposer_error_rate`, view over `proposals`).
The checker is domain code. In domain 3 it is a rule over the cited
work's `paper.claim`: supports if the work names the proposal's target
with the same role.

**Independence (schema/026).** `independent_evidence_groups(version)`:
the direct supporting inputs of a claim version, grouped into connected
components by shared current L0 ancestors. A shared dataset, method or
author group modelled as an observation makes the inputs one group. The
function stands next to `supporting_lineages` (schema/023/024); the
lineage gate keeps counting lineage keys. In domain 3, `finding.target`
also reports author groups (papers linked by a shared author pseudonym),
the same idea on payload data.

## Consequences
+ The plan's test cases for weaknesses 1 and 3 run as examples 12 and 13
  in `scripts/test.sh`.
+ Terms without the flag behave as before (example 2 unchanged).
− Relevance is only as good as the checker; a rule over another model's
  extraction is not independent of models in general, only of the
  proposer.
− `independent_evidence_groups` only sees shared ancestors that are
  modelled as observations; an unrecorded shared dataset stays invisible.
  The plan's "sudden accumulations of identically worded evidence" are
  not detected yet.
− The function walks the ancestors of every input (fine for findings with
  tens of inputs, not meant for the hot path).

## Rejected alternatives
- Relevance check for every term: breaks existing proposals without
  locators and gives no benefit where evidence is the computed input.
- Replacing the lineage count in the gate by independent groups: the
  gate's semantics (lineage keys) are measured in E4; groups are reported
  next to them first.
- A model as checker in the core: the core stays deterministic; models
  may act as checkers through `evidence_verdicts`.
