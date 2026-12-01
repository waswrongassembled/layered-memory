# MemDerive

"MemDerive: A Diagnostic Benchmark for Agent Memory over Evolving Data",
arXiv 2610.25373, v1 of 2026-10-18, cs.DB (primary), cs.AI/cs.CL/cs.IR.
No peer review stated.

## Benchmark design

- **Synthetic.** Each scenario is specified symbolically (events, Datalog
  rules, questions with a cut-off date) and translated into natural language
  with invented entities and distractors (Section 3.1, 3.3).
- Three domains, 10 scenarios: TripOps (travel booking, refund), ShopOps
  (orders, returns), EduOps (degree audit over prerequisite chains).
- Size (Table 3): 4,692 events, 1,503 questions (1,176 answerable,
  137 "justified null", 190 "unknown"). Witness set median 3, maximum
  69 events.
- Question families (Table 2): temporal, semantic, closure, rules,
  sets/quantifiers. Mean height of the derivation graph 3.5, mean width
  13.1; 47 % of the questions have a reference derivation that excludes a
  stale version.
- Updates: corrections, cancellations, rule changes, chains of repeated
  revision; stale entries are deliberately placed late.
- **Reference:** a Datalog evaluator with stratified negation and
  aggregation delivers the answer, derivation graph and witnesses; it is
  recomputed at every measurement point (Section 4.3).

## Interface for the system under test

- Events are fed in order; before each measurement point the system must
  incorporate the new events into its existing memory, not rebuild it.
- For each question the system delivers **context** (k = 15 entries). A
  fixed answer model (GPT-5.6 Sol, no reasoning, temperature 0) turns it
  into an answer, answerability and cited event IDs.
- Non-LLM systems are allowed: BM25 and dense embeddings are comparison
  systems. Exact input/output format: not found in the text read.

## Metrics and results

- AnsAcc, citation precision/recall/F1 against witnesses, WitAcc (correct
  answer and citations ≥ 0.5).
- **Refresh** (a correct answer stays correct when the answer has to
  change) and **Preservation** (when it has to stay the same), Equation 3.
  Also stale-answer rate, recovery delay.
- **Explicit vs. implicit change:** explicit = a new event states the new
  value; implicit = the answer changes as a consequence (e.g. a hotel
  booking changes a travel figure).
- Memory systems 30.4–48.3 % AnsAcc, BM25 58.3 %, full-text context
  79.8 %, oracle 96.0 % (Section 5.2). Mem0, the best memory system, is
  below BM25.
- Maintenance (Section 5.4, 132 questions, 5 measurement points): refresh
  explicit 82.4 %, **implicit 41.1 %**; preservation 91–93 %.
- Cost (only summary read): answering per run about 9–74 US dollars per
  system, depending on context size.
- No ablation of cascade against supersession without propagation. No
  statement on memory size.

## What we adopt

- **As an external benchmark**, as decided, with the metrics refresh and
  preservation, split by explicit and implicit.
- **Implicit change as the target of the cascade ablation.** This is
  exactly the case PACMI did not measure: the change is not stated
  literally in the new event. 41.1 % refresh on implicit changes is the
  value a working cascade would have to beat.
- Recompute the reference derivation at every measurement point: matches
  our losslessness test; confirms the design of phase 5.
- Fixed answer-model setup: the memory delivers only context, a fixed
  model produces the answer. This measures the memory, not the answer
  model. Adopt the same principle for phase 7.

## What we do differently and why

- Our test domains have real data with real retractions; MemDerive is
  synthetic. The two complement each other, neither replaces the other.
- We deliver typed answers with provenance, not text context. For MemDerive
  we need an adapter that outputs our claims and derivation paths as
  k = 15 context entries with event IDs.

## What this means for our assumptions

- **MemDerive tests extraction from text, not just derivation.** The input
  is natural-language events; the Datalog rules are the reference, not part
  of the input. Our system would therefore need a model extractor (text →
  L1 claims) and derivers that infer the rules of the scenarios from text or
  are registered by hand per scenario. Hand-registered derivers would be
  unfair against the comparison systems and would have to be reported openly
  as such. **Assumption:** this is the largest effort in the integration and
  belongs in domain 2, where the first model deriver is built.
- BM25 beats all memory systems. The yardstick for us is BM25, not Mem0.
- Running costs arise at the answer model of an external provider; double-
  digit dollar amounts per run (only summary read). Budget and approval for
  external API use needed; data is synthetic, so unproblematic under data
  protection law.

## Code and data

According to the paper, dataset and evaluation are on anonymous hosts
(`anonymous.4open.science/r/DeriveMem-67C6`, `…/r/DerivEval-6799`). Both
returned only the start page; content, licence and run instructions could
not be read. Anonymous links are meant for review and may expire. Before
planning with it: download and check the licence, otherwise ask the authors
for a permanent repository.
