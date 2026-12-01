#!/usr/bin/env python3
"""Testbed Phase 4: Worker. Outbox routen, Jobs holen, Ableiter ausführen.

Ein Job = eine Transaktion (claim_jobs mit Limit 1, rechnen, schreiben,
complete_job). Bricht der Prozess mitten im Job ab, rollt Postgres alles
zurück und der Job ist wieder frei; die Lease schützt nur gegen hängende
Worker in anderen Prozessen.

Ablauf je Job:
  - Ziel-Job (invalidiert): darf der Ableiter fortschreiben (ADR-0014) und
    ist can_carry_forward wahr → carry_forward_claim_version, ohne Rechnung.
    Sonst neu rechnen.
  - Eingangs-Job (neues Ereignis): Ableiter bestimmt die betroffenen Ziele.
    Auslöser ist eine gleichwertige Version (equivalent_to) → nichts zu
    tun: Wer die Vorversion als Eingabe hatte, wird über die Invalidierung
    fortgeschrieben; alle anderen sehen denselben Wert wie zuvor.
  - Ergebnis gleich der aktuellen, nicht veralteten Version (Wert und
    Fingerabdruck der Eingaben) → nicht schreiben.
  - Kein Ergebnis → Aussage zurückziehen (retract_claim), falls vorhanden.

Aufruf:
  python testbed/worker.py [--db lm_testbed] [--until-idle] [--max-jobs N]
"""

import argparse
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import derivers as dv  # noqa: E402

POLL_SECONDS = 5
WORKER_ACTOR = "00000000-0000-0000-0001-000000000003"


def jsonb(v):
    from psycopg.types.json import Jsonb
    return Jsonb(v)


class Worker:
    def __init__(self, conn, worker_id="w1", lease="5 minutes", crash_in_job=None):
        self.conn = conn
        self.crash_in_job = crash_in_job  # Absturztest: im N-ten Job vor dem Commit beenden
        self.worker_id = worker_id
        self.lease = lease
        self.stats = Counter()
        self.rolled_out = set()  # (Ableiter, Ziel) je Prozess: Rollout rechnet jedes Ziel einmal
        with conn.cursor() as cur:
            cur.execute("select id, name, version, early_cutoff, reads_provenance from derivers")
            self.derivers = {str(r[0]): {"name": r[1], "version": r[2], "early_cutoff": r[3],
                                         "reads_provenance": r[4]}
                             for r in cur.fetchall()}
        conn.commit()

    # -- Schleife --------------------------------------------------------
    def route(self, limit=1000):
        with self.conn.cursor() as cur:
            cur.execute("select route_outbox(%s)", (limit,))
            n = cur.fetchone()[0]
        self.conn.commit()
        self.stats["routed"] += n
        return n

    def step(self):
        """Einen Job bearbeiten. False, wenn keiner bereit war."""
        with self.conn.cursor() as cur:
            cur.execute("""select id, deriver_id, target_claim_id, trigger_ref, reason, depth
                             from claim_jobs(%s, 1, %s::interval)""", (self.worker_id, self.lease))
            row = cur.fetchone()
        if row is None:
            self.conn.rollback()
            return False
        job_id = row[0]
        try:
            self.process(*row)
            if self.crash_in_job is not None and self.stats["jobs"] + 1 >= self.crash_in_job:
                os._exit(4)  # geschrieben, nicht committet
            with self.conn.cursor() as cur:
                cur.execute("select complete_job(%s, %s)", (job_id, self.worker_id))
            self.conn.commit()
            self.stats["jobs"] += 1
        except Exception as exc:  # Job als fehlgeschlagen buchen, weiterarbeiten
            # Rollback nimmt auch die Übernahme samt attempts zurück; neu
            # übernehmen, damit der Versuch zählt und fail_job greift.
            self.conn.rollback()
            with self.conn.cursor() as cur:
                cur.execute("""update jobs set status = 'running', locked_by = %s,
                                      locked_until = now() + %s::interval, attempts = attempts + 1
                                where id = %s and status in ('queued','running')""",
                            (self.worker_id, self.lease, job_id))
                cur.execute("select fail_job(%s, %s, %s)", (job_id, self.worker_id, repr(exc)[:500]))
            self.conn.commit()
            self.stats["failed"] += 1
        return True

    def run_until_idle(self, max_jobs=None):
        while True:
            routed = self.route()
            worked = 0
            while self.step():
                worked += 1
                if max_jobs is not None and self.stats["jobs"] >= max_jobs:
                    return self.stats
                if worked % 200 == 0:
                    self.route()
            if routed == 0 and worked == 0 and self.idle():
                self.release_if_settled()
                return self.stats

    def run_forever(self):
        """LISTEN outbox als Weckruf, Polling alle 5 s als Rückfallebene."""
        with self.conn.cursor() as cur:
            cur.execute("listen outbox")
        self.conn.commit()
        while True:
            self.run_until_idle()
            for _ in self.conn.notifies(timeout=POLL_SECONDS, stop_after=1):
                pass

    def release_if_settled(self):
        """Leerlauf: Release als letzter konsistenter Stand für Leser (ADR-0019)."""
        with self.conn.cursor() as cur:
            cur.execute("select release_if_settled(%s, %s)", (dv.SCOPE_PUBLIC, WORKER_ACTOR))
            rel = cur.fetchone()[0]
        self.conn.commit()
        if rel is not None:
            self.stats["releases"] += 1
        return rel

    def idle(self):
        with self.conn.cursor() as cur:
            cur.execute("""select (select count(*) from outbox_events where processed_at is null)
                                + (select count(*) from jobs where status in ('queued','running'))""")
            n = cur.fetchone()[0]
        self.conn.commit()
        return n == 0

    # -- ein Job ---------------------------------------------------------
    def process(self, job_id, deriver_id, target_claim, trigger_ref, reason, depth):
        meta = self.derivers[str(deriver_id)]
        deriver = dv.BY_KEY.get((meta["name"], meta["version"])) or dv.BY_NAME[meta["name"]]
        cur = self.conn.cursor()

        if target_claim is not None:
            cur.execute("select term_id, subject, conditions from claims where id = %s", (target_claim,))
            term, subject, conditions = cur.fetchone()
            if meta["early_cutoff"] and not meta["reads_provenance"]:
                cur.execute("select can_carry_forward(%s)", (target_claim,))
                if cur.fetchone()[0]:
                    cur.execute("select carry_forward_claim_version(%s)", (target_claim,))
                    self.stats["carried_forward"] += 1
                    return
            self.derive_and_write(deriver, deriver_id, dv.target(term, subject, conditions),
                                  trigger_ref)
            return

        kind = self.ref_kind(trigger_ref)
        if reason == "rollout":
            # Bestand: Auslöser kann eine fortgeschriebene Version sein, die
            # Gleichwertigkeitsprüfung gilt hier nicht (#22)
            for tgt in deriver.targets(self.conn, kind, trigger_ref):
                key = (str(deriver_id), tgt)
                if key in self.rolled_out:
                    self.stats["rollout_duplicate"] += 1
                    continue
                self.rolled_out.add(key)
                self.derive_and_write(deriver, deriver_id, tgt, trigger_ref)
            return
        if kind == "claim_version":
            cur.execute("select equivalent_to from claim_versions where id = %s", (trigger_ref,))
            if cur.fetchone()[0] is not None:
                self.stats["skipped_equivalent_trigger"] += 1
                return
        for tgt in deriver.targets(self.conn, kind, trigger_ref):
            self.derive_and_write(deriver, deriver_id, tgt, trigger_ref)

    def ref_kind(self, ref):
        with self.conn.cursor() as cur:
            cur.execute("select exists (select 1 from observations where id = %s)", (ref,))
            return "observation" if cur.fetchone()[0] else "claim_version"

    def current_version(self, tgt):
        with self.conn.cursor() as cur:
            cur.execute("""select c.id, cv.id, cv.status, cv.value, dr.input_fingerprint, dr.deriver_id
                             from claims c
                             join claim_versions cv on cv.claim_id = c.id
                                  and cv.status in ('active','stale','contested')
                             join derivation_runs dr on dr.id = cv.derivation_run_id
                            where c.scope_id = %s and c.term_id = %s and c.subject = %s
                              and c.conditions = %s::jsonb""",
                        (dv.SCOPE_PUBLIC, tgt.term, tgt.subject, json.dumps(tgt.conditions_dict)))
            return cur.fetchone()

    def derive_and_write(self, deriver, deriver_id, tgt, trigger_ref):
        result = deriver.derive(self.conn, tgt)
        self.stats["computed"] += 1
        current = self.current_version(tgt)
        cur = self.conn.cursor()

        if result is None:
            if current is None:
                self.stats["nothing"] += 1
                return
            cur.execute("select retract_claim(%s, %s, %s)",
                        (current[0], deriver_id, jsonb(self.retraction_reasons(current[1], trigger_ref))))
            self.stats["retracted"] += 1
            return

        if current is not None and current[2] != "stale" and str(current[5]) == str(deriver_id):
            # gleicher Ableiter, gleiche Eingaben, gleicher Wert → nichts schreiben.
            # Anderer Ableiter (nach promote_deriver) schreibt neu, damit die
            # Herkunft den richtigen Ableiter nennt.
            cur.execute("select input_fingerprint(%s)", (jsonb(result.inputs),))
            if cur.fetchone()[0] == current[4] and current[3] == result.value:
                self.stats["unchanged"] += 1
                return

        cur.execute("select record_claim_version(%s, %s, %s, %s, %s, %s, 1, 'deterministic', %s)",
                    (dv.SCOPE_PUBLIC, tgt.term, tgt.subject, jsonb(tgt.conditions_dict), deriver_id,
                     jsonb(result.value), jsonb(result.inputs)))
        self.stats["written"] += 1

    def retraction_reasons(self, old_version, trigger_ref):
        """Begründung eines Rückzugs: Nachfolger der bisherigen Eingaben
        (überholende Beobachtungen, nicht mehr aktuelle Aussageversionen),
        sonst der Auslöser des Jobs."""
        with self.conn.cursor() as cur:
            cur.execute("""
                select 'observation', x.id from claim_inputs ci
                  join observations x on x.supersedes_observation_id = ci.input_observation_id
                 where ci.claim_version_id = %(v)s
                union
                select 'claim_version', nxt.id from claim_inputs ci
                  join claim_versions old on old.id = ci.input_claim_version_id
                  join lateral (select id from claim_versions n where n.claim_id = old.claim_id
                                 order by version desc limit 1) nxt on nxt.id <> old.id
                 where ci.claim_version_id = %(v)s""", {"v": old_version})
            reasons = [{"kind": k, "id": str(i), "role": "derived_from"} for k, i in cur.fetchall()]
        if not reasons and trigger_ref is not None:
            reasons = [{"kind": self.ref_kind(trigger_ref), "id": str(trigger_ref), "role": "derived_from"}]
        return reasons


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    ap.add_argument("--worker-id", default=f"w-{os.getpid()}")
    ap.add_argument("--lease", default="5 minutes")
    ap.add_argument("--until-idle", action="store_true", help="beenden, sobald nichts mehr offen ist")
    ap.add_argument("--max-jobs", type=int, default=None, help="nach N Jobs hart abbrechen (Absturztest)")
    ap.add_argument("--crash-in-job", type=int, default=None,
                    help="im N-ten Job nach dem Schreiben, vor dem Commit abbrechen (Absturztest)")
    args = ap.parse_args(argv)

    import psycopg

    with psycopg.connect(args.db) as conn:
        dv.register(conn)
        conn.commit()
        w = Worker(conn, args.worker_id, args.lease, args.crash_in_job)
        t0 = time.monotonic()
        if args.until_idle or args.max_jobs or args.crash_in_job:
            w.run_until_idle(args.max_jobs)
        else:
            w.run_forever()
        dt = time.monotonic() - t0
        print(json.dumps({"seconds": round(dt, 2), **w.stats}, sort_keys=True))
        if args.max_jobs is not None and w.stats["jobs"] >= args.max_jobs:
            os._exit(3)  # Absturz simulieren: kein sauberes Schließen
    return 0


if __name__ == "__main__":
    sys.exit(main())
