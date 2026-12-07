# ADR-0026: Science domain (M8): data, L0 mapping, model deriver, lineages

Status: accepted (2026-12-07, roadmap M8). Access, size, topic and author
privacy decided with the user on 2026-12-07 (open question #27). Amended
2026-12-07: lab-dense supplement, lineage gate on a drop (see
"Amendment 2026-12-07").

## Context
The testbed plan (domain "science with retractions") names OpenAlex
"without a key" and Retraction Watch "via Crossref (open CSV)"; review C13
asked to check both. Findings (2026-12-07):

- OpenAlex requires an API key since 2026-02-13 for cursor paging; usage
  is billed per call with a free budget of $1 per day per key
  (help.openalex.org, pricing and authentication pages). Data is CC0.
- The Retraction Watch database is published by Crossref as a CSV in
  `gitlab.com/crossref/retraction-watch-data`, updated every working day.
  The repository states no licence; Crossref's documentation says its
  metadata is reusable without a licence and asks for a citation of the
  source. **Assumption:** using it locally for a research testbed, without
  redistributing the CSV, is covered. The CSV is not committed.
- Retraction Watch rows and OpenAlex authorships contain author names,
  personal data (review A2, ADR-0013).

## Decision
**Sources and selection** (`testbed/science/openalex.py`, frozen in
`testbed/science/selection.json`).
- OpenAlex topic T11057 "Cardiac Ischemia and Reperfusion" (28,319 works
  2010–2025, 195 retracted, count of 2026-12-07); types article, review,
  preprint, letter, conference paper/abstract, book chapter, dissertation
  (no retraction notices, errata, editorials).
- Seeds: retracted works of the topic published 2010–2023 that have a
  Retraction Watch record of nature "Retraction" (DOI match): 132.
- Citers: works of the topic 2010–2025 with an abstract that cite a seed:
  390.
- Controls: OpenAlex seeded random sample (seed 42) of non-retracted works
  of the topic with an abstract: 480. Total 1,002 works.
- Free API key, read at run time from `LM_OPENALEX_KEY`, never in the
  repository, cache key or logs. Whole fetch: 19 requests, $0.002.

**Privacy.** No author names are stored anywhere. OpenAlex author ids
are replaced by an HMAC-SHA256 pseudonym (key `LM_LINEAGE_SALT`, outside
the repository) before the response is cached. From Retraction Watch only
record id, DOIs, dates, nature and reasons are kept. Pseudonyms are still
personal data under the GDPR; they stay in `$LM_DATA_DIR` and in the local
database, never in the repository.

**L0.**
- `paper.work` (source), entity = OpenAlex work id, observed at the
  publication date; payload: DOI, title, type, abstract, references,
  author pseudonyms (first, last, all). `lineage_key` = `lab:<pseudonym of
  the last author>` (first author if there is no last). The plan's "author
  group or lab" is read as the lab head; papers of one lab count as one
  lineage.
- `paper.retraction` (retraction), supersedes the work's observation at
  the Retraction Watch retraction date; payload: reasons and notice DOI.
  Expressions of concern and corrections are not mapped (counted only).

**Derivers** (`testbed/science/derive.py`).
- L1 `paper.claim` (`paper_claim`, kind `model`, `confidence_kind` raw,
  prompt hash on the deriver): core finding plus up to three molecular
  targets with role protective / harmful / unclear for I/R injury,
  extracted from title and abstract by Haiku 5.5 via `claude -p`
  (`testbed/science/extract.py`). Results are cached per extractor,
  prompt hash, work id and abstract hash; the deriver reads the cache and
  calls the model only on a miss, so a second run makes no call.
- L1 `paper.cites` (deterministic): the current works of the set a work
  cites.
- L2 `finding.target` (deterministic), subject = target symbol (a pathway
  "A/B" counts for A and B): role taken by most supporting lineages; the
  papers of the majority role `support`, papers of the other role from a
  lineage without a supporting paper `contradict` (→ `contested`). Value
  includes papers, lineages and independent author groups (papers
  linked by a shared author pseudonym form one group, weakness 3).
- L3 `paper.basis` (deterministic): per work, its cited works and how many
  of the findings their claims feed are supported by at least two
  lineages.

**Lineage gate (core, schema/023).** `term_contracts.min_lineages`: a new
current version of a term with a minimum whose supporting lineages (L0
ancestors over non-contradicting edges, current observations only) are
below the minimum opens a review item `evidence_needed`.
`finding.target` gets minimum 2.

**Checks per step** as in domains 1 and 2 (loss-free against a full
recomputation, provenance), plus: claims affected per depth after each
retraction; findings that drop below two lineages land in the review
queue; model calls counted, a rerun with unchanged data makes none.

## Consequences
+ Real retractions with dates, a deep enough graph (L0 → claim → finding
  → basis) and a model deriver whose output is versioned and invalidated
  like any other claim (weakness 2).
+ Lineage counting can be compared with paper counting on the same
  findings (E4).
− Targets are model output: wrong or inconsistent symbols split or merge
  findings. The testbed tests the mechanics of the retraction wave, not
  the biology (plan, "Limit").
− The selection uses today's OpenAlex `is_retracted` flag and today's
  citation graph; works published later in the window are known at the
  start only as ids in the selection, not as observations.
− Lab = last author misses collaborations and counts a lab head's move as
  the same lineage; the author-group count in `finding.target` shows the
  difference.

## Rejected alternatives
- OpenAlex without a key: no paging past the first page, $0.10 per day.
- OpenAlex snapshot: several hundred GB to filter one topic.
- Whole topic (28,319 works): about 28,000 model calls.
- Embedding similarity for grouping findings (plan): needs an embedding
  model and makes grouping non-deterministic for the loss-free check;
  target symbols give a deterministic key.
- Institution as lineage: no personal data, but large institutes merge
  unrelated labs.

## Amendment 2026-12-07
1. **Lab-dense supplement** (decided with the user after the first E4
   result, ADR-0028): all works of the topic (same filters) with any
   authorship by the last author of a seed (121 labs, 218 new works) or of
   as many control labs (seeded sample of the controls' last authors, 682
   new works). Raw author ids are used in memory only, never cached or
   stored. Total 1,902 works, 1,880 with abstract, all extracted
   (Haiku 5.5, 0 failures). Selection keys `lab_works`,
   `control_lab_works`.
2. **Lineage gate on a drop** (schema/024): `evidence_needed` only when
   the previous version had at least two lineages. schema/023 alone put
   every new single-lab finding into review.
3. **Second extractor**: Sonnet 5.5 on a seeded sample of 200 works
   (decision #27). Same target set in 138 of 200, mean Jaccard 0.72, same
   role for 286 of 299 shared targets (`testbed/results/science-extractors.json`).
   Deviation from the plan: the second extractor measures agreement, it
   does not feed `contested`.
4. **Result** (`testbed/results/science-run-2026-12-07.csv`,
   `science-acceptance.json`): 203 monthly steps loss-free and grounded,
   no model call in the replay or on rerun; 132 retractions; 24 findings
   fell below two lineages and went to review; weaknesses 1–3 green.

