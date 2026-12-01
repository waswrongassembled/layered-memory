#!/usr/bin/env python3
"""Lokale Ansicht der Testbed-Datenbank als eine HTML-Datei (ohne Server).

Stufe 1 (nach Phase 2): Zeitachse der Beobachtungen, Stadt × Jahr,
Herkunftsstränge je Statement einer Stadt. Spätere Phasen ergänzen
Schichtgraph (L0 → L1 → L2) und Wellen je Abspielschritt.

Aufruf:
  python testbed/viz.py [--db lm_testbed] [--out $LM_DATA_DIR/viz/index.html]
  open ~/layered-memory-data/viz/index.html
"""

import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

QUERY = """
select o.id, o.kind, o.term_id, o.lineage_key, o.observed_at,
       o.supersedes_observation_id, o.conditions->>'point_in_time',
       o.payload->>'entity', o.payload->>'statement_id', (o.payload->>'rev_id')::bigint,
       o.payload->>'rank', o.payload->'value'->'value', o.payload->>'baseline',
       observation_is_current(o.id)
  from observations o
 order by o.observed_at, o.id
"""


def short_value(v):
    if isinstance(v, dict):
        if "amount" in v:
            unit = v.get("unit", "1").rsplit("/", 1)[-1]
            return v["amount"].lstrip("+") + ("" if unit == "1" else " " + unit)
        if "id" in v:
            return v["id"]
    return None if v is None else str(v)


def fetch(db):
    import psycopg

    with psycopg.connect(db) as conn, conn.cursor() as cur:
        cur.execute(QUERY)
        rows = cur.fetchall()
    obs = []
    for (oid, kind, term, lineage, observed_at, sup, pit, entity, sid, rev, rank, value,
         baseline, current) in rows:
        obs.append({
            "id": str(oid), "k": "r" if kind == "retraction" else "s",
            "t": term.split(".", 1)[1], "l": lineage,
            "at": observed_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sup": str(sup) if sup else None, "pit": pit, "e": entity,
            "sid": sid, "rev": rev, "rank": rank, "v": short_value(value),
            "b": baseline == "true", "cur": current,
        })
    return obs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    data_dir = Path(os.environ.get("LM_DATA_DIR", "testbed/data")).expanduser()
    ap.add_argument("--out", default=str(data_dir / "viz" / "index.html"))
    args = ap.parse_args(argv)

    entities = json.loads((HERE / "entities.json").read_text(encoding="utf-8"))
    labels = json.loads((HERE / "labels.json").read_text(encoding="utf-8"))
    data = {"observations": fetch(args.db), "entities": entities, "labels": labels}
    template = (HERE / "viz_template.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = template.replace("/*__DATA__*/null", payload)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"{len(data['observations'])} Beobachtungen → {out} ({out.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
