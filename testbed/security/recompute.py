"""Domain 2: full recomputation from L0, without jobs or cascade.

Oracle for the loss-free check, like testbed/reference.py for domain 1:
reads only current observations and computes every claim with the same
pure functions from derive.py, `pkg.vulnerable` bottom-up over the
strongly connected components of the resolved dependency graph.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive as sd  # noqa: E402
import reference as ref1  # noqa: E402  (key, canonical, incremental_state)
import resolve  # noqa: E402

key, canonical = ref1.key, ref1.canonical


def status_of(result):
    return ref1.status_of(result)


def load_current(conn):
    with conn.cursor() as cur:
        cur.execute("""select id::text, term_id, lineage_key, observed_at, payload from observations o
                        where kind = 'source' and term_id in ('pkg.release','vuln.advisory')
                          and observation_is_current(o.id)""")
        rows = cur.fetchall()
    releases, advisories = {}, defaultdict(list)
    for oid, term, lineage, at, payload in rows:
        o = {"id": oid, "lineage_key": lineage, "observed_at": at.isoformat(), "payload": payload}
        if term == "pkg.release":
            releases[payload["entity"]] = o
        else:
            for p in payload["packages"]:
                advisories[p].append(o)
    return releases, advisories


def tarjan(nodes, edges):
    """Strongly connected components in reverse topological order
    (dependencies before dependents), iterative."""
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(edges.get(root, ())))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on.add(root)
        while work:
            v, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter
                    counter += 1
                    stack.append(w)
                    on.add(w)
                    work.append((w, iter(edges.get(w, ()))))
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on.discard(w)
                        comp.append(w)
                        if w == v:
                            break
                    out.append(comp)
    return out


def compute_all(conn):
    """-> {(term, subject, conditions_json): (value_json, status)}"""
    releases, advisories = load_current(conn)
    known = defaultdict(dict)
    for n, o in releases.items():
        known[o["payload"]["package"]][o["payload"]["version"]] = {
            "id": o["id"], "requires_python": o["payload"].get("requires_python")}
    out = {}

    def put(tgt, r):
        if r is not None:
            out[key(tgt.term, tgt.subject, tgt.conditions_dict)] = (canonical(r.value), status_of(r))
        return r

    # L1 affected
    affected = defaultdict(list)
    for package, advs in advisories.items():
        groups, label = defaultdict(list), sd.alias_groups(advs)
        for a in advs:
            groups[label[a["id"]]].append(a)
        for ver in known.get(package, {}):
            n = sd.node(package, ver)
            for g, members in groups.items():
                t = sd.target("pkg.affected", n, {"vuln": g})
                r = put(t, sd.compute_affected(t, releases[n], members))
                if r is not None:
                    affected[n].append({"id": f"aff|{n}|{g}", "vuln": g, "severity": r.value["severity"]})
    for v in affected.values():
        v.sort(key=lambda a: a["vuln"])

    # L1 resolved
    resolved = {}
    for n, o in releases.items():
        t = sd.target("pkg.resolved", n)
        reqs = resolve.applicable_requirements(o["payload"].get("requires_dist"))
        r = put(t, sd.compute_resolved(t, o, {d: known.get(d, {}) for d in reqs}))
        resolved[n] = {"id": f"res|{n}", "deps": [sd.node(d, x["version"]) for d, x in sorted(r.value["deps"].items())
                                                 if x["version"] is not None]}

    # L2+ vulnerable, SCCs bottom-up
    edges = {n: c["deps"] for n, c in resolved.items()}
    vulnerable = {}
    for comp in tarjan(sorted(resolved), edges):
        scc = set(comp)
        for n in sorted(comp):
            frontier = {d: vulnerable[d] for m in scc for d in resolved[m]["deps"]
                        if d not in scc and d in vulnerable}
            data = {"resolved": {m: resolved[m] for m in scc},
                    "affected": {m: affected[m] for m in scc if m in affected}, "frontier": frontier}
            t = sd.target("pkg.vulnerable", n)
            r = put(t, sd.compute_vulnerable(t, data))
            vulnerable[n] = {"id": f"vul|{n}", "vulns": r.value["vulns"]}

    # L3 safe upgrade (roots)
    by_package = defaultdict(list)
    for n, v in vulnerable.items():
        by_package[sd.split_node(n)[0]].append({"id": v["id"], "subject": n, "value": {"vulns": v["vulns"]}})
    for package in sorted(sd.ROOTS & set(by_package)):
        t = sd.target("pkg.safe_upgrade", package)
        put(t, sd.compute_safe_upgrade(t, by_package[package]))
    return out


TERMS = ("pkg.%", "vuln.%")  # own terms only: other domains may share the database (ADR-0030)


def compare(conn):
    """-> (ok, up to 20 differences as text, number of differences)"""
    ref, inc = compute_all(conn), ref1.incremental_state(conn, TERMS)
    diffs = [f"{k}: incremental={inc.get(k)} recomputed={ref.get(k)}"
             for k in sorted(set(ref) | set(inc)) if ref.get(k) != inc.get(k)]
    return not diffs, diffs[:20], len(diffs)
