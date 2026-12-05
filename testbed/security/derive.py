"""Domain 2 derivers (software security, PyPI + OSV), ADR-0023.

Same interface as testbed/derivers.py (imported from there) (targets / gather / compute; pure
compute functions are tested without a database in test_security.py), so
the worker and the replay can run either domain.

Terms:
  L0  pkg.release      entity name@version, requires_dist / requires_python
      vuln.advisory    entity advisory id, reduced OSV record, group key
  L1  pkg.affected     name@version, {"vuln": group}: directly affected
      pkg.resolved     name@version: requirement -> selected version
  L2+ pkg.vulnerable   name@version: vulnerability groups reached, with path
  L3  pkg.safe_upgrade package (roots only): smallest version above all
                       versions with a high (or unknown) vulnerability
"""

from __future__ import annotations

import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import resolve  # noqa: E402
from derivers import (SCOPE_PUBLIC, Deriver, Result, Target, claim_input, obs_input,  # noqa: E402,F401
                      target)

SEVERITY_ORDER = {"UNKNOWN": 0, "LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
BLOCKING = {"HIGH", "CRITICAL", "UNKNOWN"}  # ADR-0023: unknown counts as high
PREFERRED_LINEAGE = "osv:ghsa"  # carries severity
ROOTS_FILE = Path(os.environ.get("LM_SECURITY_ROOTS", HERE / "roots.json"))  # override: multiply.py


def roots():
    try:
        return set(json.loads(ROOTS_FILE.read_text())["packages"])
    except FileNotFoundError:
        return set()


ROOTS = roots()


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def node(package, version):
    return f"{package}@{version}"


def split_node(n):
    package, _, version = n.rpartition("@")
    return package, version


def group_of(record):
    """Vulnerability group: smallest CVE among id and aliases, else smallest
    GHSA, else the id itself (ADR-0023)."""
    ids = [record["id"], *record.get("aliases", [])]
    for prefix in ("CVE-", "GHSA-"):
        hits = sorted(i for i in ids if i.startswith(prefix))
        if hits:
            return hits[0]
    return record["id"]


def record_ids(record):
    return [record["id"], *record.get("aliases", [])]


def alias_groups(advisories):
    """Advisory observations of one package -> {observation id: group}.

    Advisories linked through their ids or aliases form one group (alias
    closure, ADR-0023 amendment): GHSA and PyPA do not always list each
    other, so the group of a single record can split one vulnerability in
    two. The label is group_of over all ids of the connected component.
    Computed from the current advisories at derivation time, so a link that
    appears later merges groups from then on."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a in advisories:
        ids = record_ids(a["payload"]["record"])
        for i in ids[1:]:
            ra, rb = find(ids[0]), find(i)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
        find(ids[0])
    members = defaultdict(set)
    for x in list(parent):
        members[find(x)].add(x)
    label = {root: group_of({"id": min(ids), "aliases": sorted(ids)}) for root, ids in members.items()}
    return {a["id"]: label[find(a["payload"]["record"]["id"])] for a in advisories}


def in_ranges(version, ranges):
    """OSV ECOSYSTEM range evaluation for one PyPI version."""
    v = resolve.version(version)
    if v is None:
        return False
    for r in ranges:
        events = []
        for e in r.get("events", []):
            (kind, raw), = e.items()
            if kind == "introduced" and raw == "0":
                events.append((0, None, kind))
                continue
            ev = resolve.version(str(raw))
            if ev is not None:
                events.append((1, ev, kind))
        events.sort(key=lambda x: (x[0], x[1]) if x[1] is not None else (x[0],))
        affected = False
        for _, ev, kind in events:
            if kind == "introduced":
                if ev is None or v >= ev:
                    affected = True
            elif kind == "fixed" and ev is not None and v >= ev:
                affected = False
            elif kind == "last_affected" and ev is not None and v > ev:
                affected = False
            elif kind == "limit" and ev is not None and v >= ev:
                affected = False
        if affected:
            return True
    return False


def advisory_verdict(record, package, version):
    """None if the advisory does not cover the package, else True/False."""
    entries = [a for a in record.get("affected", []) if a["package"] == package]
    if not entries:
        return None
    return any(version in a.get("versions", []) or in_ranges(version, a.get("ranges", []))
               for a in entries)


def max_severity(values):
    return max(values, key=lambda s: SEVERITY_ORDER.get(s, 0), default="UNKNOWN")


# ---------------------------------------------------------------------------
# Pure compute functions
# ---------------------------------------------------------------------------

def compute_affected(tgt, release, advisories):
    """release: current release observation of the target version or None.
    advisories: current advisory observations of the group that mention the
    package, each {"id","lineage_key","observed_at","payload"}."""
    if release is None:
        return None
    package, version = split_node(tgt.subject)
    verdicts = []
    for a in advisories:
        v = advisory_verdict(a["payload"]["record"], package, version)
        if v is not None:
            verdicts.append((a, v))
    yes = [a for a, v in verdicts if v]
    if not yes:
        return None
    primary = max(yes, key=lambda a: (a["lineage_key"] == PREFERRED_LINEAGE, a["observed_at"], a["id"]))
    affirming_lineages = {a["lineage_key"] for a in yes}
    inputs = [obs_input(release["id"]), obs_input(primary["id"])]
    for a, v in verdicts:
        if a is primary:
            continue
        if v:
            inputs.append(obs_input(a["id"], "supports"))
        elif a["lineage_key"] not in affirming_lineages:
            inputs.append(obs_input(a["id"], "contradicts"))
    severity = max_severity([a["payload"]["record"].get("severity") or "UNKNOWN" for a in advisories])
    return Result({"affected": True, "severity": severity,
                   "advisories": sorted(a["payload"]["record"]["id"] for a in yes)}, inputs)


def compute_resolved(tgt, release, available):
    """release: release observation of the target; available: {package:
    {version: {"id", "requires_python"}}} of all known releases of the
    requirements' packages."""
    if release is None:
        return None
    # PyPI reports no Requires-Dist as null: no declared dependencies (ADR-0023, assumption)
    reqs = release["payload"].get("requires_dist") or []
    deps, inputs = {}, [obs_input(release["id"])]
    for dep, spec in sorted(resolve.applicable_requirements(reqs).items()):
        known = available.get(dep, {})
        sel = resolve.select(spec, {v: m["requires_python"] for v, m in known.items()})
        deps[dep] = {"spec": spec, "version": sel}
        if sel is not None:
            inputs.append(obs_input(known[sel]["id"]))
    return Result({"deps": deps}, inputs)


def strongly_connected_with(start, edges):
    """Nodes reachable from start that can reach start back (start's SCC)."""
    reach, todo = {start}, [start]
    while todo:
        for d in edges.get(todo.pop(), ()):
            if d not in reach:
                reach.add(d)
                todo.append(d)
    back = {start}
    rev = {}
    for n in reach:
        for d in edges.get(n, ()):
            rev.setdefault(d, set()).add(n)
    todo = [start]
    while todo:
        for p in rev.get(todo.pop(), ()):
            if p not in back:
                back.add(p)
                todo.append(p)
    return back & reach


def compute_vulnerable(tgt, data):
    """data: {"resolved": {node: {"id", "deps": [node]}} for the target's SCC
    (incl. the target), "affected": {node: [{"id", "vuln", "severity"}]} for
    the SCC, "frontier": {node: {"id", "vulns"}} for dependencies outside
    the SCC that have a claim}."""
    resolved, affected, frontier = data["resolved"], data["affected"], data["frontier"]
    if tgt.subject not in resolved:
        return None
    scc = set(resolved)
    best = {}  # vuln -> (path, severity)

    def offer(vuln, path, severity):
        cur = best.get(vuln)
        if cur is None or (len(path), path) < (len(cur[0]), cur[0]):
            best[vuln] = (path, severity)

    paths, queue = {tgt.subject: [tgt.subject]}, [tgt.subject]
    while queue:
        n = queue.pop(0)
        p = paths[n]
        for a in affected.get(n, []):
            offer(a["vuln"], p, a["severity"])
        for d in resolved[n]["deps"]:
            if d in scc:
                if d not in paths:
                    paths[d] = p + [d]
                    queue.append(d)
            elif d in frontier:
                for vuln, info in frontier[d]["vulns"].items():
                    offer(vuln, p + info["path"], info["severity"])
    inputs = [claim_input(resolved[n]["id"]) for n in sorted(scc)]
    inputs += [claim_input(a["id"]) for n in sorted(scc) for a in affected.get(n, [])]
    used = sorted({d for n in scc for d in resolved[n]["deps"] if d not in scc and d in frontier})
    inputs += [claim_input(frontier[d]["id"]) for d in used]
    value = {"vulns": {v: {"severity": s, "path": p} for v, (p, s) in sorted(best.items())}}
    return Result(value, inputs)


def compute_safe_upgrade(tgt, claims):
    """claims: current pkg.vulnerable claims of all versions of the package."""
    versions = []
    for c in claims:
        _, ver = split_node(c["subject"])
        pv = resolve.version(ver)
        if pv is None:
            continue
        bad = any(i["severity"] in BLOCKING for i in c["value"]["vulns"].values())
        versions.append((pv, ver, bad, c["id"]))
    if not versions:
        return None
    versions.sort()
    bad = [x for x in versions if x[2]]
    safe = None
    if bad:
        top = bad[-1][0]
        safe = next((ver for pv, ver, b, _ in versions if pv > top and not b and not pv.is_prerelease), None)
    value = {"upgrade_needed": bool(bad), "safe_version": safe,
             "bad_versions": len(bad), "known_versions": len(versions)}
    return Result(value, [claim_input(cid) for *_, cid in versions])


# ---------------------------------------------------------------------------
# Database access
# ---------------------------------------------------------------------------

CURRENT = "('active','stale','contested')"


def _obs_rows(cur):
    return [{"id": str(r[0]), "lineage_key": r[1], "observed_at": r[2].isoformat(), "payload": r[3]}
            for r in cur.fetchall()]


def _observation(conn, oid):
    with conn.cursor() as cur:
        cur.execute("""select o.term_id, o.payload, p.payload from observations o
                         left join observations p on p.id = o.supersedes_observation_id
                        where o.id = %s""", (oid,))
        return cur.fetchone()


def _claim_of_version(conn, cvid):
    with conn.cursor() as cur:
        cur.execute("""select c.term_id, c.subject, c.conditions, cv.value from claim_versions cv
                         join claims c on c.id = cv.claim_id where cv.id = %s""", (cvid,))
        return cur.fetchone()


def release_obs(conn, subject):
    with conn.cursor() as cur:
        cur.execute("""select id, lineage_key, observed_at, payload from observations o
                        where term_id = 'pkg.release' and payload->>'entity' = %s
                          and kind = 'source' and observation_is_current(o.id)""", (subject,))
        rows = _obs_rows(cur)
    return rows[0] if rows else None


def known_versions(conn, package):
    with conn.cursor() as cur:
        cur.execute("""select payload->>'version', id::text, payload->>'requires_python' from observations o
                        where term_id = 'pkg.release' and payload->>'package' = %s
                          and kind = 'source' and observation_is_current(o.id)""", (package,))
        return {v: {"id": i, "requires_python": rp} for v, i, rp in cur.fetchall()}


def advisories_for(conn, package, group=None):
    """Current advisories that mention the package; with group, only those
    of that alias group (alias_groups)."""
    with conn.cursor() as cur:
        cur.execute("""select id, lineage_key, observed_at, payload from observations o
                        where term_id = 'vuln.advisory' and kind = 'source'
                          and payload->'packages' ? %s and observation_is_current(o.id)""", (package,))
        rows = _obs_rows(cur)
    if group is None:
        return rows
    groups = alias_groups(rows)
    return [a for a in rows if groups[a["id"]] == group]


def claimed_groups(conn, subjects):
    """Groups with a current pkg.affected claim on any of the subjects."""
    with conn.cursor() as cur:
        cur.execute("""select distinct c.conditions->>'vuln' from claims c
                         join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'pkg.affected' and c.subject = any(%s)
                          and cv.status in ('active','contested','stale')""", (subjects,))
        return {r[0] for r in cur.fetchall()}


def current_claim(conn, term, subject):
    with conn.cursor() as cur:
        cur.execute(f"""select cv.id::text, cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                         where c.term_id = %s and c.subject = %s and c.conditions = '{{}}'::jsonb
                           and cv.status in {CURRENT}""", (term, subject))
        return cur.fetchone()


def dependents(conn, package, version=None):
    """Subjects whose current resolved claim requires the package (and
    selects the version, if given)."""
    if version is None:
        cond, arg = "cv.value->'deps' ? %s", package
    else:
        cond, arg = "cv.value->'deps' @> %s::jsonb", json.dumps({package: {"version": version}})
    with conn.cursor() as cur:
        cur.execute(f"""select c.subject from claims c join claim_versions cv on cv.claim_id = c.id
                         where c.term_id = 'pkg.resolved' and cv.status in {CURRENT} and {cond}""", (arg,))
        return [r[0] for r in cur.fetchall()]


def resolved_closure(conn, subject):
    """{node: {"id", "deps": [node]}} for everything reachable from subject
    over current resolved claims (one recursive query, index lookups per
    node)."""
    with conn.cursor() as cur:
        cur.execute(f"""
            with recursive walk(subject, cv_id, value) as (
                select c.subject, cv.id, cv.value
                  from claims c
                  join claim_versions cv on cv.claim_id = c.id and cv.status in {CURRENT}
                 where c.term_id = 'pkg.resolved' and c.subject = %s
                union
                select c.subject, cv.id, cv.value
                  from walk w
                  cross join lateral jsonb_each(w.value->'deps') d
                  join claims c on c.term_id = 'pkg.resolved'
                                and c.subject = d.key || '@' || (d.value->>'version')
                  join claim_versions cv on cv.claim_id = c.id and cv.status in {CURRENT}
                 where d.value->>'version' is not null)
            -- carries the claim along: a final join to claims would be
            -- planned for the CTE's misestimate (hash join over all claims)
            select subject, cv_id::text, value from walk""", (subject,))
        out = {}
        for s, cvid, value in cur.fetchall():
            out[s] = {"id": cvid, "deps": [node(d, x["version"]) for d, x in sorted(value["deps"].items())
                                          if x["version"] is not None]}
        return out


def affected_claims(conn, subjects):
    with conn.cursor() as cur:
        cur.execute(f"""select c.subject, cv.id::text, c.conditions->>'vuln', cv.value->>'severity'
                          from claims c join claim_versions cv on cv.claim_id = c.id
                         where c.term_id = 'pkg.affected' and c.subject = any(%s)
                           and cv.status in {CURRENT}""", (list(subjects),))
        out = {}
        for s, cvid, vuln, sev in cur.fetchall():
            out.setdefault(s, []).append({"id": cvid, "vuln": vuln, "severity": sev})
        for v in out.values():
            v.sort(key=lambda a: a["vuln"])
        return out


# ---------------------------------------------------------------------------
# Derivers
# ---------------------------------------------------------------------------

class Affected(Deriver):
    name, version = "affected", "1"
    reads_provenance = True  # lineages decide primary and contested (ADR-0014)
    subscriptions = [("observation", "vuln.advisory"), ("observation", "pkg.release")]

    def targets(self, conn, event_kind, ref_id):
        term, payload, prev = _observation(conn, ref_id)
        if term == "pkg.release":
            groups = sorted(set(alias_groups(advisories_for(conn, payload["package"])).values()))
            return [target("pkg.affected", payload["entity"], {"vuln": g}) for g in groups]
        # An advisory change can merge or split alias groups. Every old or
        # new label is an id of the changed record or of a component it is
        # linked to now. Of these candidates only current labels and labels
        # with a current claim can change a claim.
        packages, touched = set(), set()
        for p in (payload, prev):
            if p:
                packages.update(p.get("packages", []))
                if p.get("record"):
                    touched.update(record_ids(p["record"]))
        out = []
        for package in sorted(packages):
            advs = advisories_for(conn, package)
            groups = alias_groups(advs)
            linked = {groups[a["id"]] for a in advs if touched & set(record_ids(a["payload"]["record"]))}
            ids = {i for a in advs if groups[a["id"]] in linked for i in record_ids(a["payload"]["record"])}
            versions = sorted(known_versions(conn, package))
            relevant = set(groups.values()) | claimed_groups(conn, [node(package, v) for v in versions])
            candidates = sorted((touched | ids | linked) & relevant)
            for ver in versions:
                out += [target("pkg.affected", node(package, ver), {"vuln": g}) for g in candidates]
        return out

    def gather(self, conn, tgt):
        package, _ = split_node(tgt.subject)
        return release_obs(conn, tgt.subject), advisories_for(conn, package, tgt.conditions_dict["vuln"])

    def compute(self, tgt, data):
        return compute_affected(tgt, *data)


class Resolved(Deriver):
    name, version = "resolved", "1"
    subscriptions = [("observation", "pkg.release")]

    def targets(self, conn, event_kind, ref_id):
        _, payload, _ = _observation(conn, ref_id)
        subjects = {payload["entity"], *dependents(conn, payload["package"])}
        return [target("pkg.resolved", s) for s in sorted(subjects)]

    def gather(self, conn, tgt):
        rel = release_obs(conn, tgt.subject)
        if rel is None:
            return None, {}
        reqs = resolve.applicable_requirements(rel["payload"].get("requires_dist"))
        return rel, {dep: known_versions(conn, dep) for dep in reqs}

    def compute(self, tgt, data):
        return compute_resolved(tgt, *data)


class Vulnerable(Deriver):
    name, version = "vulnerable", "1"
    subscriptions = [("claim", "pkg.resolved"), ("claim", "pkg.affected"), ("claim", "pkg.vulnerable")]

    def targets(self, conn, event_kind, ref_id):
        term, subject, _, _ = _claim_of_version(conn, ref_id)
        if term == "pkg.vulnerable":
            return [target("pkg.vulnerable", s) for s in sorted(dependents(conn, *split_node(subject)))]
        return [target("pkg.vulnerable", subject)]

    def gather(self, conn, tgt):
        closure = resolved_closure(conn, tgt.subject)
        if tgt.subject not in closure:
            return {"resolved": {}, "affected": {}, "frontier": {}}
        edges = {n: c["deps"] for n, c in closure.items()}
        scc = strongly_connected_with(tgt.subject, edges)
        resolved = {n: closure[n] for n in scc}
        frontier = {}
        for d in sorted({d for n in scc for d in closure[n]["deps"] if d not in scc}):
            row = current_claim(conn, "pkg.vulnerable", d)
            if row is not None:
                frontier[d] = {"id": row[0], "vulns": row[1]["vulns"]}
        return {"resolved": resolved, "affected": affected_claims(conn, scc), "frontier": frontier}

    def compute(self, tgt, data):
        return compute_vulnerable(tgt, data)


class SafeUpgrade(Deriver):
    name, version = "safe_upgrade", "1"
    subscriptions = [("claim", "pkg.vulnerable")]

    def targets(self, conn, event_kind, ref_id):
        _, subject, _, _ = _claim_of_version(conn, ref_id)
        package, _ = split_node(subject)
        return [target("pkg.safe_upgrade", package)] if package in ROOTS else []

    def gather(self, conn, tgt):
        with conn.cursor() as cur:
            cur.execute(f"""select cv.id::text, c.subject, cv.value from claims c
                              join claim_versions cv on cv.claim_id = c.id
                             where c.term_id = 'pkg.vulnerable' and c.subject like %s
                               and cv.status in {CURRENT}""", (tgt.subject.replace("_", r"\_") + "@%",))
            return [{"id": i, "subject": s, "value": v} for i, s, v in cur.fetchall()
                    if split_node(s)[0] == tgt.subject]

    def compute(self, tgt, data):
        return compute_safe_upgrade(tgt, data)


ALL = [Affected(), Resolved(), Vulnerable(), SafeUpgrade()]
BY_NAME = {d.name: d for d in ALL}
BY_KEY = {(d.name, d.version): d for d in ALL}


def register(conn):
    """Register derivers and subscriptions (idempotent). Returns {name: id}."""
    ids = {}
    with conn.cursor() as cur:
        for d in ALL:
            cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref)
                           values (%s, %s, %s, %s, %s) on conflict (name, version) do nothing""",
                        (d.name, d.version, d.kind, d.reads_provenance,
                         f"testbed/security/derive.py:{type(d).__name__}"))
            cur.execute("select id from derivers where name = %s and version = %s", (d.name, d.version))
            ids[d.name] = cur.fetchone()[0]
            for on_event, term in d.subscriptions:
                cur.execute("""insert into subscriptions (deriver_id, on_event, term_id, include_subterms)
                               values (%s, %s, %s, false) on conflict do nothing""",
                            (ids[d.name], on_event, term))
    return ids
