# ADR-0021: Experiment design for the cascade ablation (M6)

Status: accepted (2026-12-01, open-questions #13, roadmap M6). Fixed
before the first measurement.

## Context
PACMI found no significant effect of its cascade on final answers (3 vs. 11
errors on 300 questions, exact McNemar p = 0.057) and explains it by the new
evidence being in the answer context almost always
(`docs/research/pacmi.md`). MemDerive reports only 41.1 % refresh on
implicit changes (`docs/research/memderive.md`). Our core argument is that
the cascade matters where the changed basis is *not* in the context or too
deep to recompute. Decided in #13: three variants (cascade on; L0 only +
live computation by the model; stale state), split by whether the changed
basis is in the context. Roadmap M6 adds "direct dependents only". Model
calls go through the user's subscription (`claude -p`).

## Decision
**Items.** 100 real changes from the Wikidata replay where a derived claim
changed value because something below it changed: 40 population densities
(change > 2 %), 30 growth rates (change > 0.2 percentage points, depth 2),
30 rankings per year (a position 1–10 that differs). One pair (old, new
version) per item, sampled with seed 13, spread over cities first.
`testbed/ablation.py items`.

**Arms × conditions (7 prompts per item).**
- `full` (cascade on), `direct` (only direct dependents recomputed: equal to
  `full` at depth 1, stale at depth 2), `off` (stale derived claim) – each
  with `basis` (the derived claim's direct inputs at their new values are in
  the excerpt) and `nobasis` (only the derived claim).
- `raw`: no derived claims, only the L0 observations under the new version
  with revision and lineage; the model computes.

**Answer model.** Haiku 5.5 (`--model haiku`) for all items; Sonnet 5.5 on
the first 20 items as a cross-check. `claude -p` with `--tools ""`,
`--strict-mcp-config`, `--setting-sources ""`, fixed system prompt, empty
working directory, default sampling (temperature not settable via the CLI).
**Assumption:** context that Claude Code or the account adds despite these
flags (seen in a probe: hints on handling the user's e-mail and downloaded
files; reply in German to an English prompt) is the same in every arm and
does not interact with the arms.

**Outcome per answer.** `fresh` (within 0.5 % of the new density / within
0.05 percentage points of the new growth rate / names the new city at that
rank and not the old one), `stale` (same for the old value), `other`,
`none` (no parsable `ANSWER:` line).

**Hypotheses.**
- H1 (expected, sanity): without basis, `off` gives stale answers far more
  often than `full`.
- H2 (the open question): *with* basis in the context, `off` still gives
  more stale answers than `full`. PACMI's explanation predicts no
  difference.
- H3: at depth 2 (growth), `direct` behaves like `off`.
- H4: `raw` reaches a fresh rate comparable to `full` with basis for
  density (one division), clearly lower for growth and ranking.

**Tests.** Paired per item: stale yes/no, `full` vs. `off` and `full` vs.
`direct`, per condition, exact two-sided McNemar, α = 0.05, no correction
across the four primary tests (H1, H2 per condition × comparison) –
reported as such. Rates with counts per term. **Assumption:** with 100
paired items, a difference of about 10–15 percentage points in stale rate
is detectable if discordant pairs go mostly one way; smaller effects are
reported as not shown, not as absent.

**Procedure and stop criteria.**
1. Pilot: first 30 items (210 calls). Stop and fix the harness, not the
   hypotheses, if > 10 % of answers are `none` or obviously misparsed, or
   if any call errors repeatedly. Pilot answers are discarded if the
   prompt changes; otherwise they count.
2. Main run: remaining 70 items. The run stops by itself after 5 failed
   calls (usage limit or CLI problem) and can resume.
3. Sonnet cross-check on items 1–20 (140 calls).
4. Results in `testbed/results/ablation-<model>.csv` and the journal; raw
   answers in `$LM_DATA_DIR/ablation/` (not in the repo).

## Pilot change (2026-12-01)
Pilot v1 (30 items) showed a measurement problem in the ranking items, not
in the arms: the model applied its own notion of "European capital"
(excluding Ankara, Astana, Tbilisi, which are in the testbed set) and added
outside knowledge where the excerpt was incomplete (e.g. Moscow 2016).
Changes, as allowed by the procedure: the system prompt says the excerpt is
the only source of facts; ranking questions define the set of capitals and
ask to rank by the figures in the excerpt. Pilot v1 answers are discarded
(kept outside the repo as `pilot-v1-*`); pilot v2 (same 30 items, 210
calls, no errors, no unparsable answers) counts towards the main run.

## Results (2026-12-01)
See `docs/journal.md` (M6) and `testbed/results/ablation-{haiku,sonnet}.csv`.
Stale-answer rate (Haiku, n = 100): with basis full 0 %, direct 4 %, off 7 %
(full vs. off p = 0.016); without basis full 0 %, direct 30 % (all depth-2
items), off 100 %; raw 98 % fresh. H1, H3 hold; H2 holds weakly; H4 does not
(raw is as good as full here, at 2–5× the context).

## Consequences
+ Directly tests the claim PACMI could not: effect of the cascade when the
  changed basis is absent from the context, and whether a model catches an
  inconsistency when it is present.
− Stale derived claims carry tell-tale metadata (e.g. density "computed
  from the population figure of 2015" next to a 2017 figure). That is how
  the system presents claims, so it stays; it favours detection in the
  `basis` condition.
− Small model only (plus a 20-item cross-check); temperature not
  controlled; one run. Results are indicative, not general.
− Depth is at most 2 in this domain; deeper chains come with domain 2/3.

## Rejected alternatives
- Agent with MCP tools instead of a fixed excerpt: tool use would add
  variance unrelated to the cascade (decided 2026-12-01).
- Synthetic changes: real replay changes keep the item distribution honest.
- An LLM judge for scoring: numeric and name matching is enough here and
  avoids judge bias.
