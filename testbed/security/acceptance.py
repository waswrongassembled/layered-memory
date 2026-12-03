#!/usr/bin/env python3
"""Domain 2 acceptance (roadmap M7): retracting a vulnerability changes
exactly the claims above it, and nothing else.

On a copy of lm_security after the replay (database lm_sec_accept):
  1. pick the vulnerability group reached by the most pkg.vulnerable claims;
  2. snapshot all current claims;
  3. retract every current advisory of that group (one retraction
     observation each, superseding it) and run the worker until idle;
  4. expected changes: the group's pkg.affected claims disappear; exactly
     the pkg.vulnerable claims that contained the group change, and only
     by losing it (paths to other groups never run through a group);
     pkg.safe_upgrade may change only for packages with a changed version;
     nothing else changes;
  5. loss-free against the full recomputation.

Usage: python testbed/security/acceptance.py [--source lm_security] [--batch N]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import load  # noqa: E402
import recompute  # noqa: E402
from worker import Worker  # noqa: E402

COPY = "lm_sec_accept"


def snapshot(cur):
    cur.execute("""select c.term_id, c.subject, c.conditions::text, cv.value::text
                     from claims c join claim_versions cv on cv.claim_id = c.id
                    where cv.status in ('active','contested','stale')""")
    return {(t, s, c): v for t, s, c, v in cur.fetchall()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", default="lm_security")
    ap.add_argument("--batch", type=int, default=None)
    ap.add_argument("--group", default=None, help="vulnerability group (default: most reached)")
    args = ap.parse_args(argv)
    subprocess.run(["dropdb", "--if-exists", COPY], check=True)
    subprocess.run(["createdb", "-T", args.source, COPY], check=True)

    import psycopg
    from psycopg.types.json import Jsonb
    ok = True
    with psycopg.connect(f"dbname={COPY}") as conn, conn.cursor() as cur:
        derive.register(conn)
        group = args.group
        if group is None:
            cur.execute("""select v.key, count(*) from claims c join claim_versions cv on cv.claim_id = c.id
                             cross join lateral jsonb_object_keys(cv.value->'vulns') v(key)
                            where c.term_id = 'pkg.vulnerable' and cv.status in ('active','contested')
                            group by 1 order by 2 desc, 1 limit 1""")
            group = cur.fetchone()[0]
        before = snapshot(cur)
        reached = {s for (t, s, c), v in before.items()
                   if t == "pkg.vulnerable" and group in json.loads(v)["vulns"]}
        # every current advisory that belongs to the alias group in some package
        cur.execute("""select id, lineage_key, observed_at, payload from observations o
                        where term_id = 'vuln.advisory' and kind = 'source' and observation_is_current(o.id)""")
        rows = [{"id": str(i), "lineage_key": lk, "observed_at": at, "payload": p} for i, lk, at, p in cur.fetchall()]
        chosen = set()
        for package in {pk for r in rows for pk in r["payload"]["packages"]}:
            advs = [r for r in rows if package in r["payload"]["packages"]]
            chosen |= {i for i, g in derive.alias_groups(advs).items() if g == group}
        advisories = [(r["id"], r["lineage_key"], r["payload"]) for r in rows if r["id"] in chosen]
        for oid, lineage, payload in advisories:
            cur.execute("""insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key,
                                                     observed_at, recorded_by, supersedes_observation_id)
                           values (%s, %s, 'retraction', 'vuln.advisory', %s, '{}', %s, now(), %s, %s)""",
                        (str(uuid.uuid4()), derive.SCOPE_PUBLIC,
                         Jsonb({"entity": payload["entity"], "group": group, "packages": payload["packages"],
                                "reason": "acceptance test"}), lineage, load.ACTOR_IMPORT, oid))
        conn.commit()
        t0 = time.perf_counter()
        w = Worker(conn, "accept", derivers=derive, batch=args.batch)
        w.run_until_idle()
        ms = round((time.perf_counter() - t0) * 1000)
        after = snapshot(cur)
        conn.commit()

        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        by_term = {}
        for t, s, c in changed:
            by_term.setdefault(t, set()).add((s, c))
        affected_changed = by_term.pop("pkg.affected", set())
        vulnerable_changed = {s for s, _ in by_term.pop("pkg.vulnerable", set())}
        safe_changed = {s for s, _ in by_term.pop("pkg.safe_upgrade", set())}
        problems = []
        if any(json.loads(c).get("vuln") != group for _, c in affected_changed):
            problems.append("pkg.affected changed for another group")
        if any((("pkg.affected", s, c) in after) for s, c in affected_changed):
            problems.append("pkg.affected of the group still present")
        if vulnerable_changed != reached:
            problems.append(f"pkg.vulnerable changed {len(vulnerable_changed)} != reached {len(reached)}; "
                            f"extra {sorted(vulnerable_changed - reached)[:5]} "
                            f"missing {sorted(reached - vulnerable_changed)[:5]}")
        for s in reached:
            old = json.loads(before[("pkg.vulnerable", s, "{}")])["vulns"]
            new = json.loads(after[("pkg.vulnerable", s, "{}")])["vulns"]
            old.pop(group, None)
            if old != new:
                problems.append(f"{s}: more changed than the group")
                break
        packages = {derive.split_node(s)[0] for s in reached}
        if not safe_changed <= packages:
            problems.append(f"safe_upgrade changed outside: {sorted(safe_changed - packages)[:5]}")
        if by_term:
            problems.append(f"other terms changed: {sorted(by_term)}")
        loss_free, diffs, n = recompute.compare(conn)
        conn.commit()
        if not loss_free:
            problems.append(f"not loss-free: {n} differences, e.g. {diffs[:3]}")
        ok = not problems
        print(json.dumps({"group": group, "advisories_retracted": len(advisories),
                          "affected_removed": len(affected_changed), "vulnerable_reached": len(reached),
                          "vulnerable_changed": len(vulnerable_changed), "safe_upgrade_changed": len(safe_changed),
                          "ms": ms, "jobs": w.stats.get("jobs", 0), "computed": w.stats.get("computed", 0),
                          "loss_free": loss_free, "problems": problems, "ok": ok}, indent=1))
    subprocess.run(["dropdb", COPY], check=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
