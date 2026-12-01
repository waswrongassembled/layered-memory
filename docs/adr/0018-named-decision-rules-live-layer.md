# ADR-0018: Named, versioned decision rules in the live layer

Status: accepted (2026-12-01, weakness 7, roadmap M5)

## Context
`contested` only shifts the decision (weakness 7): an agent gets a contested
claim and decides by itself, invisibly and not repeatably. At the same time
the deriver already decides when writing (main value: referenced lineage
before unreferenced, then most recent observation,
`docs/open-questions.md` #18). This rule is one of several defensible ones
and so far exists only in code.

## Decision
1. At query time the live layer forms alternatives from a claim version:
   the main value (derived_from + supports) and one alternative per
   deviating value (contradicts, grouped with the deriver's tolerance). Each
   alternative names observations, lineages and the most recent point in
   time.
2. A rule picks one alternative or none. Rules have a name and a version
   (`most_lineages@2`); a changed rule is a new version, never a silent
   change. First rules: `deriver_primary@1` (default, = stored main value),
   `latest_recorded@1`, `most_lineages@1`, `most_lineages@2` (unreferenced
   values do not count). Tie → no decision.
3. Every answer contains the rule with its version, all alternatives and
   `read_from` (live or release, ADR-0019). `strict=True` returns no
   decision when there is more than one alternative.
4. Answers are not stored. Same version + same rule → same answer.
5. Implementation in the testbed: `testbed/live.py` (pure functions), MCP
   tools `answer` and `list_rules`.

## Consequences
+ Test case for weakness 7 satisfied: same question, two rules,
  traceably different answers (`test_live.py`, M4/M5 acceptance).
+ The deriver's rule becomes visible and replaceable, without recomputing L1.
− The live layer sees alternatives only as far as the deriver wrote edges:
  values of the same lineage get no edge (#18) and are therefore missing.
− Rules live in code, not in the database. For traceability name@version is
  enough as long as old versions stay in the code. **Assumption:** for model
  derivers (domain 2) this is not enough; then rules as data with a hash.
− Rules over claims of higher levels (density from a contested population
  figure) do not decide all the way through: the density uses the stored main
  value. Live recomputation of dependent values per rule is open
  (open-questions #24).

## Rejected alternatives
- Hard-wire the rule in the deriver and only mark `contested`: exactly
  weakness 7.
- Store the decision (own layer per rule): multiplies L1 per rule without
  new information.
- Majority over observations instead of lineages: counts copies twice
  (weakness 3).
