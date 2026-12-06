# ADR-0023: Security domain (M7): data sources, L0 mapping, derivers

Status: accepted (2026-12-02, roadmap M7). Decisions on history source,
ecosystem, scope and resolution taken with the user on 2026-12-02.
Amended 2026-12-03: vulnerability groups as alias closure (user decision),
commit times in UTC (see "Amendment 2026-12-03").

## Context
The testbed plan (domain "software security") assumed that OSV exports
carry the change history of an entry ("new version when `modified`
changes"). They do not: the per-ecosystem `all.zip` is a snapshot of the
current state, and the OSV API also only serves the current state. A
replay needs the history. The plan also left open npm vs. PyPI, how
dependencies are resolved, and how transitive affectedness is derived
without cycles in the claim graph (PyPI dependency graphs contain cycles).

## Decision
**Sources.**
- Advisory history from the git repositories OSV imports from:
  `pypa/advisory-database` (PYSEC, full clone) and
  `github/advisory-database`, `advisories/github-reviewed` (GHSA, blobless
  partial clone, blobs fetched in batches). Each committed version of an
  advisory file is one observation; commit time = `observed_at`. The
  current OSV PyPI export is used only to select the GHSA files that
  concern PyPI. `testbed/security/advisories.py`.
- Ecosystem PyPI. Packages: the 200 most downloaded projects
  (hugovk/top-pypi-packages, 30-day list, frozen in
  `testbed/security/roots.json`) plus their dependency closure. Release
  metadata from the PyPI JSON API: upload time, `requires_python`,
  `requires_dist`. `testbed/security/pypi.py`.
- Window 2024-12-01 to 2026-12-01, replay day by day. Releases needed:
  every final release in the window, the newest one before it, and every
  version the resolver can select at any time in the window (fixpoint at
  fetch time, so only needed metadata is fetched).
- Privacy: only package names, versions, times, version constraints and
  the advisory fields id, aliases, dates, withdrawn, severity and PyPI
  `affected` are kept. Free text, references and `credits` (names of
  people) are dropped; no maintainer fields from PyPI.

**Lineages.** `pypi` for releases; `osv:pypa` and `osv:ghsa` for
advisories. **Assumption:** the two databases are independent lineages.
They are not fully (PYSEC entries are often imported from NVD/GHSA); this
is a known simplification for weakness 3 and is reported, not corrected.

**L0 mapping.**
- `pkg.release` (source), entity `name@version`, payload with
  `requires_dist` and `requires_python`.
- `vuln.advisory` (source), entity = advisory id, payload = reduced record
  plus the list of affected package names; each version supersedes the
  previous one of the same id. A deleted file or a `withdrawn` state is a
  `retraction` that supersedes the previous version. Narrowing a version
  range is an ordinary superseding version (deviation from the plan, which
  called it a retraction; the effect on current observations is the same).

**Resolution** (`testbed/security/resolve.py`): fixed environment CPython
3.12, Linux x86_64, no extras; each requirement resolved on its own to the
newest *known* release (= present in L0) that matches and admits Python
3.12; final releases before pre-releases. Because "known" is defined by
L0, the replay needs no time parameter. **Assumption:** `requires_dist`
null in the PyPI JSON means no declared dependencies (1,151 of 5,074
releases, mostly packages without dependencies such as uv, ruff, numpy,
certifi); a release whose metadata PyPI lacks looks the same. Deviations from pip (no global
backtracking, yanked releases ignored) are documented, not rebuilt.

**Vulnerability identity.** Group key per advisory: smallest CVE id among
id and aliases, else smallest GHSA id, else the id itself. PYSEC and GHSA
entries for the same CVE fall into one group, so the two lineages meet on
one claim. *Amended 2026-12-03:* the group is the alias closure, see below.

**Derivers** (`testbed/security/derive.py`):
- L1 `pkg.affected` (`name@version`, condition `{"vuln": group}`):
  exists if any current advisory of the group says the version is affected
  (ECOSYSTEM ranges or explicit `versions`). Another lineage that covers
  the package but not this version → `contradicts` → `contested`.
  Severity from GHSA (`LOW|MODERATE|HIGH|CRITICAL`), otherwise `UNKNOWN`.
- L1 `pkg.resolved` (`name@version`): requirement → selected version;
  inputs are the release itself and the selected releases.
- L2+ `pkg.vulnerable` (`name@version`): all vulnerability groups reached
  through the resolved dependencies, each with a shortest path. Recursive
  over the claims of the dependencies, so depth in the claim graph follows
  depth in the dependency graph. **Cycles:** members of the package's own
  strongly connected component (dependencies that lead back to it) are
  expanded inline from their `resolved`/`affected` claims instead of being
  used as claim inputs; every other dependency enters through its own
  `pkg.vulnerable` claim. This keeps the claim graph acyclic.
- L3 `pkg.safe_upgrade` (package): the smallest known version newer than
  every version with a vulnerability of severity HIGH, CRITICAL or UNKNOWN
  (direct or transitive), or none. **Assumption:** UNKNOWN counts as high
  (conservative).

**Checks per step** as in domain 1 (loss-free against a full
recomputation from L0, provenance, runtime), plus: retracting an advisory
changes exactly the `pkg.vulnerable` claims above it. Cross-check against
the OSV API is only possible for the final state (the API has no history);
it runs on a sample of package versions at the end of the replay.

## Amendment 2026-12-03 (found by the OSV cross-check)
1. **Alias closure.** GHSA and PyPA do not always list each other: the
   GHSA entry of a uv vulnerability has no aliases, the PYSEC entry lists
   the CVE and the GHSA id. A group per record split one vulnerability
   into two groups (2 of 606 at the window end) and counted it twice.
   Now advisories of a package that are linked through ids or aliases
   form one group (connected component); the label is the group key over
   all ids of the component. It is computed by the deriver from the
   current advisories, not stored at load time, so a link that appears
   later merges the groups from then on: the old claim is retracted, a
   new one is written (smoke test `other@1.0`). An advisory change
   re-derives every group whose label can change: all ids of the changed
   record before and after and of the components linked to it.
   Components are per package; a link only through an advisory of
   another package is not followed.
2. **Commit times in UTC.** `git log` prints commit times with the
   committer's offset; compared as text, an add (+11:00) sorted after the
   delete of the same file (Z). 195 advisories deleted from the PyPA
   repository (mostly temporary `PYSEC-0000-*` names) stayed alive.
3. **Cross-check alias-aware.** The OSV API merges aliases from sources
   this testbed does not read (e.g. a CVE assigned after the GHSA entry
   without a new commit in the GHSA repository). A group matches an OSV
   entry if they share any id or alias.

## Consequences
+ Real history with two lineages; contested claims arise from real range
  disagreements between PyPA and GHSA.
+ A release of a base package (urllib3, certifi, typing-extensions)
  re-resolves many package versions: the breadth case for weakness 8.
+ Recursive `pkg.vulnerable` gives claim depth equal to dependency depth.
− Commit time is the time an entry reached the database, not the time
  OSV served it; close but not identical.
− The top-200 list is today's, not the one at the window start.
− Simplified resolution can differ from what pip installs.
− Cycle handling makes a `pkg.vulnerable` claim read the claims of its
  whole component; components are small in practice (to be measured).

## Rejected alternatives
- OSV snapshot only: no replay, no real retractions.
- npm: one lineage only (GHSA), 223 MB export mostly malware entries,
  needs a semver implementation.
- Global resolution with backtracking (pip's resolver): out of scope for a
  testbed, and it would make one release change resolutions far away in
  ways the plan does not need to test.
- One `transitively_affected` claim per (version, vulnerability): far more
  claims without more information; the path is kept in the value.
- Group key per record (original decision): splits vulnerabilities when
  only one source lists the other (amendment 1).
- Recursive claims without cycle handling: a dependency cycle would make
  two claims invalidate each other forever.
