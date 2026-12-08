# Existing approaches and positioning

Status: research of 2026-11-30, four search passes, not a complete market
survey. Almost all of the agent memory work listed here consists of 2026
preprints that have not been peer reviewed.

Read and checked on 2026-12-01: PACMI, MemTX, StateFuse, MemDerive
(details in `docs/research/`); marked with ✓ in the tables). The remaining
entries are based on abstracts or search results and have not been checked
against the full text.

## Result in one sentence

The memory mechanism (immutable history, provenance, cascading invalidation,
checking before adoption, scopes) is a dense research field in 2026, with
first production systems. We did not find a traceable knowledge pool that is
built on raw observations and checks the independence of evidence. That is
where this project positions itself.

## Agent memory: adopt, do not reinvent

| Work | Core | Relation to us | What we adopt |
|---|---|---|---|
| PACMI (arXiv 2610.05732) ✓ | Provenance graph with graded validity states, breadth-first propagation, nothing is deleted; annotated edges | ADR-0001, ADR-0003, open-questions #13 | Graded states, separate state and answer metrics. Finding: cascade 3 vs. 11 errors, p = 0.057, with 6 entries per case; new evidence was in 98.7 % of the contexts. No code published. → `research/pacmi.md` |
| MemTX (arXiv 2607.23929) ✓ | Snapshot-isolated transactions, check pipeline over thresholds and authority, typed repair, gating of irreversible tools | ADR-0006, weaknesses 6 and 8 | Repair by type of dependent, gating in the MCP server, "late write" as a check rule. **No read sets**, no relevance check of the evidence. Code public, no licence. → `research/memtx.md` |
| MemoRepair (arXiv 2605.07242) | Retract affected entries first, then publish only validated successors | Cascade storms, read consistency | Barrier-first strategy for the wave |
| Dependency-Guided Rollback Repair (arXiv 2608.10502) | Not everything reachable is contaminated if an independent support remains | Invalidation too coarse | Check "still supported elsewhere?" before `stale` |
| StateFuse (arXiv 2607.05844) ✓ | Immutable operation log, conflict sets at projection, resolvers may abstain and never write, value contract per predicate | ADR-0002, weaknesses 5 and 7 | Value contract per term (`normalize`/`equal`), semantic retraction, false certainty as a metric. Own finding: no accuracy gain over a multi-value register. Code public, no licence. → `research/statefuse.md` |
| MAP-Graph (arXiv 2608.10509) | A derived entry inherits the intersection of the scopes of its sources | ADR-0008 | Check as an alternative to the rigid "upwards only" rule |
| MemClaw (Caura.ai, Margalit et al. 2026) | Production memory service with scopes, supersession, provenance, propagation rules | ADR-0008 | Reference for production; bug found there: scope bypass via direct access by ID |
| Governed Memory (Personize.ai, arXiv 2603.17787) | Governance layer over any memory, in production | Cross-cutting | Reference |
| MemStrata (arXiv 2606.26511), SuperLocalMemory 4.0 | Bitemporal supersession of facts | Time model | Confirms approach |
| MemShift (arXiv 2611.02338) | Read sets, detection separate from repair | Weakness 6 | Read |
| Keep Your Receipts (arXiv 2610.17719) | Deleting only directly extracted facts fixes about one eighth of the contamination | ADR-0003 | Rationale for transitive invalidation |
| MemDerive (arXiv 2610.25373) ✓ | Synthetic benchmark, Datalog reference per measurement point, input as natural-language events, fixed answer model | Testbed, losslessness, open-questions #13 | **Adopt as benchmark**, refresh on implicit changes (41.1 % for existing systems) as the target for the cascade. Requires extraction from text. Data only on an anonymous host. → `research/memderive.md` |

## Knowledge and science

| Approach | Core | Relation |
|---|---|---|
| Nanopublications | A single statement with provenance as a citable unit | Export format |
| AskChem (arXiv 2607.28618) | Statements from papers with evidence, MCP access | Access model; but statements from papers, not from raw data |
| Retraction without Traction (SciK 2026) | Make retractions explicit in scientific knowledge graphs, weaken citing works via PageTrust | Test domain 2; concept, not a running system |
| Truth Maintenance (Doyle 1979, de Kleer 1986), incremental Datalog materialisation (RDFox) | Classical foundation | Core mechanism, exit point |
| Lean / mathlib, AlphaFold / PDB | Checked knowledge without a human validator; derivation from raw observations | Role models |

## What the papers we read mean for positioning

- None of the four papers consistently separates raw observations from
  extracted claims, counts independent sources or routes new data through
  an ontology. The positioning below holds.
- None checks evidence for relevance (our weakness 1). That is a shared
  gap, not a lead.
- The benefit of the cascade for answers is open: PACMI no significant
  effect, MemTX about 11 points in the ablation (only summary read).
  Explanation in `research/pacmi.md`: the cascade helps where the changed
  basis is not in the answer context.
- According to StateFuse, `contested` brings not accuracy but less false
  certainty. Justify it that way, not otherwise.

## What was not found (positioning)

1. **Raw observations as the foundation** of a general knowledge pool. The
   systems found build on conversations, tool outputs and documents.
2. **Independence of evidence** via lineages as protection against echo
   chambers (self-confirmation). Not against coordinated manipulation:
   in domain 3 lineage counting did not detect retracted findings earlier
   (E4, ADR-0028).
3. **Ontology subscriptions** that bring new data without an existing edge
   to the responsible derivers, plus gardener and sample re-derivation.
4. **Agent memory and world knowledge in one model**, with scopes from
   public to private. On MemDerive the maintained state helps only next
   to raw retrieval (fewer stale answers at equal accuracy), not instead
   of it (E5, ADR-0029).

Consequence: agent memory is an application on top, not the core. The core
is the traceable knowledge pool.
