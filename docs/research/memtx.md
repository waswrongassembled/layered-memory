# MemTX

"MemTX: Transactional Belief Commit for Stateful Agent Memory", arXiv
2607.23929, v1 2026-07-27, v2 2026-07-28, cs.AI, CC BY 4.0. According to
the footnote "Preprint. Under review."

## Core mechanism

- **Transactions** with snapshot isolation (Section 3.1–3.2). Named levels
  include raw-read, committed-read, causally-stable-read, action-safe-read.
  Staged entries are invisible to other agents until committed-read. Risk
  levels low, medium, high, external-action. Commit, partial commit or
  abort. Conflicts on the slot entity + attribute.
- **Check pipeline** (Section 3.2), in this order:
  1. Evidence: confidence ≥ 0.6, unless source authority ≥ 0.9.
  2. Validity interval contains the current logical time.
  3. Semantic conflict: a rival adopted after the snapshot makes the
     candidate a late write (abort); otherwise higher authority replaces,
     lower aborts, equal authority from different sources goes into
     quarantine. Also blocks candidates with revoked parents and
     propagation from private into a wider scope.
  4. Dependency stability: abort if a transitive ancestor has a pending
     revocation.
  Evidence is checked only via thresholds and metadata, **not for
  relevance** to the claim.
- **Typed repair** (Section 3.4) along the derivation graph: beliefs are
  revoked; summaries, profiles, index entries and shared copies go into
  quarantine for rebuild; tool actions are compensated if reversible,
  otherwise logged as "leaked irreversible effect". Every repair writes a
  rollback entry. Undeclared derivations are never repaired.
- **Gating** (Section 3.3) only for irreversible tools: blocked while
  provisional entries outside the snapshot are in flight (including one's
  own), or if for external-action there is no action-safe entry in the
  snapshot. The response is a structured refusal.
- **Read sets:** not found. Dependencies arise only from declared
  `derived-from` edges at write time.

## Evaluation and results

- Cases created by the authors: 90 (60 traps, 30 controls), six failure
  families, ten domains; plus 56 hardened cases and 24 refund episodes.
- Five models, eight comparison systems. Task success MemTX 0.756–0.956,
  best comparison system 0.678–0.833; on one model on par (Table 2).
- Ablation (only summary read): removing semantic conflict check, rights
  inheritance or cascading rollback costs about 11 points of task success
  each. That would be a **positive** finding for the cascade, but in a
  setup where traps deliberately target stale derivations. Check against
  the original before citing.
- Blind spots according to the authors (only summary read): the scope of
  the source is missed by all systems in all cases; temporal scope is never
  detected on three of five models.

## What we adopt

- **Repair by type of dependent.** So far we only have `stale` +
  recomputation. MemTX distinguishes claim (revoked), cache/index
  (rebuild), propagation (quarantine), action (compensate or log). For us:
  episodes and agent actions that rested on invalid knowledge get, under
  weakness 6, not recomputation but a notification or a log entry.
- **Gating of irreversible tools** in the MCP server: if an agent reads a
  claim that is currently `stale` or lies in a running wave, it gets a
  structured warning instead of a value. Fits "reading from a release
  during a wave" (weakness 8).
- **Late write as a check rule** for proposals: a proposal whose cited
  evidence has received a new version since it was read is not adopted but
  re-evaluated. Requires the MCP server to log read sets (weakness 6).
- Check stage 4 "ancestor with pending revocation" as an additional check in
  `evaluate_proposal`.

## What we do differently and why

- No authority values as conflict decider. MemTX decides conflicts by
  source authority; that is exactly the smoothing that ADR-0002 rules out.
  With us the conflict stays visible and is decided only in the live layer
  by a named rule (weakness 7).
- Evidence checking via thresholds is not enough. MemTX does not solve our
  critical weakness 1 (relevance); none of the four papers read does.
- Read sets: MemTX has none. Our weakness 6 remains our own contribution
  (MemShift, arXiv 2611.02338, which according to `prior-art.md` has read
  sets, has not been read yet).
- Transactions via the database instead of our own isolation levels:
  Postgres already provides snapshot isolation; we need no implementation
  of our own, only the rule for when an agent reads from which state.

## What this means for our assumptions

- "Checking before adoption" is not a unique selling point; the relevance
  check of evidence would be one, but is not solved on our side either.
- "Undeclared derivations are never repaired" is an explicitly stated limit
  in MemTX and weakness 6 for us. This confirms that read sets are the
  right lever.
- The roughly 11 points from cascading rollback contrast with PACMI's null
  finding. Difference according to the text read: MemTX builds traps in
  which stale derivations lead to wrong actions; PACMI measures answers to
  questions where the new evidence is mostly in the context. This supports
  the thesis in `pacmi.md`.

## Code and data

`https://github.com/lxy1134/MEMTX_`: public, one commit, directories
`data/`, `results/`, `scripts/`, `src/`, `tests/`, vendored MemState. Data
according to the README: 90 + 56 + 172 + 24 cases. **No licence found**:
read yes, adopt no. The cases could serve as additional test cases for the
write path if the authors add a licence.
