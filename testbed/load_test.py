#!/usr/bin/env python3
"""Load test of the MCP core (roadmap M10, ADR-0030).

N threads, each with its own token-authenticated session (two connections,
row-level security, read-set logging as in production), run a fixed mix of
reads for a fixed time:

  security  query_claims(pkg.vulnerable, random package version) and
            get_provenance of the result (database lm_sec_x100 = the
            100-fold domain 2 graph from E3, ADR-0025)
  pool      per request one of: query_claims(finding.target), query_claims
            (pkg.vulnerable), query_claims(place.population_density), recall
            with the benchmark questions of one MemDerive world, in its
            scope and with the adapter's parameters (lm_pool)

Reports per concurrency level: operations per second and latency p50 / p95 /
p99 per tool. Run without other load on the Postgres instance (CLAUDE.md).

Usage: python testbed/load_test.py --db dbname=lm_sec_x100 --workload security --concurrency 1 4 16 --seconds 30
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "memderive"))

import mcp_core  # noqa: E402

PUBLIC = "00000000-0000-0000-0000-000000000001"
ACTOR = "00000000-0000-0000-0010-0000000000c1"


def subjects(dsn, term, where="true", n=2000):
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(f"""select c.subject from claims c join claim_versions cv on cv.claim_id = c.id
                         where c.term_id = %s and cv.status = 'active' and {where}
                         order by md5(c.subject) limit %s""", (term, n))
        return [r[0] for r in cur.fetchall()]


def issue(dsn, scope, label):
    with psycopg.connect(dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("""insert into actors (id, kind, display_name) values (%s, 'service', 'load-test')
                       on conflict (id) do nothing""", (ACTOR,))
        cur.execute("select issue_access_token(%s, %s, %s, interval '2 hours')", (ACTOR, scope, label))
        return cur.fetchone()[0]


def revoke(dsn, label):
    with psycopg.connect(dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("update access_tokens set revoked_at = now() where label = %s and revoked_at is null", (label,))


def workload(name, dsn):
    if name == "security":
        vuln = subjects(dsn, "pkg.vulnerable")

        def op(s, rng):
            out = []
            t0 = time.perf_counter()
            rows = s.query_claims("pkg.vulnerable", rng.choice(vuln))
            out.append(("query_claims", time.perf_counter() - t0))
            if rows:
                t0 = time.perf_counter()
                s.get_provenance(rows[0]["version_id"])
                out.append(("get_provenance", time.perf_counter() - t0))
            return out
        return op, PUBLIC
    if name == "pool":
        import replay
        scope = replay.world_scope("tripops_w2")
        pools = {"finding.target": subjects(dsn, "finding.target"),
                 "pkg.vulnerable": subjects(dsn, "pkg.vulnerable"),
                 "place.population_density": subjects(dsn, "place.population_density")}
        import harness
        # the benchmark's own questions for this world (needs LM_DATA_DIR), as the adapter asks them
        texts = [q["question"] for q in harness.load_world("tripops_w2")["queries"]]

        def op(s, rng):
            kind = rng.choice(list(pools) + ["recall"])
            t0 = time.perf_counter()
            if kind == "recall":
                s.recall(rng.choice(texts), k_cards=5, k_observations=10, group_by="session", within="own",
                         terms=["md.state"])
            else:
                s.query_claims(kind, rng.choice(pools[kind]))
            return [(kind if kind == "recall" else f"query_claims:{kind}", time.perf_counter() - t0)]
        return op, scope
    raise ValueError(name)


def run_level(dsn, op, token, n, seconds, seed):
    lat = defaultdict(list)
    lock = threading.Lock()
    errors = []
    stop = time.monotonic() + seconds

    def worker(i):
        s = mcp_core.Session.from_token(dsn, token)
        rng = random.Random(seed * 1000 + i)
        local = defaultdict(list)
        try:
            while time.monotonic() < stop:
                for tool, dt in op(s, rng):
                    local[tool].append(dt)
        except Exception as exc:  # noqa: BLE001 – reported, fails the level
            errors.append(repr(exc)[:200])
        finally:
            s.close()
            with lock:
                for k, v in local.items():
                    lat[k] += v

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    t0 = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.monotonic() - t0

    def pct(v, p):
        return round(statistics.quantiles(v, n=100)[p - 1] * 1000, 2) if len(v) >= 100 else round(max(v) * 1000, 2)

    tools = {k: {"n": len(v), "p50_ms": round(statistics.median(v) * 1000, 2), "p95_ms": pct(v, 95),
                 "p99_ms": pct(v, 99)} for k, v in sorted(lat.items())}
    total = sum(len(v) for v in lat.values())
    return {"concurrency": n, "seconds": round(wall, 1), "ops": total, "ops_per_s": round(total / wall, 1),
            "errors": errors, "tools": tools}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--workload", choices=["security", "pool"], required=True)
    ap.add_argument("--concurrency", type=int, nargs="+", default=[1, 4, 16])
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--seed", type=int, default=20261208)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    op, scope = workload(args.workload, args.db)
    label = f"load test {args.workload} {time.time():.0f}"
    token = issue(args.db, scope, label)
    try:
        with psycopg.connect(args.db) as conn, conn.cursor() as cur:
            cur.execute("""select (select count(*) from observations), (select count(*) from claim_versions),
                                  (select count(*) from claim_inputs), pg_database_size(current_database())""")
            obs, versions, edges, size = cur.fetchone()
        levels = []
        for n in args.concurrency:
            levels.append(run_level(args.db, op, token, n, args.seconds, args.seed))
            print(json.dumps(levels[-1]), flush=True)
    finally:
        revoke(args.db, label)
    out = {"db": args.db.split("=")[-1], "workload": args.workload, "observations": obs, "claim_versions": versions,
           "edges": edges, "db_bytes": size, "levels": levels}
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    return 0 if all(not lv["errors"] for lv in levels) else 1


if __name__ == "__main__":
    raise SystemExit(main())
