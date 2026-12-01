#!/usr/bin/env python3
"""Testbed Phase 5: Strom schrittweise einspielen und nach jedem Schritt prüfen.

Je Schritt (Standard: Kalendermonat; der erste Schritt enthält den
Ausgangszustand und alles bis Fensterbeginn + 1 Monat):
  1. Beobachtungen des Zeitraums nach L0 schreiben (eine Transaktion).
  2. Worker bis Leerlauf; Zeit, Jobs, maximale Tiefe, Ableiter-Aufrufe,
     Fortschreibungen messen.
  3. Prüfungen:
     - Verlustfreiheit: inkrementeller Stand == vollständige Neuberechnung
       aus L0 (reference.py)
     - Herkunft: ungrounded_claim_versions() leer
     - Extraktionsprobe: 20 zufällige aktuelle Beobachtungen gegen die
       Wikidata-Revision, die am Schrittende galt (aus dem Cache, offline)
     - Laufzeit: protokolliert
  4. Zeile in testbed/results/run-<datum>.csv

Aufruf (frische DB: make testbed-db):
  LM_DATA_DIR=~/layered-memory-data python testbed/replay.py [--months 1] [--limit-steps N]
"""

import argparse
import csv
import json
import os
import random
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import load_l0  # noqa: E402
import reference  # noqa: E402

SAMPLE_SIZE = 20
FIELDS = ["step", "from", "to", "observations", "retractions", "jobs", "max_depth", "ms",
          "computed", "written", "carried_forward", "unchanged", "skipped_equivalent_trigger",
          "retracted", "failed", "claims_current", "loss_free", "diffs", "provenance", "ungrounded",
          "sample", "sample_failed"]


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


def iso(d):
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Extraktionsprobe gegen den Revisions-Cache
# ---------------------------------------------------------------------------

class RevisionOracle:
    """Wikidata-Stand einer Entität zu einem Zeitpunkt, aus dem Cache von fetch.py."""

    def __init__(self):
        os.environ.setdefault("LM_OFFLINE", "1")
        import fetch
        self.fetch = fetch
        self.client = fetch.Client()
        self.ent = fetch.load_entities()

    def state_at(self, qid, at_iso):
        last = None
        for rev in self.fetch.iter_content_revisions(self.client, qid, self.ent):
            if rev["timestamp"] >= at_iso:
                break
            if rev.get("statements") is not None:
                last = rev
        if last is None:
            return {}
        out = {}
        for sts in last["statements"].values():
            for st in sts:
                rec = self.fetch.statement_record(st)
                out[rec["statement_id"]] = rec
        return out


def extraction_sample(conn, oracle, end_iso, rng):
    with conn.cursor() as cur:
        cur.execute("""select payload->>'entity', payload->>'statement_id', payload->'value', payload->>'rank'
                         from observations o where kind = 'source' and observation_is_current(o.id)
                        order by id""")
        rows = cur.fetchall()
    sample = rng.sample(rows, min(SAMPLE_SIZE, len(rows)))
    failed = []
    states = {}
    for entity, sid, value, rank in sample:
        if entity not in states:
            states[entity] = oracle.state_at(entity, end_iso)
        rec = states[entity].get(sid)
        if rec is None or reference.canonical(rec["value"]) != reference.canonical(value) or rec["rank"] != rank:
            failed.append(sid)
    return len(sample) - len(failed), failed


# ---------------------------------------------------------------------------
# Ablauf
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    ap.add_argument("--months", type=int, default=1, help="Monate je Schritt")
    ap.add_argument("--limit-steps", type=int, default=None)
    ap.add_argument("--no-sample", action="store_true", help="Extraktionsprobe auslassen")
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    import psycopg
    from worker import Worker
    import derivers as dv

    data_dir = Path(os.environ.get("LM_DATA_DIR", "testbed/data")).expanduser()
    entities = json.loads((HERE / "entities.json").read_text(encoding="utf-8"))
    window_start = date.fromisoformat(entities["window"]["start"][:10])
    window_end = date.fromisoformat(entities["window"]["end"][:10])

    observations = [obs for _, obs in load_l0.map_stream(load_l0.read_stream(data_dir / "stream.jsonl"))]
    rng = random.Random(args.seed)
    oracle = None if args.no_sample else RevisionOracle()

    out = Path(args.out) if args.out else HERE / "results" / f"run-{date.today().isoformat()}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    diff_log = out.with_suffix(".diffs.txt")

    with psycopg.connect(args.db) as conn, out.open("w", newline="", encoding="utf-8") as fh, \
            diff_log.open("w", encoding="utf-8") as dl:
        dv.register(conn)
        conn.commit()
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()

        lo_iso = "0000"
        hi = add_months(window_start, args.months)
        step = 0
        idx = 0
        observations.sort(key=lambda o: o["observed_at"])
        while lo_iso < iso(window_end) and (args.limit_steps is None or step < args.limit_steps):
            step += 1
            hi_iso = iso(hi)
            batch = []
            while idx < len(observations) and observations[idx]["observed_at"] < hi_iso:
                batch.append(observations[idx])
                idx += 1

            with conn.cursor() as cur:
                cur.execute("select coalesce(max(id), 0) from jobs")
                job_floor = cur.fetchone()[0]
            conn.commit()

            t0 = time.perf_counter()
            load_l0.load(conn, batch)
            conn.commit()
            w = Worker(conn, f"replay-{os.getpid()}")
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

            ok, diffs, n_diffs = reference.compare(conn)
            conn.commit()
            if diffs:
                dl.write(f"# Schritt {step} bis {hi_iso}: {n_diffs} Abweichungen\n" + "\n".join(diffs) + "\n")

            if oracle is not None:
                passed, failed = extraction_sample(conn, oracle, hi_iso, rng)
                conn.commit()
                if failed:
                    dl.write(f"# Schritt {step}: Extraktionsprobe fehlgeschlagen: {failed}\n")
            else:
                passed, failed = 0, []

            row = {
                "step": step, "from": lo_iso[:10] if step > 1 else "Anfang", "to": hi_iso[:10],
                "observations": len(batch), "retractions": sum(o["kind"] == "retraction" for o in batch),
                "jobs": n_jobs, "max_depth": max_depth, "ms": ms,
                **{k: w.stats.get(k, 0) for k in ["computed", "written", "carried_forward", "unchanged",
                                                  "skipped_equivalent_trigger", "retracted", "failed"]},
                "claims_current": current, "loss_free": ok, "diffs": n_diffs,
                "provenance": ungrounded == 0, "ungrounded": ungrounded,
                "sample": passed, "sample_failed": len(failed),
            }
            writer.writerow(row)
            fh.flush()
            flag = "" if ok and ungrounded == 0 and not failed else "  <-- FEHLER"
            print(f"{step:3d} {row['to']} obs={len(batch):4d} jobs={n_jobs:5d} tiefe={max_depth} "
                  f"{ms:6d} ms cf={row['carried_forward']:3d} verlustfrei={ok} herkunft={ungrounded == 0} "
                  f"probe={passed}/{passed + len(failed)}{flag}", flush=True)

            lo_iso = hi_iso
            hi = add_months(hi, args.months)
    if diff_log.stat().st_size == 0:
        diff_log.unlink()
    print(f"Ergebnis: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
