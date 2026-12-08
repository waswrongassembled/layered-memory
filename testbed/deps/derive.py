"""Domain 4 (roadmap M11, ADR-0031): which project is exposed to which
advisory, through which locked package version.

  dep.exposure  subject = lockfile entity (<project>/<path>), in the
                project's scope. Value: locked packages, the advisories
                reaching them (grouped by aliases, with severity, lineages
                and the matching package versions) and the advisories that
                could not be evaluated (a version or bound without order).

Recomputed when the lockfile changes (a new commit) or when an advisory of
one of its packages changes. Advisories live in public, lockfiles in
project scopes: the advisory subscription fans out into descendant scopes
(schema/030), and each job finds its lockfiles under its own scope.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import versions  # noqa: E402
from derivers import SCOPE_PUBLIC, Deriver, Result, obs_input, target  # noqa: E402,F401

ECOSYSTEMS = ("Packagist", "npm")
SEVERITY_ORDER = {"UNKNOWN": 0, "LOW": 1, "MODERATE": 2, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
LINEAGES = {"GHSA": "ghsa", "DRUPAL": "drupal", "MAL": "ossf-malicious-packages", "FRIENDSOFPHP": "friendsofphp"}


def package_key(ecosystem, name):
    return f"{ecosystem}:{name.lower() if ecosystem == 'Packagist' else name}"


def lineage_of(advisory_id):
    prefix = advisory_id.split("-", 1)[0]
    return LINEAGES.get(prefix, prefix.lower())


def reduce_record(rec):
    """OSV record -> stored form: ids, dates, summary, severity and the
    Packagist/npm entries of `affected`. Details, references and credits
    (names of people) are dropped. None if no supported package."""
    affected = [{"ecosystem": a["package"]["ecosystem"], "name": a["package"]["name"],
                 "ranges": [r for r in a.get("ranges", []) if r.get("type") in ("ECOSYSTEM", "SEMVER", "COMPOSER")],
                 "versions": a.get("versions", [])}
                for a in rec.get("affected", []) if a.get("package", {}).get("ecosystem") in ECOSYSTEMS]
    if not affected:
        return None
    severity = ((rec.get("database_specific") or {}).get("severity") or "UNKNOWN").upper()
    return {"id": rec["id"], "aliases": sorted(rec.get("aliases", [])), "summary": rec.get("summary"),
            "published": rec.get("published"), "modified": rec["modified"], "withdrawn": rec.get("withdrawn"),
            "severity": severity if severity in SEVERITY_ORDER else "UNKNOWN",
            "malicious": rec["id"].startswith("MAL-"), "affected": affected}


def advisory_packages(record):
    return sorted({package_key(a["ecosystem"], a["name"]) for a in record["affected"]})


def verdict(ecosystem, version, affected_entry):
    """True / False / None (cannot be evaluated) for one locked version."""
    for v in affected_entry.get("versions", []):
        if v == version or versions.compare(ecosystem, v, version) == 0:
            return True
    return versions.in_ranges(ecosystem, version, affected_entry.get("ranges", []))


# ---------------------------------------------------------------------------
# lockfiles (lockfiles.py from git, record_observation over MCP)
# ---------------------------------------------------------------------------

LOCKFILES = {"composer.lock": "Packagist", "package-lock.json": "npm"}
MAX_LOCKFILE_BYTES = 20_000_000


def parse_composer(text):
    data = json.loads(text)
    out = set()
    for section, dev in (("packages", False), ("packages-dev", True)):
        for p in data.get(section) or []:
            out.add((p["name"].lower(), str(p["version"]), dev))
    return out


def parse_npm(text):
    data = json.loads(text)
    out = set()
    if data.get("packages"):  # lockfileVersion 2 and 3
        for path, p in data["packages"].items():
            if not path or p.get("link") or "version" not in p or "node_modules/" not in path:
                continue
            out.add((path.rsplit("node_modules/", 1)[1], str(p["version"]), bool(p.get("dev"))))
        return out

    def walk(deps):  # lockfileVersion 1
        for name, p in (deps or {}).items():
            if "version" in p and not str(p["version"]).startswith(("file:", "link:")):
                out.add((name, str(p["version"]), bool(p.get("dev"))))
            walk(p.get("dependencies"))
    walk(data.get("dependencies"))
    return out


def lockfile_payload(key, path, ecosystem, commit, text):
    entries = parse_composer(text) if ecosystem == "Packagist" else parse_npm(text)
    locked = [{"name": n, "version": v, "dev": d} for n, v, d in sorted(entries)]
    return {"entity": f"{key}/{path}", "project": key, "path": path, "ecosystem": ecosystem, "commit": commit,
            "packages": sorted({package_key(ecosystem, n) for n, _, _ in entries}), "locked": locked}



def ingest_lockfile(project, source, content, ref=None):
    """MCP record_observation for dep.lockfile: raw lockfile text -> payload.
    source = path of the lockfile in the repository, ref = commit."""
    name = source.rsplit("/", 1)[-1]
    if name not in LOCKFILES:
        raise ValueError(f"not a supported lockfile: {source} (composer.lock, package-lock.json)")
    if len(content.encode()) > MAX_LOCKFILE_BYTES:
        raise ValueError("lockfile too large")
    try:
        payload = lockfile_payload(project, source, LOCKFILES[name], ref, content)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"lockfile cannot be parsed: {exc}") from None
    return payload, f"repo:{project}"


# term -> ingest function for MCP record_observation (mcp_core, ADR-0031)
INGEST = {"dep.lockfile": ingest_lockfile}


# ---------------------------------------------------------------------------
# pure compute
# ---------------------------------------------------------------------------

def _label_rank(ident):
    """Group label: a CVE first, then a GHSA id, then any other id (stable: min)."""
    return (0 if ident.startswith("CVE-") else 1 if ident.startswith("GHSA-") else 2, ident)


def _groups(records):
    """Union of advisories that share an id or alias -> {advisory id: label}."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for r in records:
        ids = [r["id"]] + r.get("aliases", [])
        find(ids[0])
        for i in ids[1:]:
            a, b = find(ids[0]), find(i)
            if a != b:
                parent[max(a, b)] = min(a, b)
    members = defaultdict(set)
    for x in list(parent):
        members[find(x)].add(x)
    label = {root: min(ids, key=_label_rank) for root, ids in members.items()}
    return {r["id"]: label[find(r["id"])] for r in records}


def compute_exposure(tgt, lockfile, advisories):
    """lockfile: current dep.lockfile observation {"id","payload"} or None;
    advisories: current dep.advisory observations mentioning one of its
    packages, each {"id","lineage_key","payload"}."""
    if lockfile is None:
        return None
    p = lockfile["payload"]
    eco = p["ecosystem"]
    locked = defaultdict(list)
    for e in p["locked"]:
        locked[package_key(eco, e["name"])].append(e)
    hits = []  # (advisory observation, locked entry, verdict True/None)
    for a in advisories:
        for aff in a["payload"]["record"]["affected"]:
            if aff["ecosystem"] != eco:
                continue
            for e in locked.get(package_key(eco, aff["name"]), []):
                v = verdict(eco, e["version"], aff)
                if v is not False:
                    hits.append((a, e, v))
    label = _groups([a["payload"]["record"] for a, _, _ in hits])
    by_group = defaultdict(list)
    for a, e, v in hits:
        by_group[label[a["payload"]["record"]["id"]]].append((a, e, v))
    exposed, unevaluable = [], []
    for g, items in sorted(by_group.items()):
        recs = {a["payload"]["record"]["id"]: a["payload"]["record"] for a, _, _ in items}
        sure = [(a, e) for a, e, v in items if v is True]
        entry = {"vuln": g, "ids": sorted(recs),
                 "aliases": sorted({x for r in recs.values() for x in r.get("aliases", [])} - set(recs)),
                 "severity": max((r["severity"] for r in recs.values()), key=SEVERITY_ORDER.get),
                 "malicious": any(r["malicious"] for r in recs.values()),
                 "summary": next((r["summary"] for _, r in sorted(recs.items()) if r.get("summary")), None),
                 "lineages": len({a["lineage_key"] for a, _, _ in items}),
                 "packages": sorted({(e["name"], e["version"], bool(e.get("dev")))
                                     for _, e in (sure or [(a, e) for a, e, _ in items])})}
        entry["packages"] = [{"name": n, "version": v, "dev": d} for n, v, d in entry["packages"]]
        (exposed if sure else unevaluable).append(entry)
    worst = max((x["severity"] for x in exposed), key=SEVERITY_ORDER.get, default=None)
    inputs = [obs_input(lockfile["id"])] + [obs_input(i) for i in sorted({a["id"] for a, _, _ in hits})]
    return Result({"ecosystem": eco, "path": p["path"], "commit": p.get("commit"),
                   "locked_packages": len(p["locked"]), "exposed": exposed, "unevaluable": unevaluable,
                   "max_severity": worst,
                   "malicious": any(x["malicious"] for x in exposed)}, inputs)


# ---------------------------------------------------------------------------
# database access (the worker's reader connection: row-level security of the
# job's scope)
# ---------------------------------------------------------------------------

def _observation(conn, oid):
    with conn.cursor() as cur:
        cur.execute("""select o.term_id, o.payload, p.payload from observations o
                         left join observations p on p.id = o.supersedes_observation_id
                        where o.id = %s""", (oid,))
        return cur.fetchone()


# Lockfiles count only in the job's own scope, never in an ancestor: an org
# token must not be able to place a lockfile that a project's job would take
# for the project's own (security review of M11). Without app.scope (owner
# connection, e.g. the loss-free recomputation) entities are unique per scope.
OWN_SCOPE = ("(nullif(current_setting('app.scope', true), '') is null"
             " or o.scope_id = nullif(current_setting('app.scope', true), '')::uuid)")


def lockfiles_with(conn, packages):
    with conn.cursor() as cur:
        cur.execute("""select distinct payload->>'entity' from observations o
                        where term_id = 'dep.lockfile' and kind = 'source' and observation_is_current(o.id)
                          and {OWN_SCOPE} and payload->'packages' ?| %s""".format(OWN_SCOPE=OWN_SCOPE),
                    (list(packages),))
        return sorted(r[0] for r in cur.fetchall())


def current_lockfile(conn, entity):
    with conn.cursor() as cur:
        cur.execute("""select id::text, payload from observations o
                        where term_id = 'dep.lockfile' and kind = 'source' and payload->>'entity' = %s
                          and observation_is_current(o.id) and {OWN_SCOPE}
                        order by observed_at desc limit 1""".format(OWN_SCOPE=OWN_SCOPE), (entity,))
        r = cur.fetchone()
        return {"id": r[0], "payload": r[1]} if r else None


def advisories_for(conn, packages):
    with conn.cursor() as cur:
        cur.execute("""select id::text, lineage_key, payload from observations o
                        where term_id = 'dep.advisory' and kind = 'source' and observation_is_current(o.id)
                          and payload->'packages' ?| %s
                        order by payload->>'entity'""", (list(packages),))
        return [{"id": i, "lineage_key": lk, "payload": p} for i, lk, p in cur.fetchall()]


class Exposure(Deriver):
    name, version = "dep_exposure", "1"
    subscriptions = [("observation", "dep.lockfile"), ("observation", "dep.advisory")]
    fan_out = {("observation", "dep.advisory")}

    def targets(self, conn, event_kind, ref_id):
        row = _observation(conn, ref_id)
        if row is None:
            return []
        term, payload, prev = row
        if term == "dep.lockfile":
            return [target("dep.exposure", payload["entity"])]
        packages = set(payload.get("packages", [])) | set((prev or {}).get("packages", []))
        return [target("dep.exposure", e) for e in lockfiles_with(conn, packages)] if packages else []

    def gather(self, conn, tgt):
        lock = current_lockfile(conn, tgt.subject)
        if lock is None:
            return None, []
        return lock, advisories_for(conn, lock["payload"]["packages"])

    def compute(self, tgt, data):
        return compute_exposure(tgt, *data)


ALL = [Exposure()]
BY_NAME = {d.name: d for d in ALL}
BY_KEY = {(d.name, d.version): d for d in ALL}


def register(conn):
    """Register derivers and subscriptions (idempotent). Returns {name: id}."""
    ids = {}
    with conn.cursor() as cur:
        for d in ALL:
            cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref)
                           values (%s, %s, %s, %s, %s) on conflict (name, version) do nothing""",
                        (d.name, d.version, d.kind, d.reads_provenance, f"testbed/deps/derive.py:{type(d).__name__}"))
            cur.execute("select id from derivers where name = %s and version = %s", (d.name, d.version))
            ids[d.name] = cur.fetchone()[0]
            for on_event, term in d.subscriptions:
                fan = (on_event, term) in getattr(d, "fan_out", set())
                cur.execute("""insert into subscriptions (deriver_id, on_event, term_id, include_subterms, fan_out)
                               values (%s, %s, %s, false, %s) on conflict do nothing""",
                            (ids[d.name], on_event, term, fan))
                cur.execute("""update subscriptions set fan_out = %s
                                where deriver_id = %s and on_event = %s and term_id = %s""",
                            (fan, ids[d.name], on_event, term))
    return ids

