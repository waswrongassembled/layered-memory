#!/usr/bin/env python3
"""Abnahme M4: zehn Fragen über den MCP-Kern + Testfall Schwachstelle 6.

Arbeitet auf einer Kopie von lm_testbed (createdb -T), lässt lm_testbed
unverändert. Voraussetzung: lm_testbed vollständig abgespielt
(make testbed-replay) und schema/010 eingespielt.
"""

import os
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mcp_core  # noqa: E402
from mcp_server import AGENT_ACTOR, PROJECT_SCOPE  # noqa: E402

SOURCE_DB = os.environ.get("LM_SOURCE_DB", "lm_testbed")
CHECK_DB = "lm_mcp_check"


def owner_revs(conn, version_id):
    with conn.cursor() as cur:
        cur.execute("""select distinct o.payload->>'rev_id' from provenance(%s) p
                         join observations o on o.id = p.observation_id order by 1""", (version_id,))
        return [r[0] for r in cur.fetchall()]


def answer(s, n):
    """→ (Antworttext, [version_id, …])"""
    q = s.query_claims
    if n == 1:
        r = q("place.population", "Q1741", {"point_in_time": "2025"})[0]
        return f"Wien 2025: {r['value']['amount']} Einwohner", [r["version_id"]]
    if n == 2:
        r = q("place.population_density", "Q90")[0]
        return f"Paris: {r['value']['per_km2']} Einw./km²", [r["version_id"]]
    if n == 3:
        r = q("place.population_ranking", conditions={"year": 2020})[0]
        return f"2020 größte Hauptstadt: {r['value']['ranking'][0][0]}", [r["version_id"]]
    if n == 4:
        r = q("place.population_growth", "Q64")[0]
        v = r["value"]
        return f"Berlin: {v['cagr'] * 100:.2f} %/Jahr ({v['from']}–{v['to']})", [r["version_id"]]
    if n == 5:
        r = q("place.area", "Q1085")[0]
        return f"Prag: {r['value']['amount']} km²", [r["version_id"]]
    if n == 6:
        r = q("place.elevation", "Q2807")[0]
        return f"Madrid: {r['value']['amount']} m", [r["version_id"]]
    if n == 7:
        r = q("place.country", "Q25270")[0]
        return f"Pristina: Staat {r['value']['item']}", [r["version_id"]]
    if n == 8:
        r = q("place.head_of_government", "Q597")[0]
        return f"Lissabon: Regierungschef {r['value']['item']}", [r["version_id"]]
    if n == 9:
        rs = [r for r in q("place.population", limit=5000) if r["status"] == "contested"]
        return f"{len(rs)} umstrittene Einwohnerzahlen, z. B. {rs[0]['subject']} {rs[0]['conditions']}", \
            [rs[0]["version_id"]]
    if n == 10:
        r = q("place.population", "Q64", {"point_in_time": "2022"})[0]
        h = s.get_history(r["claim_id"])
        return f"Berlin 2022: {len(h)} Versionen", [r["version_id"]]
    raise ValueError(n)


def main():
    subprocess.run(["dropdb", "--if-exists", CHECK_DB], check=True)
    subprocess.run(["createdb", "-T", SOURCE_DB, CHECK_DB], check=True)
    import psycopg
    dsn = f"dbname={CHECK_DB}"
    failures = 0
    try:
        owner = psycopg.connect(dsn, autocommit=True)
        s = mcp_core.Session(dsn, PROJECT_SCOPE, AGENT_ACTOR)
        assert s.whoami()["role"] == "lm_reader", "Lesen nicht über lm_reader"
        print("Leserolle:", s.whoami())

        for n in range(1, 11):
            text, versions = answer(s, n)
            ok = True
            revs = []
            for v in versions:
                p = s.get_provenance(v)
                via_mcp = sorted({x["rev_id"] for x in p["nodes"] if x["rev_id"]})
                via_owner = owner_revs(owner, v)
                ok &= bool(via_mcp) and via_mcp == via_owner
                revs += via_mcp
            failures += not ok
            print(f"{'ok ' if ok else 'FEHLER'} {n:2d}. {text} · Revisionen {', '.join(revs[:4])}"
                  f"{' …' if len(revs) > 4 else ''}")

        # Schwachstelle 6: Agent liest, schreibt Episode; Änderung unten markiert sie.
        # Vorher Episode für die Fragen abschließen: Read-Set gilt je Aufgabe.
        s.record_episode("Abnahmefragen", "query_claims/get_provenance", "10 Antworten", True)
        r = s.query_claims("place.population", "Q1741", {"point_in_time": "2025"})[0]
        s.query_claims("place.population_density", "Q1741")
        ep = s.record_episode("Dichte Wien bestimmen", "query_claims", "4890 /km²", True)
        print("Episode:", ep)
        with owner.cursor() as cur:
            cur.execute("""select o.id, o.payload from provenance(%s) p join observations o on o.id = p.observation_id
                            where o.kind = 'source' limit 1""", (r["version_id"],))
            old_id, payload = cur.fetchone()
            payload = dict(payload, value={"type": "quantity", "value": {"amount": "+2100000", "unit": "1"}},
                           rev_id=0, change="changed")
            cur.execute("""insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key,
                                                     observed_at, recorded_by, supersedes_observation_id)
                           select %s, scope_id, 'source', term_id, %s::jsonb, conditions, lineage_key, now(),
                                  recorded_by, id from observations where id = %s""",
                        (str(uuid.uuid4()), psycopg.types.json.Jsonb(payload), old_id))
        subprocess.run([sys.executable, str(Path(__file__).parent / "worker.py"), "--db", dsn, "--until-idle"],
                       check=True, capture_output=True)
        impacts = s.list_affected_episodes()
        mine = [i for i in impacts if i["episode_id"] == ep["episode_id"]]
        kinds = sorted({i["kind"] for i in mine})
        ok6 = len(mine) == ep["read_set_edges"] and kinds == ["changed"]
        failures += not ok6
        print(f"{'ok ' if ok6 else 'FEHLER'} Schwachstelle 6: {len(mine)} von {ep['read_set_edges']} gelesenen "
              f"Aussagen der Episode geändert (Art {kinds}); {len(impacts) - len(mine)} Meldungen für andere Episoden")
        s.close()
        owner.close()
    finally:
        subprocess.run(["dropdb", "--if-exists", CHECK_DB], check=True)
    print("Abnahme M4", "bestanden" if failures == 0 else f"NICHT bestanden ({failures} Fehler)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
