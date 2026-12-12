# ADR-0033: Stable document IDs in a lineage table, windows for large batches (prototype)

Status: accepted (2026-12-12). Prototype on synthetic data; continues
ADR-0032.

## Context
ADR-0032 left two points open. First, document IDs in the grouping claim
are anchored on regions so that the claim stays a pure function of L0; an
ID that survives a regrouping (deleted first page, split, merge, late page)
depends on the previous grouping, i.e. on history, and cannot live in the
claim. Second, one grouping per batch recomputes the whole batch on every
change; whether that carries 6,000–10,000 pages was not measured.

## Decision
1. **Stable IDs live in an append-only table `doc_lineage`**
   (`testbed/docs/lineage.sql`), next to the claims, not in them. After
   each new active grouping version, `lineage.catch_up()` compares it with
   the live documents of its subject and appends one row per changed
   document: `new`, `kept` (regions changed), `split` (a new ID for part of
   an old document), `merged` (with the IDs that took over its regions),
   `retired` (all regions hidden or erased), `revived`. Unchanged
   documents write nothing; `doc_lineage_runs` records each processed
   version. Live state = latest row per ID unless merged or retired
   (`doc_lineage_current`).
2. **Overlap rule with anchor tie-break** (`match_overlap`): a new document
   keeps the ID of the old document it shares most regions with; on a tie
   the pair with the same first region wins, then the pair whose new
   document contains the old first region. IDs only break remaining ties,
   so the result does not depend on how IDs were minted (a test checks
   both orders).
3. **Revival:** a document that comes back with exactly the regions a
   merged or retired document last had gets that ID back. Undoing a merge
   or a hide therefore restores the IDs, as undo restores the grouping.
4. **New IDs are `uuid5(subject, grouping version, anchor)`**:
   deterministic for a given history, opaque, and they do not repeat the
   region ID of a page that may be erased later.
5. **Lineage rows hold identifiers only** (stable ID, grouping version,
   region IDs = batch + position + region), no page content: the same
   class of data as `claim_inputs` edges and `claims.subject`, which a
   purge also keeps. A purge leaves the lineage untouched (tested).
   Row-level security as for claims; the view is `security_invoker`.
   This holds only while batch IDs and region IDs are content-free.
   **Decided 2026-12-12 (user):** batch IDs are always generated (UUID or
   sequence), never derived from a file name or a person's name; under
   that rule the lineage needs no pseudonymisation on purge.
6. **Windows for large batches.** The intake may cut a batch into windows
   (`assign_windows`): a new window at the first safe cut once the window
   has at least N pages. A safe cut is a page that certainly starts a
   document (page "1 of m" or a new reference value) with a layout
   different from the previous page (a letter scanned back to front has
   the same layout on both pages). A page and a correction carry the
   window; the grouping subject is `<batch>@<window>`; each window is
   grouped and has its lineage on its own. Without a window field nothing
   changes.
8. **Moving a page into another window** (decided 2026-12-12, user): the
   intake writes a superseding page observation that differs only in
   `window` (same data key, so a deletion still covers both). The grouping
   deriver targets the window of the new and of the superseded page, so
   both are regrouped; a move correction in the target window then puts
   the page into place. Tested in the smoke test (step 6: a late page of a
   letter in the first window).
7. **Core fix found by the measurement (`schema/032`).**
   `record_claim_version` and `retract_claim` compared
   `input_fingerprint = input_fingerprint(p_inputs)`; with a sequential
   scan of `derivation_runs` the SHA-256 over all inputs ran once per
   scanned row, so writes of claims with many inputs got slower with every
   run (1.5 s → 3.5 s per change over 37 changes at 10,000 pages). The
   fingerprint is now computed once.

## Measurement
`testbed/docs/bench.py --pages 10000 --window 200 --changes 10`
(`testbed/results/docs-bench.json`; one machine, local Postgres 16, no other
load; synthetic pages; 37 changes per mode in the same seeded order: join,
move, undo, late page):

| | whole batch | windows (≥ 200 pages, 50 windows) |
|---|---|---|
| per change, median (worker + lineage) | 1.7–1.9 s | 50–70 ms (late page 18 ms) |
| per change, max | 3.3 s | 243 ms |
| grouping value written per change | 1.1 MB JSON | 23 KB |
| input edges written per change | 10,013 | 205 |
| read + group only (no write) | 171 ms | 11 ms |
| intake of 10,000 pages (worker, batch mode) | 9.3 s | 5.1 s |
| documents at the end | 5,293 | 5,293, identical |

Most of the whole-batch cost is writing: 10,000 input edges per version,
each checked by the edge-scope trigger, plus the run inputs. Grouping
itself is 45 ms in memory for 10,000 pages.

## Consequences
- Large batches need windows: a whole-batch grouping writes about 1 MB and
  10,000 edges per correction; 1,000 corrections would be about 1 GB of
  values and 10 M edges for one batch.
- A correction that crosses a window boundary (join at the first region of
  a window, a move into another window) is ignored by the grouping and
  listed as `ignored_corrections`; the page has to be moved into the
  target window first (decision 8). A late page goes into the last window
  at intake.
- The safe-cut rule is a heuristic on local signals; a document without
  page numbers or references that starts right after a window reached N
  pages is not cut, so windows grow until the next safe page.
- Lineage is written after the worker, not by it: a product runs
  `catch_up()` as a consumer of new grouping versions. Grouping versions
  superseded before `catch_up()` ran are skipped; the overlap rule then
  compares the last processed state with the current one.
- The lineage keeps its own membership per row, so it does not depend on
  older grouping versions; a purge that empties them does not affect it.

## Rejected alternatives
- **Stable IDs inside the grouping claim** (the deriver reads its previous
  output): the claim would no longer equal a recomputation from L0.
- **Lineage as L0 observations:** possible, but the rows are derived from
  claims, not observed; they would enter the outbox and the invalidation
  graph for nothing.
- **Random UUIDs for new documents:** a replay of the same history would
  give different IDs.
- **Windows of a fixed number of pages:** a document would span two
  windows whenever a boundary falls inside it.
