# layered-memory

A traceable knowledge pool for AI agents. Every statement can be followed
back to its sources and is **recomputed automatically when those sources
change**.

![Provenance tree: Vienna's population growth rate (L3) rests on a population
series (L2), 26 yearly population claims (L1) and 28 Wikidata revisions (L0)
from three independent lineages](docs/img/testbed-wikidata/provenance-tree-growth.png)

*Provenance tree from the Wikidata testbed: Vienna's growth rate (right)
rests on a population series, 26 yearly population claims and 28 Wikidata
revisions from three lineages (left). Green edges support, orange edges
contradict. If any revision on the left changes, everything to its right is
recomputed; nothing else is.*

## Why

Today's models have three structural weaknesses that larger context windows
do not fix:

1. **Retrieval through text:** the model turns its information need into a
   search query, gets text snippets back and has to reinterpret them. Each
   translation loses something.
2. **Stored conclusions detach from their basis:** you remember the
   conclusion, not what it rested on. When the data changes, the conclusion
   stays.
3. **Internal coherence instead of external checks:** a system that only
   checks new knowledge against its own knowledge can learn its way into a
   closed, wrong world view (echo chamber).

## Core idea

```
  L3  Live       derived at query time, not stored
  L2  Claims     derived, versioned, with evidence and conditions   ┐ any number
  L1  Claims     derived from L0 (and L1)                           ┘ of layers
  L0  Log        observations: measurements, sources, experiments,
                 episodes, human judgements – append only
```

- Edges between layers form a **dependency graph**. New or retracted
  observations trigger **events**; only dependent claims are recomputed
  (event sourcing + truth maintenance), and unchanged results stop the wave
  early.
- New data without an existing edge reaches the right derivers through
  **subscriptions on an ontology**; new derivers are **rolled out** over
  existing data, first in shadow mode.
- Stored are **claims with evidence**, not truths: "X holds under condition
  Z, supported by Y, contradicted by W". Contradictions stay visible
  (`contested`); at query time a **named, versioned decision rule** picks an
  answer and says so.
- **Independent lineages** are counted, not just sources: several papers of
  one lab, or ten labs on one shared dataset, count as one. This makes
  self-confirmation visible (11 % of the multi-paper findings in domain 3).
  It does not detect coordinated fabrication across seemingly independent
  sources: in domain 3 it did not predict retractions
  ([ADR-0028](docs/adr/0028-e4-lineages-show-echo-not-retractions.md)).
- Models read through **MCP with typed queries**. During a recomputation
  wave they read from the last consistent release. What an agent read is
  recorded, so its episode is flagged when that knowledge changes.
- Models only write **proposals** that pass automatic checks.
- **Scopes** (`public → org → project/user`), row-level security, and
  erasure per person that also removes derived content.

The pattern comes from a weather data platform (raw data in an object store,
layers on top, listeners recompute upwards on new data, top layer live per
request) and carries it over to knowledge.

## Positioning

The memory mechanism alone is not new: immutable history, provenance,
cascading invalidation and checks before acceptance are researched
intensively in 2026 (see [`docs/prior-art.md`](docs/prior-art.md)). This
project adds what is missing there: a traceable **knowledge pool built on
raw observations**, with checks on the **independence of evidence** that
make self-confirmation visible, and agent memory and world knowledge in
one model. As agent memory it complements retrieval rather than replacing
it: a maintained state with history next to the raw log means fewer
answers based on outdated facts, not more accurate answers overall
(MemDerive, E5).

## Testbeds

### Domain 1: Wikidata – European capitals (done, M1–M5)

Ten years of Wikidata edit history (2016–2026) for population, area,
country, head of government and elevation of the 49 European capitals:
7,292 observations, replayed month by month in 120 steps. Five derivers
build 1,445 claims up to three layers deep (population → series → growth
rate; density; ranking per year).

![Summary tiles](docs/img/testbed-wikidata/tiles.png)

Results ([`testbed/results/`](testbed/results), [`docs/journal.md`](docs/journal.md)):

- Every one of the 120 steps is **identical to a full recomputation**;
  every claim has a root in L0; 2,400 of 2,400 sampled values match the
  cached Wikidata revisions.
- Median 131 ms per monthly step, max 2.2 s (a mass edit in June 2018),
  on one Postgres instance without a graph database or queue.
- Five fault scenarios (vandalism and revert, retracting a whole source,
  contradiction, new subscription, new deriver version in shadow mode)
  behave as expected.
- MCP server: 10 of 10 acceptance questions answered with revision IDs
  matching the provenance graph; reading as a restricted role.

| | |
|---|---|
| ![Observations per month](docs/img/testbed-wikidata/observations-per-month.png) | ![City by year](docs/img/testbed-wikidata/city-by-year.png) |

**Provenance strands** – one row per Wikidata statement; corrections
supersede their predecessor, removals become retractions:

![Provenance strands for Vienna's population](docs/img/testbed-wikidata/provenance-strands.png)

**Contested claim** – Vienna's elevation: a referenced value (198 m) and an
unreferenced one (151 m) from different lineages:

![Contested claim](docs/img/testbed-wikidata/provenance-tree-contested.png)

The view is a single local HTML file generated from the database
(`make viz`, source [`testbed/viz.py`](testbed/viz.py)). All screenshots:
[`docs/img/testbed-wikidata/`](docs/img/testbed-wikidata/README.md).

### Domain 2: software security (PyPI + OSV) – done (M7)

Two years (2024-12-02 to 2026-12-01) of PyPI releases for the 200 most
downloaded packages and their dependency closure, plus the full git
history of the PyPA and GitHub advisory databases, replayed day by day:
7,511 observations, about one million jobs. Four derivers build claims up
to six layers deep: which versions an advisory affects, how each release
resolves its dependencies, which vulnerabilities a release reaches
through them, and the smallest safe upgrade per package
([ADR-0023](docs/adr/0023-security-domain-data-and-derivers.md)).

Results ([`testbed/results/bottlenecks.md`](testbed/results/bottlenecks.md),
[`docs/journal.md`](docs/journal.md)):

- All 730 days **identical to a full recomputation**, every claim grounded.
- Retracting a vulnerability changes exactly the 200 `pkg.vulnerable`
  claims above it; 195 of 195 sampled vulnerability groups match the
  OSV API.
- 276 `pkg.affected` claims are contested: PyPA and GitHub disagree on
  the affected version range.
- **Does Postgres hold?** With the data copied 100-fold (6.7 million
  edges, 2.8 million jobs) the cost per job stays at 1.9 ms, the same as
  with the original data; provenance and invalidation queries take 1–2 ms
  median. Getting there took five query-plan and vacuum fixes in the core
  ([ADR-0024](docs/adr/0024-bounded-queue-and-invalidation-cost.md));
  no graph database needed ([ADR-0025](docs/adr/0025-e3-postgres-holds-exit-order.md)).

### Domain 3: science with retractions (OpenAlex + Retraction Watch) – done (M8)

1,902 works on cardiac ischemia/reperfusion injury (2010–2025) from
OpenAlex, 132 of them retracted according to the Retraction Watch
database, replayed month by month. A model (Haiku 5.5) extracts the core
finding and molecular targets of each paper – the only model deriver;
its output is a versioned, invalidatable claim like any other. Findings
per target are backed by papers from independent labs; author names are
never stored, only keyed pseudonyms
([ADR-0026](docs/adr/0026-science-domain-data-and-derivers.md)).

- All 203 steps **identical to a full recomputation**, every claim grounded;
  a rerun makes **no new model call**.
- A retraction updates the claim, citation, finding and basis layers above
  it; 24 findings fell below two independent labs and went to review.
- Evidence must point to a text location and pass an independent checker:
  a proposal citing a real but unsuitable paper is rejected
  ([ADR-0027](docs/adr/0027-evidence-relevance-and-independence.md)).
- **Does counting labs instead of papers catch retractions earlier?** No.
  It finds self-confirmation (11 % of multi-paper findings rest on one
  lab), but retracted work – over a third of it from paper mills – looks
  independent ([ADR-0028](docs/adr/0028-e4-lineages-show-echo-not-retractions.md)).

### External benchmark: MemDerive (DeriveMem formal-set-v1.16) – done (M9)

10 synthetic worlds of natural-language event logs (4,692 events), 1,503
end questions and a 132-question panel asked at five checkpoints, scored
deterministically by the benchmark's own script. A model extracts typed
facts per session (generic, no world rules); generic derivers keep the
current state per subject and attribute with its history. Same answer
model for every system (Haiku 5.5 via the subscription, not the paper's
model, so the numbers are compared only within this run)
([ADR-0029](docs/adr/0029-memderive-integration-e5.md)).

| | BM25 | layered-memory only | hybrid |
|---|---|---|---|
| answer correct | 57.8 % | 49.4 % | 56.0 % |
| stale-belief answers | 19.6 % | 15.9 % | 17.2 % |
| refresh after a change | 41.7 % | 44.4 % | 48.7 % |

- **State cards alone lose to raw retrieval** (p 1e-11): extraction drops
  wording and side facts that set and semantic questions need.
- **Hybrid** (5 state cards + 10 BM25 sessions, fixed before its run):
  accuracy statistically indistinguishable from BM25 (p 0.06),
  significantly **fewer stale answers** (52 vs. 88 questions, p 0.003).
  Refresh tends upwards, not significant at n = 115.
- Every world replayed loss-free and grounded; a rerun makes no model call.

### Usable MCP server over one pool – done (M10)

All three domains and the ten MemDerive worlds in one database `lm_pool`:
world knowledge in `public`, each MemDerive world as the memory of its own
agent project ([ADR-0030](docs/adr/0030-usable-mcp-server-pool.md)).
Scope and actor come only from an access token (stored as SHA-256, with
expiry and revocation; stdio or streamable HTTP with a bearer token).
Models read with typed tools or `recall` (state cards plus raw
observations, BM25) and write only proposals and contradictions with
evidence.

- **Acceptance**: ten questions per domain answered over MCP with
  provenance down to the raw observations; a real but unsuitable paper is
  rejected, a contradiction ends in review and changes nothing; a session
  of one world sees nothing of another, not even by direct id; garbage,
  expired and revoked tokens are refused. 1,063 replay steps loss-free.
- **Load** at E3 size (1.3 M claim versions, 6.7 M edges): query plus
  provenance 1–2 ms at the median, up to 3,400 reads/s from one client
  process.
- **E5 through the server**: `recall` serves byte-identical answer prompts
  to the E5 hybrid context. A first version ranked with Postgres full text
  and lost 7.6 points – BM25 is part of the design, not a detail.

### Continuous operation: dependency security – built (M11)

Advisories for Composer and npm (OSV and FriendsOfPHP, ~242,000 records)
live in public; the lockfiles of projects live in their project scopes; a
derived exposure per lockfile says which advisories reach which locked
versions, with the source lineages behind each
([ADR-0031](docs/adr/0031-continuous-dependency-security.md)). A cycle
pulls new advisories and lockfile commits and recomputes only what changed;
a CI job can push its lockfile over MCP with a project token that may
ingest.

- **Same answers as the package managers**: on two fixture projects 61 of
  61 `composer audit` findings and 81 of 81 `npm audit` findings, no extra
  ones; version order and ranges identical to Composer and node-semver on
  every version in the OSV exports.
- **Public changes reach private claims** without breaking isolation:
  each project recomputes under its own scope (fan-out, schema/030).
- Open: the run on real projects over weeks.

## Status

As of 2026-12-08: milestones M0–M10 done, M11 (continuous operation with
dependency security) built and accepted on fixtures (core schema, Wikidata testbed,
replay, MCP server with read sets, fault scenarios, value contracts,
decision rules, gating, rollout, erasure, cascade ablation, security
domain with bottleneck measurement, science domain with a model deriver
and the lineage measurement E4, MemDerive benchmark with E5, usable MCP
server over one shared pool with token auth). See [`docs/roadmap.md`](docs/roadmap.md).

**Does the cascade help answers?** (M6, [ADR-0021](docs/adr/0021-cascade-ablation-design.md),
100 real changes, Haiku 5.5): if a derived claim is served without its
basis, no cascade means 100 % stale answers and "direct dependents only"
leaves every depth-2 value stale; with the cascade, 0 %. If the changed
basis is in the context, the model recomputes itself and only 7 % of
answers stay stale without the cascade – and raw L0 data alone gives 98 %
fresh answers at 2–5× the context. The cascade matters where the basis
cannot be delivered with the answer; this has to be shown again in deeper
domains. Assumptions are marked
as **Assumption** in the text.

## Contents

| Path | Contents |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Layers, memory types, flows, components |
| [`docs/adr/`](docs/adr) | Architecture decision records |
| [`docs/mcp-interface.md`](docs/mcp-interface.md) | Tool interface for models |
| [`docs/validation.md`](docs/validation.md) | What can and cannot be checked automatically |
| [`docs/prior-art.md`](docs/prior-art.md), [`docs/research/`](docs/research) | Existing approaches, what is adopted |
| [`docs/testbed-plan.md`](docs/testbed-plan.md) | Testbeds, known weaknesses, countermeasures |
| [`docs/roadmap.md`](docs/roadmap.md), [`docs/journal.md`](docs/journal.md) | Plan and log of what was done and found |
| [`docs/open-questions.md`](docs/open-questions.md) | Open and decided questions |
| `schema/` | Postgres DDL and functions (Postgres 16), one file per change |
| `examples/` | Scenarios as SQL with assertions (= tests) |
| `testbed/` | Wikidata testbed: fetch, load, derivers, worker, replay; MCP server (`mcp_server.py`, `mcp_core.py`), review, pool; `security/`, `science/`, `memderive/` |
| `scripts/` | Core test, access tokens (`issue_token.py`) |

## Quick start

```bash
brew services run postgresql@16
./scripts/test.sh lm_test     # schema + examples into a fresh DB, aborts on any failure
make test                     # plus Python unit tests
```

Testbed commands: see [`CLAUDE.md`](CLAUDE.md).
