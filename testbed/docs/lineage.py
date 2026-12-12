"""Prototype (ADR-0033): stable document IDs in an append-only lineage table.

The grouping claim (derive.py) anchors document IDs on regions, so that it
stays a pure function of L0. A stable ID has to survive a regrouping (a
deleted first page, a split, a merge, a late page) and therefore depends on
the previous grouping, i.e. on history. This module keeps that history in
doc_lineage (lineage.sql), next to the claims, not inside them:

  - catch_up() processes every active doc.grouping version that has no run
    yet, compares it with the live documents of its subject and appends one
    row per changed document: new, kept (regions changed), split (a new
    stable ID for a part of an old document), merged, retired or revived.
  - A document that comes back with exactly the regions a merged or retired
    document last had gets that ID back (revived), so undoing a merge or a
    hide restores the IDs.
  - Unchanged documents write nothing; doc_lineage_runs records that the
    version was processed.
  - New stable IDs are uuid5 of (subject, grouping version, anchor):
    deterministic for a given history, opaque, and they do not repeat the
    region ID of a page that may be erased later.

Intermediate grouping versions that were superseded before catch_up() ran
are skipped; the overlap rule then compares the last processed state with
the current one.

  python testbed/docs/lineage.py --db dbname=lm_docs_smoke
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))



def _derive():
    # own module name: other domains also have a module called derive
    if "docs_derive" not in sys.modules:
        import importlib.util
        spec = importlib.util.spec_from_file_location("docs_derive", HERE / "derive.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["docs_derive"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["docs_derive"]


match_overlap = _derive().match_overlap

NS = uuid.UUID("a3e3c0c4-5d0e-4b8e-8f8e-6d6f63c1a7a1")


def mint(subject, grouping_version_id, anchor):
    return uuid.uuid5(NS, f"{subject}|{grouping_version_id}|{anchor}")


def next_lineage(current, documents, new_id, dormant=None):
    """current: {stable id: [regions]} live documents before this grouping;
    documents: the grouping's documents ({"id": anchor id, "regions"});
    new_id(anchor id) -> stable ID for a document without a predecessor;
    dormant: {stable id: [regions]} merged or retired documents with the
    regions they had last.
    -> (rows, ids): rows to append, ids {anchor id: stable id} for all documents"""
    kept, overlaps = match_overlap(current, {d["id"]: d["regions"] for d in documents})
    revive = {}
    for sid, regs in sorted((dormant or {}).items(), key=lambda x: str(x[0])):
        revive.setdefault(tuple(regs), sid)
    rows, ids = [], {}
    for d in documents:
        frm = sorted(overlaps.get(d["id"], {}), key=str)
        if d["id"] in kept:
            sid = kept[d["id"]]
            ids[d["id"]] = sid
            if list(current[sid]) != list(d["regions"]):
                rows.append({"stable_id": sid, "event": "kept", "from_ids": frm, "into_ids": [],
                             "regions": list(d["regions"])})
            continue
        sid = revive.pop(tuple(d["regions"]), None)
        event = "revived" if sid else "split" if frm else "new"
        sid = sid or new_id(d["id"])
        ids[d["id"]] = sid
        rows.append({"stable_id": sid, "event": event, "from_ids": frm, "into_ids": [],
                     "regions": list(d["regions"])})
    owner = {r: ids[d["id"]] for d in documents for r in d["regions"]}
    for sid in sorted(set(current) - set(kept.values()), key=str):
        into = sorted({owner[r] for r in current[sid] if r in owner}, key=str)
        rows.append({"stable_id": sid, "event": "merged" if into else "retired", "from_ids": [],
                     "into_ids": into, "regions": []})
    return rows, ids


def live(conn, scope, subject):
    with conn.cursor() as cur:
        cur.execute("""select stable_id, regions from doc_lineage_current
                        where scope_id = %s and subject = %s""", (scope, subject))
        return {sid: regions for sid, regions in cur.fetchall()}


def dormant(conn, scope, subject):
    """Merged or retired IDs of a subject with the regions they had last."""
    with conn.cursor() as cur:
        cur.execute("""with last as (select distinct on (stable_id) stable_id, event from doc_lineage
                                      where scope_id = %s and subject = %s order by stable_id, id desc)
                       select distinct on (l.stable_id) l.stable_id, l.regions
                         from doc_lineage l join last on last.stable_id = l.stable_id
                        where l.scope_id = %s and l.subject = %s and last.event in ('merged', 'retired')
                          and l.regions <> '{}'
                        order by l.stable_id, l.id desc""", (scope, subject, scope, subject))
        return {sid: regions for sid, regions in cur.fetchall()}


def pending(conn):
    with conn.cursor() as cur:
        cur.execute("""select c.scope_id, c.subject, cv.id, cv.value
                         from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'doc.grouping' and cv.status = 'active'
                          and not exists (select 1 from doc_lineage_runs r where r.grouping_version_id = cv.id)
                        order by cv.recorded_at, cv.id""")
        return cur.fetchall()


def catch_up(conn):
    """Process all pending grouping versions; one transaction per version.
    -> {"versions": n, "rows": n}"""
    stats = {"versions": 0, "rows": 0}
    for scope, subject, version, value in pending(conn):
        rows, _ = next_lineage(live(conn, scope, subject), value["documents"],
                               lambda anchor: mint(subject, version, anchor), dormant(conn, scope, subject))
        with conn.transaction(), conn.cursor() as cur:
            cur.executemany("""insert into doc_lineage (scope_id, subject, grouping_version_id, stable_id, event,
                                                        from_ids, into_ids, regions)
                               values (%s, %s, %s, %s, %s, %s, %s, %s)""",
                            [(scope, subject, version, r["stable_id"], r["event"], r["from_ids"], r["into_ids"],
                              r["regions"]) for r in rows])
            cur.execute("""insert into doc_lineage_runs (grouping_version_id, scope_id, subject, changed)
                           values (%s, %s, %s, %s)""", (version, scope, subject, len(rows)))
        stats["versions"] += 1
        stats["rows"] += len(rows)
    return stats


def ids_for(conn, scope, subject, documents):
    """Stable ID of each document of the current grouping: {anchor id: stable id}."""
    by_regions = {tuple(r): sid for sid, r in live(conn, scope, subject).items()}
    return {d["id"]: by_regions.get(tuple(d["regions"])) for d in documents}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_docs_smoke"))
    args = ap.parse_args(argv)
    import psycopg
    with psycopg.connect(args.db, autocommit=True) as conn:
        print(json.dumps(catch_up(conn)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
