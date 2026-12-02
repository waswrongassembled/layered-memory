# Testbed

Test domains for layered-memory. Plan: [`docs/testbed-plan.md`](../docs/testbed-plan.md),
commands: [`CLAUDE.md`](../CLAUDE.md), log: [`docs/journal.md`](../docs/journal.md).

## Domain 1: Wikidata – European capitals (done, M1–M6)

![Provenance tree: Vienna's growth rate rests on a population series, 26
yearly claims and 28 Wikidata revisions from three lineages](../docs/img/testbed-wikidata/provenance-tree-growth.png)

Ten years of edit history for 49 capitals, replayed month by month; five
derivers up to three layers deep. All screenshots:
[`docs/img/testbed-wikidata/`](../docs/img/testbed-wikidata/README.md).

![Contested claim](../docs/img/testbed-wikidata/provenance-tree-contested.png)

| File | Role |
|---|---|
| `fetch.py`, `entities.json`, `manifest.json` | Fetch revisions (phase 1) |
| `load_l0.py` | Stream → L0 observations (phase 2) |
| `ontology.sql`, `derivers.py` | Terms, contracts, derivers (phase 3) |
| `worker.py` | Outbox → jobs → derivers (phase 4) |
| `replay.py`, `reference.py` | Monthly replay, loss-free check (phase 5) |
| `faults.py` | Five fault scenarios (phase 6) |
| `mcp_server.py`, `mcp_core.py`, `live.py` | MCP access, decision rules (phase 7) |
| `ablation.py` | Cascade ablation (M6) |
| `viz.py`, `viz_template.html` | Local view, source of the screenshots |
| `results/` | Measurements per run |

## Domain 2: software security (PyPI + OSV) – in progress (M7)

## Domain 3: science with retractions – planned (M8)
