# ADR-0031: Continuous operation with dependency security (Composer + npm)

Status: accepted (2026-12-08, roadmap M11). Use case, ecosystems, lockfile
source and the public advisory set decided with the user on 2026-12-08.

## Context
After M10 the MCP server reads well, but nothing flows in by itself: raw
data enters only through batch replays, there is no MCP tool for raw data,
no schedule, and agent memory extraction reads from a cache. "Learning"
here means that the knowledge grows and is recomputed when its basis
changes – no model is trained. M11 sets up continuous operation on one real
use case and measures it over time.

Decided with the user on 2026-12-08:
1. **Use case: dependency security** (instead of Claude Code memory first):
   public data that changes daily, no personal data, a clear reference
   (the package managers' own audits), and the cascade matters (an
   advisory change must reach every affected project).
2. **Ecosystems: Composer and npm** (PHP/Symfony/Sulu backends and
   frontend builds).
3. **Lockfiles from local git checkouts**, configured outside the
   repository (`~/.config/layered-memory/projects.json`); project names
   and paths are client data and only live in project scopes.
4. **All advisories in public** (after a security review, below).

## Decision

### Versions and ranges (`testbed/deps/versions.py`)
Lockfiles pin exact versions and OSV gives affected versions as events, so
only an order of versions is needed. Composer: `VersionParser::normalize`
(incl. branch aliases such as `8.x-dev`) and PHP's `version_compare`. npm:
SemVer 2.0 precedence as node-semver. Packagist bounds are read the way
Composer reads the GHSA constraints they come from (`>= X` and `< X` take
`X-dev`, i.e. pre-releases of a lower bound are affected, pre-releases of
the fix are not). A range whose bound has no order is reported as not
evaluable instead of being guessed. FriendsOfPHP constraints are a
`COMPOSER` range type evaluated with Composer's own rules.

### Sources and data (`testbed/deps/ontology.sql`)
- `dep.advisory` (public): every record of the OSV exports for Packagist
  and npm (GHSA, Drupal, OpenSSF malicious packages) and of
  FriendsOfPHP/security-advisories (Unlicense; `composer audit` uses it,
  OSV does not import it). A sync compares the exports with the current
  observations: new, changed (supersedes), withdrawn and removed
  (retraction). History starts with the first sync; the exports are
  snapshots. Details, references and credits are dropped.
- `dep.lockfile` (project scope): `composer.lock` / `package-lock.json`
  (v1–v3) at every commit that touched it, read from git, never from the
  working tree; only names, versions and the dev flag.
- `dep.exposure` (project scope, per lockfile): the advisories reaching
  locked versions, grouped by aliases (label: a CVE, else a GHSA id), with
  severity, number of source lineages, malware flag, the matching package
  versions and the advisories that could not be evaluated.

### Fan-out across scopes (schema/030)
A job runs under the scope of its event and its deriver reads under
row-level security of that scope (ADR-0030). A public advisory change could
therefore never reach a project's exposure. A subscription with `fan_out`
also creates one job per descendant scope; each job finds its targets under
its own scope, so isolation holds (example 16: no job reaches a sibling).
The exposure deriver takes lockfiles only from the job's own scope, never
from an ancestor.

### Ingestion over MCP (schema/031, `mcp_core.record_observation`)
`record_observation(term, source, content, ref)` stores raw data in the
session's own scope: only project scopes, only tokens with the capability
`ingest` (new column `access_tokens.capabilities`, closed set), the term's
ingest function from the domain module parses and checks the content (for
`dep.lockfile`: the lockfile text), `observed_at` not in the future, the
same content under the same ref is stored once. A CI job of a project can
thus push its lockfile with a project token.

### Operation (`testbed/deps/cycle.py`, `launchd.py`)
One cycle: OSV exports by conditional GET, FriendsOfPHP by `git pull`,
lockfile commits, advisory sync, worker until idle (batched). Each cycle
appends a JSON line to `$LM_DATA_DIR/deps/cycles.jsonl` with timings and,
per lockfile, the advisory groups that appeared or disappeared with the
latency from when they became knowable (the later of publication and
lockfile commit) to the claim. A generated launchd agent runs it every N
hours; it is not installed automatically.

## Measurement

Version order and ranges against the installed reference implementations
(`version_check.py`, `testbed/results/deps-version-check.json`), on every
version in the OSV exports:

| Check | Cases | Mismatches |
|---|---|---|
| Packagist order (Composer `Comparator`) | 22,789 versions, 478,562 pairs | 0 |
| Packagist ranges (`Semver::satisfies`) | 756,779 | 0 |
| FriendsOfPHP ranges (`Semver::satisfies`) | 55,999 | 0 |
| npm order (node-semver `compare`) | 10,813 versions, 227,056 pairs | 0 |
| npm ranges (`satisfies`, includePrerelease) | 240,004 | 0 (7,775 without includePrerelease, all pre-releases) |

OSV's own enumeration of affected versions disagrees with Composer for 492
Packagist pre-release cases; Composer is the reference here.

Load on a fixture database (2 projects, 4 scopes, no other load):
initial sync of 240,013 OSV records 33 s; 959,866 fan-out jobs in 379 s
(`--batch 500`), 0 failed. Daily-sized deltas: 2,182 FriendsOfPHP records
8 s sync + 7 s worker; a full cycle with network (npm export of 224 MB
changed) 40 s.

Acceptance (`audit_compare.py`, `testbed/results/deps-audit-compare.json`):
two fixture projects with deliberately old dependencies, generated by
Composer 2.11 and npm 10.9 (lockfile only).

| Lockfile | Audit findings | Matched | Missed | Extra in ours |
|---|---|---|---|---|
| composer.lock (63 packages) | 61 | 61 | 0 | 0 |
| package-lock.json | 81 | 81 | 0 | 0 |

Before FriendsOfPHP was added, 15 of the 61 Composer findings were
missing. A cycle after a lockfile upgrade (guzzle) removed exactly the
guzzle advisory groups.

Smoke test (`make test-deps`, part of `make test`): synthetic records and
two temporary git repositories through five steps (initial state,
narrowed range via fan-out, withdrawn advisory, lockfile upgrade, CI push
over MCP), loss-free at every step, current inputs only, row-level security
between projects, idempotent reruns, refused writes (public, org,
read-only token, malformed content, future time).

Not yet measured: real projects and operation over weeks (latency, false
alarms over time); see `docs/open-questions.md` #31.

## Consequences
- The pool now takes continuous data: a schedule, an MCP ingestion path
  with write capability, and public changes that reach private claims.
- Public holds about 242,000 advisories independent of any tenant; the
  initial load costs one fan-out job per record and descendant scope
  (about 1 M jobs for 4 scopes, growing with the number of scopes); daily
  deltas are small.
- A project sees claims of its ancestor org (scope model); lockfiles only
  enter project scopes, and derivations never take a lockfile from an
  ancestor.

## Rejected alternatives
- **Advisories selected by the packages in lockfiles** (first version):
  any reader of public could infer which packages some project uses; a
  malware entry would reveal a compromised project (security review).
- **Advisory copies per project scope**: no leak and small, but world
  knowledge would not be shared and each project would hold duplicates.
- **Derivers reading across scopes as the owner** to reach projects from a
  public change: undoes the isolation of ADR-0030.
- **Range syntax (`^1.2`) or composer.json/package.json instead of
  lockfiles**: the installed versions are what matters; lockfiles pin
  them.
- **Packagist's advisory API instead of the FriendsOfPHP repository**: the
  same data, but tied to an API's terms, without deletions and with
  package names sent per query; the repository is public domain and works
  offline.
- **History backfill from the GHSA git clone**: needed only for replay
  experiments, not for operation; history starts with the first sync.
- **Claude Code memory as the first use case**: free text, personal data in
  sessions and model costs per session; deferred, the same ingestion path
  serves it later.
