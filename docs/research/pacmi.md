# PACMI

"PACMI: Provenance-Aware Cascading Memory Invalidation for Long-Term LLM
Agents", arXiv 2610.05732, v1 of 2026-10-05, cs.LG/cs.IR, CC BY 4.0. No
peer review stated.

## Core mechanism

- Memory entries are text records (content, timestamp, source, metadata).
  Raw observation and extracted claim are not separated.
- Provenance graph with typed edges `supports` and `used-by`; new evidence,
  after classification (duplicate, refine, update, contradict,
  temporally-compatible, unrelated), creates an edge `updates` or
  `contradicts` to a direct target (Section 3–4).
- Validity lattice: active < needs-verification < historical-only <
  superseded. Nothing is deleted.
- Propagation: breadth-first search over outgoing edges (Algorithm 1);
  `supports` → needs-verification, `used-by` → historical-only; with
  multiple paths the stronger state wins. No ordering by depth, no explicit
  stop when the value is unchanged, cycles not handled.
- At query time a bonus/penalty per state in retrieval (Appendix A) plus a
  premise check by a model.
- Edges are annotated, not induced. The authors call inducing them from raw
  text "an unsolved problem in itself" (Section 6).

## Evaluation and results

- Own synthetic benchmark: 100 cases, 300 questions, five domains, six
  entries per case, fixed chain M1 →supports M2 →used-by M3
  (Section 5.1, Table 4). One run, temperature 0, answer and judge model
  from the same model family.
- PACMI 0.99 overall accuracy; best comparison (A-MEM-like) 0.90; the
  difference lies entirely in questions with a stale premise (Table 1).
- **Cascade ablation:** 3 vs. 11 errors on 300 questions, exact McNemar
  p = 0.057, not significant (Section 5.5, Table 10). Without the cascade,
  however, the state-related metric AR falls to 0.00 and UI to 1.00: the
  states are wrong, the answers are still mostly right.
- Explanation by the authors: the new piece of evidence is in 98.7 % of the
  contexts, the answer model sees old and new information and decides for
  itself. Whether an effect arises with larger memory or deeper chains is
  "an open empirical question".
- The premise check carries most of the effect: without it, questions with
  a stale premise 3 vs. 50 errors, p ≈ 1.8·10⁻¹³.
- Own remarks (not from the authors): McNemar treats 300 questions as
  independent, although three each belong to one case; the bootstrap is
  case-based, the two tests do not fit together. One run, one judge.

## What we adopt

- Graded states instead of binary `stale`: "must be checked" is something
  different from "the basis is gone". With us, role `supports` vs.
  `derived_from` as a candidate for different follow-up states.
- Separate the measures: report state correctness (AR/UI at PACMI) and
  answer correctness separately. This fits our losslessness test (state)
  and phase 7 (answer).
- The follow-up experiments the authors themselves call decisive (larger
  memories, deeper and branching chains, edge quality) are exactly our
  testbed.

## What we do differently and why

- With us edges do not arise from annotation or classification but because
  a deriver declares its inputs. This removes the problem "inducing edges"
  for deterministic derivers; it remains for agents (weakness 6, read sets)
  and for the model deriver in domain 2.
- Propagation by depth with recomputation instead of mere state marking.
  PACMI recomputes nothing; with us a new value is created.
- The basis is observations, not text records.

## What this means for our assumptions

The null finding is **not** a counter-argument against the cascade for us,
but a serious one against a particular justification. PACMI's explanation
shows the mechanism: the cascade brings nothing for answers as long as the
changed basis is itself in the context and the model sees it. With six
entries per case that is always so.

Our argument must therefore target cases in which the basis is **not** in
the context: derived aggregates (density, ranking, `transitively_affected`)
whose inputs are too many or too deep down to be delivered along. There the
cascade replaces what the answer model cannot recompute itself. The cascade
ablation (open-questions #13) must measure this specifically:

- Arms: off, direct dependents only, complete (as in the testbed plan).
- Additional axis: is the changed observation contained in the answer
  context or not? PACMI only measured the case "contained".
- Target metric: rate of stale answers to questions about derived values,
  split by depth of the change below the claim asked about.

If the cascade brings nothing even when the basis is not in the context, the
core argument really wobbles. Then "traceability and correct state" would
remain as the benefit, as with PACMI.

## Code and data

Abstract: "Code and data will be made publicly available." No URL in the
text read. Models run via hosted aliases; reproduction is endangered by
server-side model changes according to the authors. Not usable for us at
the moment.
