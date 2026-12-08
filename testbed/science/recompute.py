"""Domain 3: full recomputation from L0, without jobs or cascade.

Oracle for the loss-free check (as testbed/reference.py for domain 1):
reads only current observations and computes every claim with the same
pure functions from derive.py, layer by layer. Never calls the model: the
extraction cache must cover every current work with an abstract.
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

key, canonical = ref1.key, ref1.canonical


def load_current(conn):
    """{work id: observation} for current paper.work observations (source
    or retraction)."""
    with conn.cursor() as cur:
        cur.execute("""select id::text, kind, lineage_key, payload from observations o
                        where term_id = 'paper.work' and observation_is_current(o.id)""")
        return {p["entity"]: {"id": i, "kind": k, "lineage_key": lk, "payload": p}
                for i, k, lk, p in cur.fetchall()}


def compute_all(conn, extractions=None):
    """-> {(term, subject, conditions_json): (value_json, status)}"""
    ex = extractions or sd.Extractions(sd.EXTRACTIONS.extractor)
    ex.offline = True
    works = load_current(conn)
    out = {}

    def put(tgt, r):
        if r is not None:
            out[key(tgt.term, tgt.subject, tgt.conditions_dict)] = (canonical(r.value), ref1.status_of(r))
        return r

    claims, cites = {}, {}
    for wid, w in sorted(works.items()):
        if w["kind"] != "source":
            continue
        t = sd.target("paper.claim", wid)
        r = put(t, sd.compute_claim(t, w, ex.get(w["payload"])))
        if r is not None:
            claims[wid] = r.value
        refs = {x: {"id": works[x]["id"], "kind": works[x]["kind"]}
                for x in (w["payload"].get("references") or []) if x in works}
        t = sd.target("paper.cites", wid)
        r = put(t, sd.compute_cites(t, w, refs))
        if r is not None:
            cites[wid] = {"id": f"cites|{wid}", "value": r.value}

    papers = defaultdict(list)
    for wid, value in claims.items():
        for tg in value["targets"]:
            if tg["role"] in sd.ROLES:
                papers[tg["symbol"]].append({"id": f"claim|{wid}", "work": wid, "role": tg["role"],
                                             "lineage": works[wid]["lineage_key"],
                                             "authors": works[wid]["payload"].get("authors") or []})
    findings = {}
    for sym, ps in sorted(papers.items()):
        t = sd.target("finding.target", sym)
        r = put(t, sd.compute_finding(t, ps))
        if r is not None:
            findings[sym] = {"id": f"finding|{sym}", "value": r.value}

    for wid, c in sorted(cites.items()):
        symbols_of = {w: claims[w]["symbols"] if w in claims else [] for w in c["value"]["cites"]}
        used = {s: findings[s] for ss in symbols_of.values() for s in ss if s in findings}
        t = sd.target("paper.basis", wid)
        put(t, sd.compute_basis(t, c, symbols_of, used))
    return out


TERMS = ("paper.%", "finding.%")  # own terms only: other domains may share the database (ADR-0030)


def compare(conn):
    """-> (ok, up to 20 differences as text, number of differences)"""
    ref, inc = compute_all(conn), ref1.incremental_state(conn, TERMS)
    diffs = [f"{k}: incremental={inc.get(k)} recomputed={ref.get(k)}"
             for k in sorted(set(ref) | set(inc)) if ref.get(k) != inc.get(k)]
    return not diffs, diffs[:20], len(diffs)
