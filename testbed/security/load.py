#!/usr/bin/env python3
"""Domain 2: releases.jsonl + advisories.jsonl -> L0 observations (ADR-0023).

One release = one `pkg.release` observation (observed at upload time).
One advisory version = one `vuln.advisory` observation (observed at commit
time) superseding the previous version of the same advisory in the same
database; a deleted file or a withdrawn state is a `retraction`.
IDs are deterministic (uuid5), so reruns and reference databases agree.

Usage:
  python testbed/security/load.py [--db dbname=lm_security] [--until ISO] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import fetch  # noqa: E402
import load_l0  # noqa: E402  (generic INSERT)

ACTOR_IMPORT = "00000000-0000-0000-0001-000000000011"
NS = uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0002")


def obs_id(*parts):
    return str(uuid.uuid5(NS, "|".join(parts)))


def release_observation(row):
    entity = derive.node(row["package"], row["version"])
    return {"id": obs_id("release", entity), "scope_id": derive.SCOPE_PUBLIC, "kind": "source",
            "term_id": "pkg.release",
            "payload": {"entity": entity, "package": row["package"], "version": row["version"],
                        "requires_dist": row["requires_dist"], "requires_python": row["requires_python"]},
            "conditions": {}, "lineage_key": "pypi", "observed_at": row["uploaded"],
            "recorded_by": ACTOR_IMPORT, "supersedes_observation_id": None}


def advisory_observations(rows):
    """Advisory rows (oldest first per advisory) -> observations with
    supersede chains; withdrawn/deleted -> retraction."""
    last = {}  # (source, advisory) -> (obs id, payload)
    for i, row in enumerate(rows):
        key = (row["source"], row["advisory"])
        prev = last.get(key)
        rec = row["record"]
        oid = obs_id("advisory", row["source"], row["advisory"], row["committed_at"], str(i))
        base = {"id": oid, "scope_id": derive.SCOPE_PUBLIC, "term_id": "vuln.advisory", "conditions": {},
                "lineage_key": row["lineage"], "observed_at": row["committed_at"],
                "recorded_by": ACTOR_IMPORT, "supersedes_observation_id": prev[0] if prev else None}
        if rec is None or rec.get("withdrawn"):
            if prev is None:
                continue  # never seen as valid: nothing to retract
            reason = "deleted" if rec is None else "withdrawn"
            payload = {"entity": row["advisory"], "group": prev[1]["group"],
                       "packages": prev[1]["packages"], "reason": reason}
            last.pop(key)
            yield dict(base, kind="retraction", payload=payload)
            continue
        payload = {"entity": row["advisory"], "record": rec, "group": derive.group_of(rec),
                   "packages": sorted({a["package"] for a in rec["affected"]})}
        if prev and prev[1]["record"] == rec:
            continue  # unchanged content (e.g. a bulk sync commit): no new observation
        last[key] = (oid, payload)
        yield dict(base, kind="source", payload=payload)


def read_jsonl(path):
    with open(path) as fh:
        for line in fh:
            yield json.loads(line)


def stream():
    """All observations ordered by observed_at (ties: releases first, then id)."""
    d = fetch.data_dir() / "security"
    obs = [release_observation(r) for r in read_jsonl(d / "releases.jsonl")]
    obs += list(advisory_observations(read_jsonl(d / "advisories.jsonl")))
    obs.sort(key=lambda o: (o["observed_at"], o["term_id"] != "pkg.release", o["id"]))
    return obs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_security"))
    ap.add_argument("--until", default=None, help="only observations with observed_at < until (ISO, UTC)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    obs = [o for o in stream() if args.until is None or o["observed_at"] < args.until]
    counts = Counter((o["term_id"], o["kind"]) for o in obs)
    print(json.dumps({f"{t}/{k}": n for (t, k), n in sorted(counts.items())}))
    if args.dry_run:
        return 0
    import psycopg
    with psycopg.connect(args.db) as conn:
        n = load_l0.load(conn, obs)
        conn.commit()
    print(json.dumps({"inserted": n}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
