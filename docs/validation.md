# Validation

Principle: humans only check what machines cannot decide.

## Mechanically checkable (pipeline in `evaluate_proposal`, extensible)

| Check | Result on failure | Status in schema |
|---|---|---|
| Evidence present | reject | implemented |
| Term in the ontology | reject | implemented |
| Evidence exists and is visible in the scope | reject | implemented |
| Independent lineages ≥ 2 | review queue | implemented |
| Unit fits the term | reject | open |
| Value lies in the physically/domain-wise possible range | reject | open |
| Recomputation: deriver produces the same value from the evidence | review queue | open |
| Contradiction to existing claims with the same conditions | `contested` | in the deriver |
| Evidence not retracted | reject | open |
| No personal content in the `public` scope | reject | open |

In formal domains (mathematics, code) the strongest check is added:
proof or tests. No human is needed there.

## Not mechanically checkable

- Whether an empirical claim is true. A new observation decides that.
  The system proposes one (`evidence_needed`) but does not decide.
- Whether a claim is "neutral". Neutrality is a value judgement. Instead,
  the system makes visible what a claim rests on and who contradicts it.
- Whether the ontology carves up the world sensibly.

## Against poisoning

- No claim without evidence.
- Independence is counted, not the number of citations.
- Proposals from a model carry the deriver `proposal:<model>` and
  `confidence_kind = raw` until they are supported by independent
  observations.
- A model can only write into the scope of its own session.
