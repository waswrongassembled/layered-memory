#!/usr/bin/env python3
"""Domain 3: works.jsonl + retractions.jsonl -> L0 observations (ADR-0026).

One work = one `paper.work` observation at its publication date, lineage
`lab:<pseudonym of the last author>`. One Retraction Watch record of
nature "Retraction" = one `retraction` superseding the work at the
retraction date (not before the publication date). Expressions of concern
and corrections are not mapped. IDs are deterministic (uuid5).

Usage:
  python testbed/science/load.py [--db dbname=lm_science] [--until ISO] [--dry-run]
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

ACTOR_IMPORT = "00000000-0000-0000-0001-000000000012"
NS = uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0003")
WINDOW_START = "2010-01-01T00:00:00Z"
WINDOW_END = "2026-12-01T00:00:00Z"
WORK_FIELDS = ("doi", "title", "type", "abstract", "references", "first_author", "last_author", "authors")


def obs_id(*parts):
    return str(uuid.uuid5(NS, "|".join(parts)))


def at(day):
    return f"{day}T00:00:00Z"


def lineage(w):
    who = w.get("last_author") or w.get("first_author")
    return f"lab:{who}" if who else f"work:{w['id']}"


def work_observation(w):
    return {"id": obs_id("work", w["id"]), "scope_id": derive.SCOPE_PUBLIC, "kind": "source",
            "term_id": "paper.work", "payload": {"entity": w["id"], **{k: w.get(k) for k in WORK_FIELDS}},
            "conditions": {}, "lineage_key": lineage(w), "observed_at": at(w["publication_date"]),
            "recorded_by": ACTOR_IMPORT, "supersedes_observation_id": None}


def retraction_observations(works, rows):
    """First 'Retraction' record per work -> retraction observation."""
    by_id = {w["id"]: w for w in works}
    done = set()
    for r in sorted(rows, key=lambda r: (r["date"] or "9999", r["record_id"])):
        w = by_id.get(r["work"])
        if r["nature"] != "Retraction" or not r["date"] or w is None or w["id"] in done:
            continue
        done.add(w["id"])
        day = max(r["date"], w["publication_date"])
        yield {"id": obs_id("retraction", w["id"], r["record_id"]), "scope_id": derive.SCOPE_PUBLIC,
               "kind": "retraction", "term_id": "paper.work",
               "payload": {"entity": w["id"], "reasons": r["reasons"], "notice_doi": r["notice_doi"],
                           "record_id": r["record_id"], "retraction_date": r["date"]},
               "conditions": {}, "lineage_key": "retraction-watch", "observed_at": at(day),
               "recorded_by": ACTOR_IMPORT, "supersedes_observation_id": obs_id("work", w["id"])}


def read_jsonl(path):
    with open(path) as fh:
        return [json.loads(line) for line in fh]


def stream():
    """All observations ordered by observed_at (ties: works first, then id)."""
    d = fetch.data_dir() / "science"
    works = [w for w in read_jsonl(d / "works.jsonl") if w.get("publication_date")]
    obs = [work_observation(w) for w in works]
    obs += list(retraction_observations(works, read_jsonl(d / "retractions.jsonl")))
    obs.sort(key=lambda o: (o["observed_at"], o["kind"] != "source", o["id"]))
    return obs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_science"))
    ap.add_argument("--until", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    obs = [o for o in stream() if args.until is None or o["observed_at"] < args.until]
    print(json.dumps({f"{t}/{k}": n for (t, k), n in sorted(Counter((o["term_id"], o["kind"]) for o in obs).items())}))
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
