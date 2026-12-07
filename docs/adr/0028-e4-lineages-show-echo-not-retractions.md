# ADR-0028: Decision point E4 – lineages show self-confirmation, not retractions

Status: accepted (2026-12-07, roadmap M8, decision point E4). Positioning
change decided with the user on 2026-12-07.

## Context
The positioning names counting independent lineages as the second own
contribution: protection against echo chambers and coordinated
manipulation. Decision point E4 (testbed plan, measurement 3) asks
whether findings that rest on retracted papers are detected earlier when
lineages instead of papers ("citations") are counted. No effect means:
shorten the positioning by this point.

Domain 3 (ADR-0026): findings = role of a molecular target in myocardial
ischemia/reperfusion injury, from a model extraction per paper; lineage =
lab (last author pseudonym); author groups = papers linked by a shared
author pseudonym. Analysis: `testbed/science/analysis.py e4`, results
`testbed/results/science-e4-{random,all}.json`.

## Measurement
| | random sample (1,002 works) | with lab-dense supplement (1,902) |
|---|---|---|
| findings with ≥ 2 papers | 153 | 251 |
| downgraded by lineages (≥ 2 papers, 1 lab) | 3 | 27 (11 %) |
| downgraded by author groups | 4 | 35 |
| findings that later lose a paper to a retraction, flagged before by lineages | 0 of 206 | 1 of 214 |
| echo findings containing a paper retracted at some point | 0 of 3 | 1 of 28 |
| independent findings containing one | 99 of 176 | 104 of 247 |

Stratified by number of papers (lab-dense data), echo findings are not
more often hit: with 2 papers 1 of 17 echo vs. 22 of 70 independent;
with 3 papers 0 of 7 vs. 12 of 46.

The random sample is too thin for the question (911 labs on 1,002 works);
the supplement adds all works of the topic by the 121 labs with a
retraction and by as many control labs (decided 2026-12-07). With it,
lineage counting does find self-confirmation, but retractions in this
topic come from many labs at once: 50 of 132 are paper-mill cases, whose
papers carry different author names by design.

## Decision
Reformulate the positioning (README, `docs/prior-art.md`, CLAUDE.md):
- drop "detects retracted findings earlier" and "protection against
  coordinated manipulation";
- keep "makes self-confirmation visible": several papers of one lab, or
  several labs on one recorded dataset (schema/026), count once;
- state the limit already in the testbed plan: coordinated fabrication
  across seemingly independent sources is not detected.

## Consequences
- The lineage gate (schema/023/024) and independent evidence groups
  (schema/026) stay: they make the basis of a finding honest, which is
  useful without predicting retractions.
- Detecting fabrication would need other signals (identical wording,
  image duplication, journal or reviewer clusters) – out of scope, noted
  as a limit, not planned.
- One topic, one extractor (Haiku 5.5), lab = last author: a different
  field with lab-concentrated misconduct could show an effect. Not
  pursued unless a domain needs it.

## Rejected alternatives
- Shorten completely (lineages only a technical detail): the echo
  measurement is a real, if smaller, effect.
- Leave the positioning unchanged until M9: would keep a claim the
  measurement does not support.
