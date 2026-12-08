#!/usr/bin/env python3
"""One operating cycle of the dependency domain (roadmap M11, ADR-0031).

  1. sources    OSV exports (conditional GET) and FriendsOfPHP (git pull)
  2. lockfiles  new commits of the configured projects (projects.json)
  3. advisories sync of all records into public
  4. worker     until idle (batched)
  5. log        one JSON line per cycle in $LM_DATA_DIR/deps/cycles.jsonl:
                timings, counts, and per lockfile the advisory groups that
                appeared or disappeared, each with its latency: from the
                moment it became knowable (the later of the advisory's
                publication and the lockfile's commit) to the claim

Meant to run on a schedule (launchd, see testbed/deps/launchd.py). Needs
LM_CONTACT for the User-Agent; LM_OFFLINE=1 skips step 1.

Usage: python testbed/deps/cycle.py [--db dbname=lm_deps] [--config projects.json]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import advisories  # noqa: E402
import fetch  # noqa: E402
import friendsofphp  # noqa: E402
import lockfiles  # noqa: E402
import osv  # noqa: E402


def _ts(s):
    if not s:
        return None
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def changes_since(conn, start):
    """Exposure versions recorded since start, compared with their predecessor."""
    out = []
    with conn.cursor() as cur:
        cur.execute("""select c.subject, cv.value, cv.recorded_at,
                              (select p.value from claim_versions p where p.claim_id = c.id
                                and p.recorded_at < cv.recorded_at order by p.recorded_at desc limit 1)
                         from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'dep.exposure' and cv.recorded_at >= %s
                        order by cv.recorded_at""", (start,))
        rows = cur.fetchall()
        for subject, value, recorded_at, prev in rows:
            now = {g["vuln"]: g for g in value.get("exposed", [])}
            before = {g["vuln"]: g for g in (prev or {}).get("exposed", [])}
            added = []
            for v in sorted(set(now) - set(before)):
                cur.execute("""select min(payload->'record'->>'published') from observations
                                where term_id = 'dep.advisory' and payload->>'entity' = any(%s)""",
                            (now[v]["ids"],))
                published = cur.fetchone()[0]
                cur.execute("""select observed_at from observations where term_id = 'dep.lockfile'
                                and payload->>'entity' = %s and payload->>'commit' = %s limit 1""",
                            (subject, value.get("commit")))
                r = cur.fetchone()
                knowable = max(filter(None, [_ts(published), r[0] if r else None]), default=None)
                added.append({"vuln": v, "severity": now[v]["severity"], "malicious": now[v]["malicious"],
                              "published": published,
                              "latency_s": round((recorded_at - knowable).total_seconds()) if knowable else None})
            removed = sorted(set(before) - set(now))
            if added or removed:
                out.append({"lockfile": subject, "added": added, "removed": removed,
                            "exposed_now": len(now), "max_severity": value.get("max_severity")})
    return out


def run(db, config, offline=False):
    import psycopg
    t0, log = time.monotonic(), {"started": datetime.now(timezone.utc).isoformat()}
    if not offline:
        log["sources"] = {e: osv.refresh(e).get("changed") for e in osv.ECOSYSTEMS}
        log["sources"]["FriendsOfPHP"] = friendsofphp.refresh().get("changed")
    log["t_sources_s"] = round(time.monotonic() - t0, 1)
    with psycopg.connect(db) as conn:
        cur = conn.execute("select now()")
        start = cur.fetchone()[0]
        t = time.monotonic()
        log["lockfiles"] = lockfiles.fetch(conn, lockfiles.load_config(Path(config) if config else None))
        conn.commit()
        log["advisories"] = advisories.sync(conn)
        conn.commit()
        log["t_ingest_s"] = round(time.monotonic() - t, 1)
    t = time.monotonic()
    w = subprocess.run([sys.executable, str(HERE.parent / "worker.py"), "--db", db, "--domain", "deps",
                        "--until-idle", "--batch", "500"], capture_output=True, text=True)
    log["worker"] = json.loads(w.stdout.strip().splitlines()[-1]) if w.returncode == 0 and w.stdout.strip() \
        else {"error": w.stderr[-500:]}
    log["t_worker_s"] = round(time.monotonic() - t, 1)
    with psycopg.connect(db) as conn:
        log["changes"] = changes_since(conn, start)
        cur = conn.execute("select count(*) from jobs where status = 'failed'")
        log["failed_jobs_total"] = cur.fetchone()[0]
    log["t_total_s"] = round(time.monotonic() - t0, 1)
    path = fetch.data_dir() / "deps" / "cycles.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(log, default=str) + "\n")
    return log


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_deps"))
    ap.add_argument("--config")
    args = ap.parse_args(argv)
    log = run(args.db, args.config, offline=fetch.offline())
    print(json.dumps({k: v for k, v in log.items() if k != "changes"}, default=str))
    print(json.dumps({"lockfiles_changed": len(log["changes"])}))
    return 0 if "error" not in log["worker"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
