#!/usr/bin/env python3
"""Document prototype (ADR-0033): cost of a regrouping per change in a large
batch, the whole batch as one grouping against windows at safe boundaries.

Synthetic data only (scenario.big_batch). For each mode a fresh database
lm_docs_bench: schema, docs ontology, lineage table, N pages in one project
scope, worker (in-process, batch mode for the intake), lineage catch_up.
Then the same seeded sequence of changes in both modes, each followed by
the worker and the lineage catch_up, timed separately:

  join      reviewer joins an attachment to its letter
  move      reviewer moves a letter page scanned back to front
  undo      reviewer undoes one of the earlier corrections
  late      a page arrives late at the end of the batch

Per change: worker time (read pages and corrections, group, write the claim
version with its input edges), lineage time, size of the new grouping value
(JSON text, before compression) and number of input edges written. At the end both modes must give the same
documents (regions, status, issues). Run without other load on the same
Postgres instance.

  python testbed/docs/bench.py --pages 10000 --window 200 --changes 10 \\
      --out testbed/results/docs-bench.json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import worker as wk  # noqa: E402

derive = wk.domain_module("docs")
import lineage  # noqa: E402
import scenario as sc  # noqa: E402
from derivers import SCOPE_PUBLIC  # noqa: E402

DB = "lm_docs_bench"
NS = uuid.UUID("6f2c1c7e-0d5b-4f53-9a43-2f6f0f3d8a10")
ORG = str(uuid.uuid5(NS, "scope|org:demo"))
PROJECT = str(uuid.uuid5(NS, "scope|project:demo/bench"))
INTAKE = "00000000-0000-0000-0001-000000000031"
REVIEWER = "00000000-0000-0000-0001-000000000032"
BATCH = "batch-big"
CYCLE = len(sc.pages())


def sh(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} failed: {r.stderr[-2000:]}")


def ms(t0):
    return round((time.perf_counter() - t0) * 1000, 1)


def plan(n, changes, seed):
    """The same change sequence for both modes: (kind, args)."""
    rnd = random.Random(seed)
    cycles = list(range(n // CYCLE))
    out, done, late = [], [], n
    for i in range(changes):
        for kind in ("join", "move", "undo", "late"):
            c = rnd.choice(cycles)
            if kind == "join":
                out.append(("join", c * CYCLE + 5))  # attachment page of letter A
            elif kind == "move":
                out.append(("move", c * CYCLE + 16, c * CYCLE + 17))  # letter page 2 after page 1
            elif kind == "undo":
                out.append(("undo", rnd.randrange(len(done)) if done else None))
            else:
                late += 1
                out.append(("late", late))
            if kind in ("join", "move"):
                done.append(len(done))
    return out


class Run:
    def __init__(self, mode, pages, window):
        self.mode, self.window = mode, window
        self.n_obs = 0
        sh("dropdb", "--if-exists", DB)
        sh("createdb", DB)
        for f in sorted((REPO / "schema").glob("*.sql")) + [HERE / "ontology.sql", HERE / "lineage.sql"]:
            sh("psql", "-q", "-v", "ON_ERROR_STOP=1", "-d", DB, "-f", str(f))
        import psycopg
        self.conn = psycopg.connect(f"dbname={DB}", autocommit=True)
        with self.conn.cursor() as cur:
            cur.execute("""insert into scopes (id, parent_id, kind, name) values
                           (%s, %s, 'org', 'org:demo'), (%s, %s, 'project', 'project:demo/bench')""",
                        (ORG, SCOPE_PUBLIC, PROJECT, ORG))
        self.wconn = psycopg.connect(f"dbname={DB}")
        derive.register(self.wconn)
        self.wconn.commit()
        self.pages = derive.assign_windows(pages, window) if mode == "window" else pages
        self.window_of = {p["position"]: p.get("window") for p in self.pages}
        self.corrections = []  # observation ids of applied corrections, in order

    def insert(self, kind, term, payload, actor, supersedes=None, many=None):
        rows = many or [(payload, supersedes)]
        with self.conn.cursor() as cur:
            ids = []
            for payload, sup in rows:
                self.n_obs += 1
                cur.execute("""insert into observations (scope_id, kind, term_id, payload, lineage_key, recorded_by,
                                                         observed_at, supersedes_observation_id)
                               values (%s, %s, %s, %s::jsonb, %s, %s,
                                       timestamptz '2026-01-01' + make_interval(secs => %s), %s)
                               returning id::text""",
                            (PROJECT, kind, term, json.dumps(payload) if payload else None, "bench", actor,
                             self.n_obs, sup))
                ids.append(cur.fetchone()[0])
        return ids

    def work(self, batch=None):
        w = wk.Worker(self.wconn, derivers=derive, batch=batch)
        t0 = time.perf_counter()
        stats = w.run_until_idle()
        t_worker = ms(t0)
        w.close()
        t0 = time.perf_counter()
        lin = lineage.catch_up(self.conn)
        return {"worker_ms": t_worker, "lineage_ms": ms(t0), "jobs": stats["jobs"], "written": stats["written"],
                "lineage_rows": lin["rows"]}

    def last_written(self, since):
        with self.conn.cursor() as cur:
            cur.execute("""select count(*), coalesce(sum(octet_length(cv.value::text)), 0),
                                  coalesce(sum((select count(*) from claim_inputs ci where ci.claim_version_id = cv.id)), 0)
                             from claim_versions cv join claims c on c.id = cv.claim_id
                            where c.term_id = 'doc.grouping' and cv.recorded_at > %s""", (since,))
            versions, value_bytes, edges = cur.fetchone()
        return {"versions": versions, "value_bytes": int(value_bytes), "edges": int(edges)}

    def now(self):
        with self.conn.cursor() as cur:
            cur.execute("select clock_timestamp()")
            return cur.fetchone()[0]

    def intake(self):
        t0 = time.perf_counter()
        self.insert("source", "doc.page", None, INTAKE, many=[(p, None) for p in self.pages])
        t_insert = ms(t0)
        since = self.now()
        r = self.work(batch=500)
        out = {"insert_ms": t_insert, **r, **self.last_written(since),
               "groupings": len({derive.subject_of(p) for p in self.pages})}
        t0 = time.perf_counter()
        with self.conn.cursor() as cur:
            cur.execute("analyze")  # planner statistics after the bulk load, as autovacuum would
        out["analyze_ms"] = ms(t0)
        return out

    def correction(self, op, region_pos, after_pos=None):
        p = {"entity": f"{BATCH}/c{len(self.corrections) + 1}", "batch": BATCH, "op": op,
             "region": sc.rid(region_pos, batch=BATCH)}
        if after_pos:
            p["after"] = sc.rid(after_pos, batch=BATCH)
        w = self.window_of.get(after_pos or region_pos)
        if w:
            p["window"] = w
        return p

    def apply(self, change):
        kind = change[0]
        if kind == "join":
            self.corrections.append(self.insert("human_judgement", "doc.correction",
                                                self.correction("join", change[1]), REVIEWER)[0])
        elif kind == "move":
            self.corrections.append(self.insert("human_judgement", "doc.correction",
                                                self.correction("move", change[1], change[2]), REVIEWER)[0])
        elif kind == "undo":
            if change[1] is None or change[1] >= len(self.corrections) or self.corrections[change[1]] is None:
                return None
            self.insert("retraction", "doc.correction", None, REVIEWER, supersedes=self.corrections[change[1]])
            self.corrections[change[1]] = None
        else:
            pos = change[1]
            src = sc.big_batch(pos, batch=BATCH)[-1]
            if self.mode == "window":
                src["window"] = self.pages[-1]["window"]  # intake puts a late page into the last window
            self.window_of[pos] = src.get("window")
            self.insert("source", "doc.page", src, INTAKE)
        since = self.now()
        r = self.work()
        return {"kind": kind, **r, **self.last_written(since)}

    def documents(self):
        with self.conn.cursor() as cur:
            cur.execute("""select cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                            where c.term_id = 'doc.grouping' and c.scope_id = %s and cv.status = 'active'""",
                        (PROJECT,))
            docs = [d for (v,) in cur.fetchall() for d in v["documents"]]
        return sorted((d["regions"], d["status"], d["issues"]) for d in docs)

    def derive_only(self, reps=5):
        """Read + group without writing: the whole batch or the largest window."""
        subjects = {}
        for p in self.pages:
            subjects[derive.subject_of(p)] = subjects.get(derive.subject_of(p), 0) + 1
        subject = max(subjects, key=subjects.get)
        import psycopg
        with psycopg.connect(f"dbname={DB}", autocommit=True) as rc:
            with rc.cursor() as cur:
                cur.execute("set role lm_reader")
                cur.execute("select set_config('app.scope', %s, false)", (PROJECT,))
            times = []
            for _ in range(reps):
                t0 = time.perf_counter()
                derive.Grouping().derive(rc, derive.target("doc.grouping", subject))
                times.append(ms(t0))
        return {"subject_pages": subjects[subject], "median_ms": statistics.median(times)}

    def close(self):
        self.conn.close()
        self.wconn.close()
        sh("dropdb", "--if-exists", DB)


def summary(rows):
    out = {}
    for kind in ("join", "move", "undo", "late"):
        rs = [r for r in rows if r and r["kind"] == kind]
        if not rs:
            continue
        tot = sorted(r["worker_ms"] + r["lineage_ms"] for r in rs)
        out[kind] = {"n": len(rs),
                     "worker_ms_median": statistics.median(r["worker_ms"] for r in rs),
                     "lineage_ms_median": statistics.median(r["lineage_ms"] for r in rs),
                     "total_ms_median": statistics.median(tot),
                     "total_ms_max": tot[-1],
                     "value_bytes_median": statistics.median(r["value_bytes"] for r in rs),
                     "edges_median": statistics.median(r["edges"] for r in rs),
                     "lineage_rows_median": statistics.median(r["lineage_rows"] for r in rs),
                     "total_ms_each": [round(r["worker_ms"] + r["lineage_ms"], 1) for r in rs]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pages", type=int, default=10000)
    ap.add_argument("--window", type=int, default=200, help="minimum pages per window before a safe cut")
    ap.add_argument("--changes", type=int, default=10, help="rounds of join, move, undo, late")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    pages = sc.big_batch(args.pages, batch=BATCH)
    changes = plan(args.pages, args.changes, args.seed)
    t0 = time.perf_counter()
    derive.compute_grouping(BATCH, [{"id": str(i), "payload": p} for i, p in enumerate(pages)], [])
    report = {"pages": args.pages, "window": args.window, "changes": len(changes), "seed": args.seed,
              "compute_only_whole_batch_ms": ms(t0), "modes": {}}
    final = {}
    for mode in ("whole", "window"):
        run = Run(mode, pages, args.window)
        try:
            intake = run.intake()
            rows = [run.apply(c) for c in changes]
            final[mode] = run.documents()
            report["modes"][mode] = {"intake": intake, "derive_only": run.derive_only(),
                                     "per_change": summary(rows),
                                     "documents": len(final[mode])}
        finally:
            run.close()
        print(json.dumps({mode: report["modes"][mode]["per_change"]}), file=sys.stderr)
    report["same_documents"] = final["whole"] == final["window"]
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)
    return 0 if report["same_documents"] else 1


if __name__ == "__main__":
    sys.exit(main())
