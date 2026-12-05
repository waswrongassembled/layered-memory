#!/usr/bin/env python3
"""Domain 2 bottleneck measurement (roadmap M7, testbed-plan "Bottleneck
measurement"): run time of the recursive core functions against graph size.

On a database after a replay:
  - graph size: observations, claim versions, edges (claim_inputs), jobs;
  - provenance(): for a seeded sample of current pkg.vulnerable and
    pkg.safe_upgrade versions (the deepest claims), time and rows;
  - invalidate_dependents(): for a seeded sample of current release
    observations, time and number of invalidated claims; each call runs
    in its own transaction that is rolled back, so the database stays
    unchanged.

Prints one JSON object; --out appends it to a JSONL file.

Usage: python testbed/security/bench.py --db dbname=lm_sec_x10 --label x10 [--n 200] [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import statistics
import time

import psycopg


def pct(values, p):
    values = sorted(values)
    return values[min(len(values) - 1, int(p * len(values)))] if values else None


def summary(ms, rows):
    return {"n": len(ms), "median_ms": round(statistics.median(ms), 3) if ms else None,
            "p95_ms": round(pct(ms, 0.95), 3) if ms else None, "max_ms": round(max(ms), 3) if ms else None,
            "median_rows": statistics.median(rows) if rows else None, "max_rows": max(rows) if rows else None}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    out = {"label": args.label}
    with psycopg.connect(args.db) as conn, conn.cursor() as cur:
        cur.execute("select setseed(0.42)")
        for name, sql in [("observations", "select count(*) from observations"),
                          ("claim_versions", "select count(*) from claim_versions"),
                          ("claims_current", """select count(*) from claim_versions
                                                 where status in ('active','contested','stale')"""),
                          ("edges", "select count(*) from claim_inputs"),
                          ("jobs", "select count(*) from jobs")]:
            cur.execute(sql)
            out[name] = cur.fetchone()[0]
        cur.execute("""select cv.id from claim_versions cv join claims c on c.id = cv.claim_id
                        where c.term_id in ('pkg.vulnerable','pkg.safe_upgrade')
                          and cv.status in ('active','contested') order by random() limit %s""", (args.n,))
        sample = [r[0] for r in cur.fetchall()]
        ms, rows = [], []
        for cv in sample:
            t = time.perf_counter()
            cur.execute("select count(*) from provenance(%s)", (cv,))
            rows.append(cur.fetchone()[0])
            ms.append((time.perf_counter() - t) * 1000)
        out["provenance"] = summary(ms, rows)
        cur.execute("""select o.id from observations o where term_id = 'pkg.release' and kind = 'source'
                          and observation_is_current(o.id) order by random() limit %s""", (args.n,))
        sample = [r[0] for r in cur.fetchall()]
        conn.commit()
        ms, rows = [], []
        for oid in sample:
            t = time.perf_counter()
            cur.execute("select invalidate_dependents(p_observation_id => %s)", (oid,))
            rows.append(cur.fetchone()[0])
            ms.append((time.perf_counter() - t) * 1000)
            conn.rollback()
        out["invalidate_dependents"] = summary(ms, rows)
    line = json.dumps(out)
    print(line)
    if args.out:
        with open(args.out, "a") as fh:
            fh.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
