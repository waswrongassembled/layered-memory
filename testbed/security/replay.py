#!/usr/bin/env python3
"""Domain 2: replay day by day with checks (ADR-0023).

Step 1 holds everything before the window start (baseline) plus the first
day; then one step per day (--days). Per step:
  1. write the step's observations to L0 (one transaction);
  2. run the worker until idle; measure time, jobs, depth, computations;
  3. checks: loss-free (incremental == full recomputation from L0,
     recompute.py; every --check-every steps and on the last step),
     provenance (ungrounded_claim_versions() empty);
  4. one row in testbed/results/security-run-<date>.csv.

Usage (fresh DB: make security-db):
  python testbed/security/replay.py [--db dbname=lm_security] [--days 1]
      [--check-every 1] [--limit-steps N] [--out file.csv]
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import load  # noqa: E402
import load_l0  # noqa: E402
import recompute  # noqa: E402
import resolve  # noqa: E402
from worker import Worker  # noqa: E402

FIELDS = ["step", "to", "observations", "releases", "advisories", "retractions", "jobs", "max_depth",
          "ms", "computed", "written", "carried_forward", "unchanged", "skipped_equivalent_trigger",
          "retracted", "nothing", "failed", "batched_duplicate", "claims_current", "checked", "loss_free", "diffs",
          "provenance", "ungrounded"]
STATS = ["computed", "written", "carried_forward", "unchanged", "skipped_equivalent_trigger",
         "retracted", "nothing", "failed", "batched_duplicate"]


def iso(d):
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_security"))
    ap.add_argument("--days", type=int, default=1)
    ap.add_argument("--check-every", type=int, default=1)
    ap.add_argument("--limit-steps", type=int, default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--batch", type=int, default=None, help="worker batching (weakness 8): jobs per batch")
    args = ap.parse_args(argv)

    import psycopg

    observations = load.stream()
    start = date.fromisoformat(resolve.WINDOW_START[:10])
    end = date.fromisoformat(resolve.WINDOW_END[:10])
    out = Path(args.out) if args.out else HERE.parent / "results" / f"security-run-{date.today().isoformat()}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    diff_log = Path(os.environ.get("LM_DATA_DIR", "testbed/data")).expanduser() / "security" / (out.stem + ".diffs.txt")

    with psycopg.connect(args.db) as conn, out.open("w", newline="") as fh, diff_log.open("w") as dl:
        derive.register(conn)
        conn.commit()
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        hi, step, idx = start + timedelta(days=args.days), 0, 0
        while idx < len(observations) or hi <= end:
            if args.limit_steps is not None and step >= args.limit_steps:
                break
            step += 1
            hi_iso = iso(hi)
            last = hi >= end
            batch = []
            while idx < len(observations) and (last or observations[idx]["observed_at"] < hi_iso):
                batch.append(observations[idx])
                idx += 1
            with conn.cursor() as cur:
                cur.execute("select coalesce(max(id), 0) from jobs")
                job_floor = cur.fetchone()[0]
            conn.commit()

            t0 = time.perf_counter()
            load_l0.load(conn, batch)
            conn.commit()
            w = Worker(conn, f"sec-{os.getpid()}", derivers=derive, batch=args.batch)
            w.run_until_idle()
            ms = round((time.perf_counter() - t0) * 1000)

            with conn.cursor() as cur:
                cur.execute("select count(*), coalesce(max(depth), 0) from jobs where id > %s", (job_floor,))
                n_jobs, max_depth = cur.fetchone()
                cur.execute("select count(*) from ungrounded_claim_versions()")
                ungrounded = cur.fetchone()[0]
                cur.execute("select count(*) from claim_versions where status in ('active','contested')")
                current = cur.fetchone()[0]
            conn.commit()

            check = last or step % args.check_every == 0
            ok, n_diffs = None, None
            if check:
                ok, diffs, n_diffs = recompute.compare(conn)
                conn.commit()
                if diffs:
                    dl.write(f"# step {step} to {hi_iso}: {n_diffs} differences\n" + "\n".join(diffs) + "\n")
                    dl.flush()

            row = {"step": step, "to": hi_iso[:10], "observations": len(batch),
                   "releases": sum(o["term_id"] == "pkg.release" for o in batch),
                   "advisories": sum(o["term_id"] == "vuln.advisory" and o["kind"] == "source" for o in batch),
                   "retractions": sum(o["kind"] == "retraction" for o in batch),
                   "jobs": n_jobs, "max_depth": max_depth, "ms": ms,
                   **{k: w.stats.get(k, 0) for k in STATS},
                   "claims_current": current, "checked": check, "loss_free": ok, "diffs": n_diffs,
                   "provenance": ungrounded == 0, "ungrounded": ungrounded}
            writer.writerow(row)
            fh.flush()
            flag = "" if (ok is not False) and ungrounded == 0 and not w.stats.get("failed") else "  <-- ERROR"
            print(f"{step:4d} {row['to']} obs={len(batch):5d} jobs={n_jobs:6d} depth={max_depth:2d} "
                  f"{ms:8d} ms written={row['written']:5d} loss_free={ok} "
                  f"provenance={ungrounded == 0}{flag}", flush=True)
            if last:
                break
            hi += timedelta(days=args.days)
    if diff_log.stat().st_size == 0:
        diff_log.unlink()
    print(f"result: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
