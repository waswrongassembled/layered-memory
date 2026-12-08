#!/usr/bin/env python3
"""Advisory sync (roadmap M11, ADR-0031): OSV exports and FriendsOfPHP -> dep.advisory in public.

All advisories of the supported ecosystems are loaded, including the npm
malware entries (~242,000 records). The selection must not depend on
lockfiles: advisories live in public, so a selection by the packages of
private projects would tell every reader of public which packages some
project uses – a malware entry would reveal a compromised project (security
review of M11, decided 2026-12-08). Each run compares the export with the
current observations:

  new record             -> source observation
  changed record         -> source observation superseding the previous one
  withdrawn record       -> retraction superseding the previous one
  record gone from export-> retraction (reason "removed")

A record counts as changed if its reduced form differs (derive.reduce_record).
observed_at is the record's `modified` time (retractions: the sync time).
IDs are deterministic, so a rerun inserts nothing. Runs offline on the
local exports (osv.py fetches them).

Usage: python testbed/deps/advisories.py [--db dbname=lm_deps] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import load_l0  # noqa: E402
import osv  # noqa: E402

ACTOR = "00000000-0000-0000-0001-000000000021"
NS = uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0004")


def current_advisories(conn):
    with conn.cursor() as cur:
        cur.execute("""select payload->>'entity', id::text, payload from observations o
                        where term_id = 'dep.advisory' and kind = 'source' and observation_is_current(o.id)""")
        return {e: (i, p) for e, i, p in cur.fetchall()}


def plan(records, current, now):
    """Observations to insert for one sync. records: reduced OSV records of
    all supported ecosystems (the complete exports)."""
    out, stats, seen = [], Counter(), set()
    for rec in records:
        if rec["id"] in seen:  # records about both ecosystems are in both exports
            continue
        packages = derive.advisory_packages(rec)
        seen.add(rec["id"])
        prev = current.get(rec["id"])
        base = {"scope_id": derive.SCOPE_PUBLIC, "term_id": "dep.advisory", "conditions": {},
                "lineage_key": derive.lineage_of(rec["id"]), "recorded_by": ACTOR,
                "supersedes_observation_id": prev[0] if prev else None}
        if rec.get("withdrawn"):
            if prev is None:
                continue
            out.append(dict(base, id=str(uuid.uuid5(NS, f"withdrawn|{rec['id']}|{rec['modified']}")),
                            kind="retraction", observed_at=rec["withdrawn"],
                            payload={"entity": rec["id"], "packages": prev[1]["packages"], "reason": "withdrawn"}))
            stats["withdrawn"] += 1
            continue
        if prev is not None and prev[1]["record"] == rec:
            continue
        out.append(dict(base, id=str(uuid.uuid5(NS, f"advisory|{rec['id']}|{rec['modified']}|{len(json.dumps(rec))}")),
                        kind="source", observed_at=rec["modified"],
                        payload={"entity": rec["id"], "packages": packages, "record": rec}))
        stats["changed" if prev else "new"] += 1
    for entity, (oid, payload) in sorted(current.items()):
        if entity not in seen:
            out.append({"id": str(uuid.uuid5(NS, f"removed|{entity}|{oid}")), "scope_id": derive.SCOPE_PUBLIC,
                        "term_id": "dep.advisory", "conditions": {}, "kind": "retraction",
                        "lineage_key": derive.lineage_of(entity), "recorded_by": ACTOR, "observed_at": now,
                        "supersedes_observation_id": oid,
                        "payload": {"entity": entity, "packages": payload["packages"], "reason": "removed"}})
            stats["removed"] += 1
    return out, stats


def export_records():
    """OSV exports (Packagist, npm) and FriendsOfPHP, reduced."""
    import friendsofphp
    for eco in derive.ECOSYSTEMS:
        for raw in osv.records(eco):
            rec = derive.reduce_record(raw)
            if rec is not None:
                yield rec
    for raw in friendsofphp.records():
        rec = derive.reduce_record(raw)
        if rec is not None:
            yield rec


def sync(conn, records=None, now=None):
    now = now or datetime.now(timezone.utc).isoformat()
    obs, stats = plan(export_records() if records is None else records, current_advisories(conn), now)
    stats["inserted"] = load_l0.load(conn, obs)
    return dict(stats)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_deps"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    import psycopg
    with psycopg.connect(args.db) as conn:
        if args.dry_run:
            obs, stats = plan(export_records(), current_advisories(conn), datetime.now(timezone.utc).isoformat())
            print(json.dumps(dict(stats)))
            return 0
        print(json.dumps(sync(conn)))
        conn.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
