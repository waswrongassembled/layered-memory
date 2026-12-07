#!/usr/bin/env python3
"""Domain 3: replay month by month with checks (ADR-0026).

Step 1 holds the first month of the window (2010-01); then one step per
month up to 2026-11. Per step:
  1. write the step's observations to L0 (one transaction);
  2. run the worker until idle; time, jobs, depth, computations, model
     calls (extraction cache misses);
  3. new claim versions per term (= affected claims per depth after a
     retraction), review items `evidence_needed` and `contested` opened;
  4. checks: loss-free against the full recomputation (recompute.py) every
     --check-every steps and on the last step; provenance
     (ungrounded_claim_versions() empty);
  5. one row in testbed/results/science-run-<date>.csv.

Usage (fresh DB: make science-db):
  python testbed/science/replay.py [--db dbname=lm_science] [--check-every 1] [--limit-steps N] [--out F]
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
import time
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import load  # noqa: E402
import load_l0  # noqa: E402
import recompute  # noqa: E402
from worker import Worker  # noqa: E402

TERMS = ["paper.claim", "paper.cites", "finding.target", "paper.basis"]
FIELDS = (["step", "to", "observations", "works", "retractions", "jobs", "max_depth", "ms", "model_calls"]
          + [f"v_{t}" for t in TERMS]
          + ["computed", "written", "carried_forward", "unchanged", "skipped_equivalent_trigger", "retracted",
             "nothing", "failed", "evidence_needed", "contested_items", "claims_current", "findings_supported",
             "checked", "loss_free", "diffs", "provenance", "ungrounded"])
STATS = ["computed", "written", "carried_forward", "unchanged", "skipped_equivalent_trigger", "retracted",
         "nothing", "failed"]


def month_after(d):
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_science"))
    ap.add_argument("--check-every", type=int, default=1)
    ap.add_argument("--limit-steps", type=int, default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    import psycopg

    observations = load.stream()
    start, end = date.fromisoformat(load.WINDOW_START[:10]), date.fromisoformat(load.WINDOW_END[:10])
    out = Path(args.out) if args.out else HERE.parent / "results" / f"science-run-{date.today().isoformat()}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    diff_log = Path(os.environ.get("LM_DATA_DIR", "testbed/data")).expanduser() / "science" / (out.stem + ".diffs.txt")

    with psycopg.connect(args.db) as conn, out.open("w", newline="") as fh, diff_log.open("w") as dl:
        derive.register(conn)
        conn.commit()
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        hi, step, idx = month_after(start), 0, 0
        while True:
            if args.limit_steps is not None and step >= args.limit_steps:
                break
            step += 1
            last = hi >= end
            hi_iso = load.at(hi.isoformat())
            batch = []
            while idx < len(observations) and (last or observations[idx]["observed_at"] < hi_iso):
                batch.append(observations[idx])
                idx += 1
            with conn.cursor() as cur:
                cur.execute("select coalesce(max(id), 0) from jobs")
                job_floor = cur.fetchone()[0]
                cur.execute("select now()")
                t_floor = cur.fetchone()[0]
            conn.commit()

            calls0 = derive.EXTRACTIONS.calls
            t0 = time.perf_counter()
            load_l0.load(conn, batch)
            conn.commit()
            w = Worker(conn, f"sci-{os.getpid()}", derivers=derive)
            w.run_until_idle()
            ms = round((time.perf_counter() - t0) * 1000)

            with conn.cursor() as cur:
                cur.execute("select count(*), coalesce(max(depth), 0) from jobs where id > %s", (job_floor,))
                n_jobs, max_depth = cur.fetchone()
                cur.execute("""select c.term_id, count(*) from claim_versions cv join claims c on c.id = cv.claim_id
                                where cv.recorded_at >= %s group by 1""", (t_floor,))
                per_term = dict(cur.fetchall())
                cur.execute("""select kind, count(*) from review_items where created_at >= %s group by 1""",
                            (t_floor,))
                items = dict(cur.fetchall())
                cur.execute("select count(*) from ungrounded_claim_versions()")
                ungrounded = cur.fetchone()[0]
                cur.execute("select count(*) from claim_versions where status in ('active','contested')")
                current = cur.fetchone()[0]
                cur.execute("""select count(*) from claims c join claim_versions cv on cv.claim_id = c.id
                                where c.term_id = 'finding.target' and cv.status in ('active','contested')
                                  and (cv.value->>'lineages')::int >= %s""", (derive.MIN_LINEAGES,))
                supported = cur.fetchone()[0]
            conn.commit()

            check = last or step % args.check_every == 0
            ok, n_diffs = None, None
            if check:
                ok, diffs, n_diffs = recompute.compare(conn)
                conn.commit()
                if diffs:
                    dl.write(f"# step {step} to {hi_iso}: {n_diffs} differences\n" + "\n".join(diffs) + "\n")
                    dl.flush()

            row = {"step": step, "to": hi.isoformat(), "observations": len(batch),
                   "works": sum(o["kind"] == "source" for o in batch),
                   "retractions": sum(o["kind"] == "retraction" for o in batch),
                   "jobs": n_jobs, "max_depth": max_depth, "ms": ms,
                   "model_calls": derive.EXTRACTIONS.calls - calls0,
                   **{f"v_{t}": per_term.get(t, 0) for t in TERMS},
                   **{k: w.stats.get(k, 0) for k in STATS},
                   "evidence_needed": items.get("evidence_needed", 0), "contested_items": items.get("contested", 0),
                   "claims_current": current, "findings_supported": supported,
                   "checked": check, "loss_free": ok, "diffs": n_diffs,
                   "provenance": ungrounded == 0, "ungrounded": ungrounded}
            writer.writerow(row)
            fh.flush()
            flag = "" if (ok is not False) and ungrounded == 0 and not w.stats.get("failed") else "  <-- ERROR"
            print(f"{step:4d} {row['to']} obs={len(batch):4d} ret={row['retractions']:2d} jobs={n_jobs:5d} "
                  f"depth={max_depth} {ms:6d} ms calls={row['model_calls']} "
                  f"v={[row[f'v_{t}'] for t in TERMS]} evid={row['evidence_needed']} "
                  f"loss_free={ok} provenance={ungrounded == 0}{flag}", flush=True)
            if last:
                break
            hi = month_after(hi)
    if diff_log.stat().st_size == 0:
        diff_log.unlink()
    print(f"result: {out}; model calls {derive.EXTRACTIONS.calls}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
