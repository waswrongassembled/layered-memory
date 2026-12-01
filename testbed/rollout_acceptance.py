#!/usr/bin/env python3
"""Abnahme Rollout (open-questions #22, ADR-0020), je Fall auf Kopie von lm_testbed.

  A  Neuer Ableiter (Höhenstufe, wie Störfall 4): Rollout erreicht alle
     Städte mit Höhe, nicht nur die mit neuer Beobachtung. Zweiter Rollout
     schreibt nichts.
  B  Neue Version im Schatten (Dichte v2, wie Störfall 5): Rollout erzeugt
     shadow_diff über den Bestand, aktive Aussagen bleiben v1. Nach
     promote_deriver und zweitem Rollout stammen alle Dichten von v2, v1
     ist stillgelegt; eine spätere Änderung läuft ohne Fehler durch.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import derivers as dv  # noqa: E402
import faults as f  # noqa: E402
import rollout  # noqa: E402


def active_by_deriver(conn, term):
    return dict(f.q(conn, """select d.name || '@' || d.version, count(*) from claims c
                               join claim_versions cv on cv.claim_id = c.id and cv.status in ('active','contested')
                               join derivation_runs dr on dr.id = cv.derivation_run_id
                               join derivers d on d.id = dr.deriver_id
                              where c.term_id = %s group by 1""", (term,)))


def case_new_deriver(conn):
    f.q(conn, "insert into terms (id, parent_id, label) values ('place.elevation_band', 'place', 'Höhenstufe')")
    d = f.ElevationBand()
    dv.BY_KEY[(d.name, d.version)] = d
    dv.BY_NAME[d.name] = d
    (did,), = f.q(conn, "insert into derivers (name, version, kind) values (%s, %s, 'rule') returning id",
                  (d.name, d.version))
    f.q(conn, "insert into subscriptions (deriver_id, on_event, term_id, include_subterms) "
              "values (%s, 'observation', 'place.elevation', false)", (did,))
    conn.commit()
    (cities,), = f.q(conn, """select count(distinct c.subject) from claims c join claim_versions cv
                               on cv.claim_id = c.id and cv.status in ('active','contested')
                              where c.term_id = 'place.elevation'""")
    jobs = rollout.enqueue(conn, did)
    s1 = f.run_worker(conn)
    bands = active_by_deriver(conn, "place.elevation_band").get("elevation_band@1", 0)
    rollout.enqueue(conn, did)
    s2 = f.run_worker(conn)
    ok = bands == cities and s2["written"] == 0 and s1["failed"] == 0
    return ok, (f"{jobs} Rollout-Jobs, {s1['rollout_duplicate']} doppelte Ziele übersprungen; Höhenstufe für "
                f"{bands} von {cities} Städten; zweiter Rollout schreibt {s2['written']}")


def case_shadow_then_promote(conn):
    d = f.DensityV2()
    dv.BY_KEY[(d.name, d.version)] = d
    (did,), = f.q(conn, "insert into derivers (name, version, kind, status) values (%s, %s, 'computation', "
                        "'shadow') returning id", (d.name, d.version))
    for _, term in d.subscriptions:
        f.q(conn, "insert into subscriptions (deriver_id, on_event, term_id, include_subterms) "
                  "values (%s, 'claim', %s, false)", (did, term))
    conn.commit()
    before = active_by_deriver(conn, "place.population_density")
    rollout.enqueue(conn, did)
    f.run_worker(conn)
    diffs = rollout.diffs(conn, "population_density@2")
    shadow_ok = active_by_deriver(conn, "place.population_density") == before and len(diffs) > 0

    rollout.promote(conn, did)
    dv.BY_NAME[d.name] = d
    rollout.enqueue(conn, did)
    s = f.run_worker(conn)
    after = active_by_deriver(conn, "place.population_density")
    (v1_status,), = f.q(conn, "select status from derivers where name = 'population_density' and version = '1'")
    total = sum(before.values())
    promote_ok = after == {"population_density@2": total} and v1_status == "retired" and s["failed"] == 0

    oid, payload, _ = f.current_source(conn, "place.population", f.VIENNA, 2025)
    f.add_observation(conn, oid, amount=int(f.amount_of(payload)) + 5000)
    s3 = f.run_worker(conn)
    (failed,), = f.q(conn, "select count(*) from jobs where status = 'failed'")
    later_ok = failed == 0 and active_by_deriver(conn, "place.population_density") == {"population_density@2": total}
    return shadow_ok and promote_ok and later_ok, (
        f"Schatten: {len(diffs)} shadow_diff, aktiv unverändert {before}; nach Freischalten: {after}, "
        f"v1 {v1_status}; spätere Änderung: {s3['written']} geschrieben, {failed} fehlgeschlagene Jobs")


CASES = [("Neuer Ableiter über den Bestand", case_new_deriver),
         ("Schatten-Rollout, Freischalten, zweiter Rollout", case_shadow_then_promote)]


def main():
    failures = 0
    for label, fn in CASES:
        conn = f.fresh_copy()
        try:
            ok, detail = fn(conn)
        except Exception as exc:  # nächsten Fall trotzdem laufen lassen
            ok, detail = False, f"Ausnahme: {exc!r}"
        finally:
            conn.close()
        failures += not ok
        print(f"{'ok ' if ok else 'FEHLER'} {label}: {detail}", flush=True)
    f.subprocess.run(["dropdb", "--if-exists", f.COPY_DB], check=True, capture_output=True)
    print("Rollout", "bestanden" if failures == 0 else f"NICHT bestanden ({failures})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
