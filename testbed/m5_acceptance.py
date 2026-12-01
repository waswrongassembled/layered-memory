#!/usr/bin/env python3
"""Abnahme M5 (Schwachstellen 5, 7 und Gating) auf echten Testbed-Daten.

Arbeitet auf einer Kopie von lm_testbed (createdb -T), lässt lm_testbed
unverändert. Voraussetzung: make testbed-replay mit schema/011 und 012.

  5  Wertvertrag: alle Aussagebedingungen sind kanonisch
     (canonical_conditions(Begriff, Bedingungen) = Bedingungen).
  7  Gleiche Frage, zwei Regeln → nachvollziehbar verschiedene Antworten;
     Zählung über alle umstrittenen Einwohnerzahlen.
  G  Gating: Mitten in einer Welle liefert consistency=auto den Stand des
     letzten Releases (Einwohnerzahl und Dichte passen zusammen), live den
     Mischstand. Nach der Welle: neues Release, auto liest live.
"""

import os
import subprocess
import sys
import uuid
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mcp_core  # noqa: E402
from mcp_server import AGENT_ACTOR, PROJECT_SCOPE  # noqa: E402
from worker import Worker  # noqa: E402

SOURCE_DB = os.environ.get("LM_SOURCE_DB", "lm_testbed")
CHECK_DB = "lm_m5_check"
VIENNA = "Q1741"


def check_contract(owner):
    with owner.cursor() as cur:
        cur.execute("""select count(*), count(*) filter (where canonical_conditions(term_id, conditions)
                                                         <> conditions) from claims""")
        n, bad = cur.fetchone()
    print(f"{'ok ' if bad == 0 else 'FEHLER'} Schwachstelle 5: {n} Aussagen, {bad} mit nicht kanonischer Bedingung")
    return bad == 0


def check_rules(s):
    contested = [c for c in s.query_claims("place.population", limit=5000) if c["status"] == "contested"]
    differ = Counter()
    example = None
    for c in contested:
        res = {r: s.answer("place.population", c["subject"], c["conditions"], rule=r)[0]
               for r in ("deriver_primary@1", "latest_recorded@1", "most_lineages@1", "most_lineages@2")}
        base = res["deriver_primary@1"]["value"]
        for r, a in res.items():
            if not a["decided"]:
                differ[r + " unentschieden"] += 1
            elif a["value"] != base:
                differ[r + " anders"] += 1
                if example is None:
                    example = (c, base, r, a)
        strict = s.answer("place.population", c["subject"], c["conditions"], strict=True)[0]
        assert not strict["decided"] and len(strict["alternatives"]) >= 2, c
    ok = example is not None
    print(f"{'ok ' if ok else 'FEHLER'} Schwachstelle 7: {len(contested)} umstrittene Einwohnerzahlen; "
          f"gegenüber deriver_primary@1: {dict(sorted(differ.items()))}; strict entscheidet nie")
    if example:
        c, base, r, a = example
        print(f"     Beispiel {c['subject']} {c['conditions']}: deriver_primary@1 → {base['amount']}, "
              f"{r} → {a['value']['amount']} (Linien {a['alternatives'][a['chosen']]['lineages']})")
    return ok


def vandalize(owner, version_id, amount):
    import psycopg
    with owner.cursor() as cur:
        cur.execute("""select o.id, o.payload from provenance(%s) p join observations o on o.id = p.observation_id
                        where o.kind = 'source' and p.role = 'derived_from' limit 1""", (version_id,))
        old_id, payload = cur.fetchone()
        payload = dict(payload, value={"type": "quantity", "value": {"amount": f"+{amount}", "unit": "1"}},
                       rev_id=0, change="changed")
        cur.execute("""insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key,
                                                 observed_at, recorded_by, supersedes_observation_id)
                       select %s, scope_id, 'source', term_id, %s::jsonb, conditions, lineage_key, now(),
                              recorded_by, id from observations where id = %s""",
                    (str(uuid.uuid4()), psycopg.types.json.Jsonb(payload), old_id))


def check_gating(s, owner):
    import psycopg
    wconn = psycopg.connect(f"dbname={CHECK_DB}")
    w = Worker(wconn, "m5")
    w.run_until_idle()  # erstes Release, falls noch keins

    def read(consistency):
        pop = s.query_claims("place.population", VIENNA, consistency=consistency)
        pop = max(pop, key=lambda c: c["conditions"].get("point_in_time", "")) if pop else None
        den = s.query_claims("place.population_density", VIENNA, consistency=consistency)
        return pop, (den[0] if den else None)

    pop0, den0 = read("auto")
    ok = pop0["read_from"] == "live" and not s.wave_status()["wave_open"]
    year = pop0["conditions"]["point_in_time"]
    vandalize(owner, pop0["version_id"], pop0["value"]["amount"] * 10)
    w.route()
    w.step()  # Einwohnerzahl neu, Dichte noch nicht
    ws = s.wave_status()
    pop_a, den_a = read("auto")
    pop_l, den_l = read("live")
    pop_now = [c for c in s.query_claims("place.population", VIENNA, {"point_in_time": year}, consistency="live")]
    mixed = (bool(pop_now) and pop_now[0]["value"]["amount"] != pop0["value"]["amount"]
             and (den_l is None or den_l["value"] == den0["value"]))
    consistent = (pop_a["value"] == pop0["value"] and den_a["value"] == den0["value"]
                  and pop_a["read_from"].startswith("release:"))
    print(f"     in der Welle {ws}: live Einwohner {year} = {pop_now[0]['value']['amount'] if pop_now else '–'}, "
          f"Dichte {den_l['value']['per_km2'] if den_l else 'fehlt (stale)'}; "
          f"auto ({pop_a['read_from'][:16]}…) Einwohner {pop_a['value']['amount']}, Dichte {den_a['value']['per_km2']}")
    ok &= ws["wave_open"] and mixed and consistent
    w.run_until_idle()
    pop_b, den_b = read("auto")
    after = (pop_b["read_from"] == "live" and den_b["value"] != den0["value"]
             and w.stats["releases"] >= 1)
    print(f"     nach der Welle: auto liest {pop_b['read_from']}, Dichte {den_b['value']['per_km2']}, "
          f"Releases angelegt {w.stats['releases']}")
    ok &= after
    print(f"{'ok ' if ok else 'FEHLER'} Gating: während der Welle konsistenter Release-Stand, danach live")
    wconn.close()
    return ok


def main():
    subprocess.run(["dropdb", "--if-exists", CHECK_DB], check=True)
    subprocess.run(["createdb", "-T", SOURCE_DB, CHECK_DB], check=True)
    import psycopg
    dsn = f"dbname={CHECK_DB}"
    failures = 0
    try:
        owner = psycopg.connect(dsn, autocommit=True)
        s = mcp_core.Session(dsn, PROJECT_SCOPE, AGENT_ACTOR)
        failures += not check_contract(owner)
        failures += not check_rules(s)
        failures += not check_gating(s, owner)
        s.close()
        owner.close()
    finally:
        subprocess.run(["dropdb", "--if-exists", CHECK_DB], check=True)
    print("Abnahme M5 (Schwachstellen 5, 7, Gating)", "bestanden" if failures == 0
          else f"NICHT bestanden ({failures} Fehler)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
