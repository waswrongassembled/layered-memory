# ADR-0007: Grounding in the outside world instead of internal coherence

Status: proposed

## Context
Even a closed, wrong world view is internally coherent. A system that checks
new claims only against its own claims can learn its way into an echo
chamber, like people in conspiracy theories.

## Decision
- A claim counts only as much as it can be traced back to observations (L0).
  Claims that rest only on other claims without an L0 root are marked
  `ungrounded` (gardener).
- Independence is counted: evidence with the same `lineage_key` counts as
  one. A claim built from ten quotes of the same study has one piece of
  evidence.
- Where evidence is thin or contradictory, the system proposes which new
  observation would settle the question (`evidence_needed`). With automated
  labs the loop closes here.

## Consequences
+ The system learns from reality, not from itself.
− Where there are no observations (law, ethics, history), the model serves
  only as a store of sources, not as a source of truth.
