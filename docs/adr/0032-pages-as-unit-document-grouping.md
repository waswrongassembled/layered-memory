# ADR-0032: Pages as the unit, documents as a correctable grouping (prototype)

Status: accepted (2026-12-11). Prototype on synthetic data; decided with the
user on 2026-12-11.

## Context
Document intake from batch scans has a recurring problem: a scanner
delivers a stack of pages, and which pages form one document is a guess
that later turns out wrong (an attachment without page numbers, identical
terms on many back sides, a page lost by a double feed, several receipts
on one scan, long contracts without page numbers, monthly invoices of the
same template). If the document is the stored unit, every regrouping
rewrites stored data and loses the trace.

The question was whether the model of this repository carries the case
without new machinery: pages as raw observations, documents as a derived
claim, human corrections as observations, deletion as retraction plus
purge (ADR-0001, ADR-0002, ADR-0017).

## Decision
1. **Page = L0 observation `doc.page`.** Identity is the scan instance
   (batch + position), never the content hash. Identical back sides stay
   separate observations; a content hash is only a signal ("recurring
   page"). Pages are never changed; a blank page is hidden by the
   grouping, not deleted.
2. **Region as the unit inside a page.** A page has regions, "full" by
   default; several receipts on one scan are several regions with a box.
   Groupings refer to region IDs (`<page>#<region>`).
3. **Document grouping = L1 claim `doc.grouping`, subject = batch.** One
   pure function over the current pages and corrections: ordered region
   lists per document, confidence, the signals used, issues (missing,
   duplicate, out-of-order pages) and status `auto` or `review`. The
   decision rule and its threshold are the deriver version
   (`doc_grouping@1`, threshold 0.8): changing the threshold is a new
   version and goes through rollout (ADR-0020).
4. **Corrections = L0 `doc.correction` (human_judgement):** split_before,
   join, move, hide, unhide. A human correction wins over every signal.
   Undo = a retraction observation; the grouping is then recomputed and is
   identical to the state before the correction.
5. **Uncertain is never automatic.** A missing page, an attachment
   recognised only by a layout change, or continuity that needs a text
   evaluation gives `review`.
6. **Document IDs** are anchored on the first content region in scan order,
   so the grouping stays recomputable from L0. IDs that must survive a
   regrouping come from the overlap rule `stable_ids()` between two
   consecutive groupings (larger overlap keeps the ID; on a split the
   larger part keeps it). A product needs these stable IDs in an
   append-only lineage table, because the overlap rule depends on history
   and is not a function of the current L0.
7. **Deleting a page is two-phase** with one data key per page:
   `request_erasure` retracts the page and the grouping is recomputed;
   `purge_erasure` is refused until then and afterwards empties every
   older grouping version that read the page.

Code: `testbed/docs/` (`derive.py`, `scenario.py`, `smoke.py`), tests
`testbed/test_docs_grouping.py` (one per edge case, corrections, stable
IDs) and `make test-docs` (database, worker, undo, late page, deletion).

## Consequences
- The six edge cases are covered by tests on synthetic data; what each one
  needs (local signal or text evaluation) is in the signal name.
- One claim per batch keeps moves across documents atomic, but every
  change regroups the whole batch. Fine for batches of hundreds of pages;
  for very large batches the grouping should be cut into windows at
  certain boundaries (first page, different reference).
- Purging a page empties all older grouping versions of its batch, not only
  the documents it was in: the derived history of the batch is shorter
  after a deletion.
- The prototype stores page signals as plaintext payload. In a product the
  page image and text sit encrypted under the page key or in a blob that
  is deleted in phase 2 (ADR-0009).
- Facts extracted from pages (amounts, dates) are not part of the
  prototype. They would be L2 claims on page regions, so they follow their
  page when documents are regrouped.

## Rejected alternatives
- **Document as the stored unit with mutable page lists:** loses the trace
  of every regrouping and makes undo a special case.
- **Deduplicating pages by content hash:** merges identical back sides and
  pages of the same template.
- **Transitive deletion over the graph in one step:** removes too much or
  too little when a claim has several inputs; recomputation first, purge
  second.
- **Overlap-based IDs inside the deriver:** the deriver would read its own
  previous output, and the claim would no longer equal a recomputation
  from L0.
