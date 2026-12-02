# Screenshots: Wikidata testbed (domain 1)

Captured from the local view (`make viz`, [`testbed/viz.py`](../../../testbed/viz.py))
on the database after the full replay (2016–2026, 120 monthly steps).
Background: [`testbed/README.md`](../../../testbed/README.md),
results in [`docs/journal.md`](../../journal.md).

## Provenance trees

Read left to right: Wikidata revisions (L0) → yearly claims (L1) → series
(L2) → derived value (L3). Green edges support, orange edges contradict.
A change on the left recomputes everything to its right, nothing else.

**Growth rate of Vienna** – 28 revisions from three lineages, 26 yearly
population claims, one series, one growth rate:

![Provenance tree: Vienna's growth rate](provenance-tree-growth.png)

**Population density** – population and area meet in one derived claim:

![Provenance tree: population density](provenance-tree-density.png)

**Contested claim** – Vienna's elevation: a referenced value (198 m) and an
unreferenced one (151 m) from different lineages stay visible side by side:

![Provenance tree: contested elevation](provenance-tree-contested.png)

## Provenance strands

One row per Wikidata statement over ten years; corrections supersede their
predecessor, removals become retractions:

![Provenance strands for Vienna's population](provenance-strands.png)

## Overview

![Summary tiles](tiles.png)

| | |
|---|---|
| ![Observations per month](observations-per-month.png) | ![City by year](city-by-year.png) |
