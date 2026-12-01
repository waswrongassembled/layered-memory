#!/usr/bin/env python3
"""Testbed Phase 6: fünf Störfälle mit erwartetem Ergebnis (Roadmap M5).

Jeder Fall läuft auf einer frischen Kopie von lm_testbed (createdb -T),
lm_testbed bleibt unverändert. Voraussetzung: vollständig abgespielt
(make testbed-replay). Störungen werden als zusätzliche Beobachtungen
eingespielt, wie sie aus Wikidata kommen könnten; der Worker läuft
im Prozess.

  1 Vandalismus       Einwohnerzahl ×10, eine Revision später zurück
  2 Rückzug Quelle    alle Beobachtungen einer Herkunftslinie zurückziehen
  3 Widerspruch       zweiter Wert, andere Linie, +5 %
  4 Neue Eigenschaft  Abonnement während des Laufs registrieren
  5 Modellwechsel     neue Ableiter-Version im Schattenmodus
"""

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import derivers as dv  # noqa: E402
from worker import Worker  # noqa: E402

SOURCE_DB = os.environ.get("LM_SOURCE_DB", "lm_testbed")
COPY_DB = "lm_fault"
VIENNA = "Q1741"


# ---------------------------------------------------------------------------
# Hilfen
# ---------------------------------------------------------------------------

def fresh_copy():
    subprocess.run(["dropdb", "--if-exists", COPY_DB], check=True, capture_output=True)
    subprocess.run(["createdb", "-T", SOURCE_DB, COPY_DB], check=True)
    import psycopg
    return psycopg.connect(f"dbname={COPY_DB}")


def run_worker(conn):
    w = Worker(conn, "fault")
    w.run_until_idle()
    return w.stats


def q(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        rows = cur.fetchall() if cur.description else None
    conn.commit()
    return rows


def snapshot(conn):
    """{(Begriff, Subjekt, Bedingungen): (Versions-ID, Wert, Status)} aller aktuellen Aussagen."""
    return {(t, s, json.dumps(c, sort_keys=True)): (str(i), json.dumps(v, sort_keys=True), st)
            for t, s, c, i, v, st in q(conn, """
                select c.term_id, c.subject, c.conditions, cv.id, cv.value, cv.status
                  from claims c join claim_versions cv on cv.claim_id = c.id
                 where cv.status in ('active','contested','stale')""")}


def values(snap):
    return {k: (v[1], v[2]) for k, v in snap.items()}


def current_source(conn, term, entity, year):
    """Aktuelle source-Beobachtung mit bestem Rang für (Begriff, Stadt, Jahr)."""
    rows = q(conn, """select id, payload, lineage_key from observations o
                       where term_id = %s and payload->>'entity' = %s
                         and conditions->>'point_in_time' like %s and kind = 'source'
                         and observation_is_current(o.id)
                       order by (payload->>'rank' = 'preferred') desc, observed_at desc limit 1""",
             (term, entity, f"{year}%"))
    return rows[0]


def add_observation(conn, base_id, *, amount=None, supersede=True, lineage=None, statement_id=None,
                    kind="source", rank=None):
    """Neue Beobachtung nach dem Muster von base_id (gleicher Begriff, Entität, Bedingung)."""
    from psycopg.types.json import Jsonb
    (payload, term, conditions, base_lineage, scope, actor), = q(conn, """
        select payload, term_id, conditions, lineage_key, scope_id, recorded_by
          from observations where id = %s""", (base_id,))
    payload = dict(payload, rev_id=0, change="changed" if supersede else "added")
    if statement_id:
        payload["statement_id"] = statement_id
    if rank:
        payload["rank"] = rank
    if amount is not None:
        unit = payload["value"]["value"].get("unit", "1")
        payload["value"] = {"type": "quantity", "value": {"amount": f"+{amount}", "unit": unit}}
    new_id = str(uuid.uuid4())
    q(conn, """insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key,
                                         observed_at, recorded_by, supersedes_observation_id)
               values (%s, %s, %s, %s, %s, %s, %s, now(), %s, %s)""",
      (new_id, scope, kind, term, Jsonb(payload), Jsonb(conditions), lineage or base_lineage, actor,
       base_id if supersede else None))
    return new_id


def amount_of(payload):
    return float(payload["value"]["value"]["amount"])


def claim(snap, term, subject, cond=None):
    return snap.get((term, subject, json.dumps(cond or {}, sort_keys=True)))


# ---------------------------------------------------------------------------
# Fälle
# ---------------------------------------------------------------------------

def fault_vandalism(conn):
    """Einwohnerzahl ×10, eine Revision später zurück: Dichte und Rangliste
    kurz falsch, danach Werte identisch mit vorher."""
    before = snapshot(conn)
    oid, payload, _ = current_source(conn, "place.population", VIENNA, 2025)
    orig = amount_of(payload)
    vandal = add_observation(conn, oid, amount=int(orig * 10))
    run_worker(conn)
    during = snapshot(conn)
    dens_b = json.loads(claim(before, "place.population_density", VIENNA)[1])["per_km2"]
    dens_d = json.loads(claim(during, "place.population_density", VIENNA)[1])["per_km2"]
    rank_d = json.loads(claim(during, "place.population_ranking", dv.RANKING_SUBJECT, {"year": 2025})[1])
    wrong = dens_d > 5 * dens_b and rank_d["ranking"][0][0] == VIENNA
    add_observation(conn, vandal, amount=int(orig))
    stats = run_worker(conn)
    after = snapshot(conn)
    restored = values(after) == values(before)
    changed = sum(1 for k in before if before[k][0] != after.get(k, (None,))[0])
    return wrong and restored, (f"während: Dichte {dens_b:.0f} → {dens_d:.0f}, Rangliste 2025 Platz 1 "
                                f"{rank_d['ranking'][0][0]}; danach Werte identisch: {restored} "
                                f"({changed} neue Versionen, {stats.get('carried_forward', 0)} fortgeschrieben)")


def fault_source_retraction(conn):
    """Alle Beobachtungen einer Linie zurückziehen: nur davon abhängige
    Aussagen ändern sich."""
    (lineage, n), = q(conn, """select lineage_key, count(*) from observations o
                                where kind = 'source' and observation_is_current(o.id)
                                  and lineage_key like 'url:%%'
                                group by 1 order by 2 desc limit 1""")
    obs = [r[0] for r in q(conn, """select id from observations o where lineage_key = %s and kind = 'source'
                                     and observation_is_current(o.id)""", (lineage,))]
    dependents = {str(r[0]) for r in q(conn, """
        with recursive dep(cv) as (
            select claim_version_id from claim_inputs where input_observation_id = any(%s::uuid[])
          union
            select ci.claim_version_id from claim_inputs ci join dep on ci.input_claim_version_id = dep.cv)
        select c.id from dep join claim_versions cv on cv.id = dep.cv join claims c on c.id = cv.claim_id
         where cv.status in ('active','contested','stale')""", (obs,))}
    before = snapshot(conn)
    id_of = {str(r[0]): (r[1], r[2], json.dumps(r[3], sort_keys=True))
             for r in q(conn, "select id, term_id, subject, conditions from claims")}
    dep_keys = {id_of[c] for c in dependents}
    floor = q(conn, "select coalesce(max(id),0) from jobs")[0][0]
    for oid in obs:
        add_observation(conn, oid, kind="retraction")
    run_worker(conn)
    after = snapshot(conn)
    jobs = q(conn, "select count(*) from jobs where id > %s", (floor,))[0][0]
    touched = {k for k in set(before) | set(after) if before.get(k, (None,))[0] != after.get(k, (None,))[0]}
    outside = touched - dep_keys
    return not outside and bool(touched), (f"Linie {lineage}: {len(obs)} Beobachtungen zurückgezogen, "
                                           f"{len(dep_keys)} abhängige Aussagen, {len(touched)} geändert, "
                                           f"{len(outside)} außerhalb (erwartet 0), {jobs} Jobs")


def fault_contradiction(conn):
    """Zweiter Wert mit anderer Linie, +5 %: Aussage wird contested, Prüfeintrag."""
    oid, payload, lineage = current_source(conn, "place.population", VIENNA, 2025)
    add_observation(conn, oid, amount=int(amount_of(payload) * 1.05), supersede=False,
                    lineage="url:fault.example", statement_id=f"{VIENNA}$fault-contradiction")
    run_worker(conn)
    st = claim(snapshot(conn), "place.population", VIENNA, {"point_in_time": "2025"})[2]
    review = q(conn, """select count(*) from review_items r join claims c on c.id = r.claim_id
                         where r.kind = 'contested' and r.status = 'open' and c.subject = %s
                           and c.term_id = 'place.population' and c.conditions->>'point_in_time' = '2025'""",
               (VIENNA,))[0][0]
    return st == "contested" and review == 1, f"Status {st}, offene Prüfeinträge {review} (Linie vorher {lineage})"


class ElevationBand(dv.Deriver):
    """Störfall 4: neuer Ableiter, erst während des Laufs registriert."""
    name, version = "elevation_band", "1"
    subscriptions = [("observation", "place.elevation")]

    def targets(self, conn, event_kind, ref_id):
        term, entity, _ = dv._observation(conn, ref_id)
        return [dv.target("place.elevation_band", entity)]

    def gather(self, conn, tgt):
        return dv.CurrentValue().derive(conn, dv.target("place.elevation", tgt.subject))

    def compute(self, tgt, data):
        if data is None:
            return None
        m = data.value["amount"]
        band = "low" if m < 200 else "mid" if m < 800 else "high"
        return dv.Result({"band": band}, [i for i in data.inputs if i["role"] == "derived_from"])


def fault_new_subscription(conn):
    """Abonnement für einen neuen Begriff während des Laufs: neue Beobachtungen
    erreichen den Ableiter ohne bestehende Kante."""
    q(conn, "insert into terms (id, parent_id, label, unit) values "
            "('place.elevation_band', 'place', 'Höhenstufe', null)")
    d = ElevationBand()
    dv.BY_KEY[(d.name, d.version)] = d
    dv.BY_NAME[d.name] = d
    (did,), = q(conn, "insert into derivers (name, version, kind) values (%s, %s, 'rule') returning id",
                (d.name, d.version))
    q(conn, "insert into subscriptions (deriver_id, on_event, term_id, include_subterms) "
            "values (%s, 'observation', 'place.elevation', false)", (did,))
    (oid, payload), = q(conn, """select id, payload from observations o where term_id = 'place.elevation'
                                  and payload->>'entity' = %s and kind = 'source'
                                  and observation_is_current(o.id) limit 1""", (VIENNA,))
    add_observation(conn, oid, amount=amount_of(payload))  # gleicher Wert, neue Revision
    run_worker(conn)
    bands = q(conn, """select c.subject, cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'place.elevation_band' and cv.status = 'active'""")
    ok = len(bands) == 1 and bands[0][0] == VIENNA
    return ok, f"Höhenstufe für {[(s, v['band']) for s, v in bands]} (nur die Stadt mit neuer Beobachtung)"


class DensityV2(dv.PopulationDensity):
    """Störfall 5: neue Version, rundet auf ganze Einwohner je km²."""
    version = "2"

    def compute(self, tgt, data):
        r = super().compute(tgt, data)
        if r is not None:
            r.value["per_km2"] = round(r.value["per_km2"])
        return r


def fault_shadow(conn):
    """Neue Ableiter-Version im Schattenmodus: Abweichungen als shadow_diff,
    aktive Aussagen unverändert."""
    d = DensityV2()
    dv.BY_KEY[(d.name, d.version)] = d
    (did,), = q(conn, "insert into derivers (name, version, kind, status) values (%s, %s, 'computation', "
                      "'shadow') returning id", (d.name, d.version))
    for _, term in d.subscriptions:
        q(conn, "insert into subscriptions (deriver_id, on_event, term_id, include_subterms) "
                "values (%s, 'claim', %s, false)", (did, term))
    oid, payload, _ = current_source(conn, "place.population", VIENNA, 2025)
    add_observation(conn, oid, amount=int(amount_of(payload)) + 1000)
    run_worker(conn)
    diffs = q(conn, """select details->>'subject', details->'shadow_value', details->'active_value'
                         from review_items where kind = 'shadow_diff'""")
    (active_deriver,), = q(conn, """select d.name || '@' || d.version from claims c
                                     join claim_versions cv on cv.claim_id = c.id and cv.status = 'active'
                                     join derivation_runs dr on dr.id = cv.derivation_run_id
                                     join derivers d on d.id = dr.deriver_id
                                    where c.term_id = 'place.population_density' and c.subject = %s""", (VIENNA,))
    ok = len(diffs) >= 1 and active_deriver == "population_density@1"
    return ok, (f"{len(diffs)} shadow_diff (z. B. {diffs[0][0]}: Schatten {diffs[0][1]['per_km2']} "
                f"vs. aktiv {diffs[0][2]['per_km2']}); aktive Dichte von {active_deriver}" if diffs
                else f"keine shadow_diff; aktiv {active_deriver}")


FAULTS = [("Vandalismus", fault_vandalism), ("Rückzug einer Quelle", fault_source_retraction),
          ("Widerspruch", fault_contradiction), ("Neue Eigenschaft", fault_new_subscription),
          ("Modellwechsel im Schatten", fault_shadow)]


def main():
    failures = 0
    for i, (label, fn) in enumerate(FAULTS, 1):
        conn = fresh_copy()
        try:
            ok, detail = fn(conn)
        except Exception as exc:  # Fall als fehlgeschlagen werten, nächsten Fall laufen lassen
            ok, detail = False, f"Ausnahme: {exc!r}"
        finally:
            conn.close()
        failures += not ok
        print(f"{'ok ' if ok else 'FEHLER'} {i}. {label}: {detail}", flush=True)
    subprocess.run(["dropdb", "--if-exists", COPY_DB], check=True, capture_output=True)
    print("Störfälle", "bestanden" if failures == 0 else f"NICHT bestanden ({failures})")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
