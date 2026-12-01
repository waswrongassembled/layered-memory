#!/usr/bin/env python3
"""Testbed Phase 2: Wikidata-Strom (stream.jsonl) als Beobachtungen nach L0.

Jede Zeile des Stroms wird genau eine Beobachtung (docs/testbed-plan.md,
Phase 2). IDs sind deterministisch (uuid5), damit erneute Läufe und die
Vergleichsdatenbank lm_ref dieselben IDs erzeugen; bereits vorhandene
Beobachtungen werden übersprungen.

Aufruf:
  LM_DATA_DIR=~/layered-memory-data python testbed/load_l0.py [--db lm_testbed]
      [--until 2018-01-01T00:00:00Z]   # nur Zeilen mit timestamp < until
      [--dry-run]                       # nur abbilden und zählen
"""

import argparse
import json
import os
import sys
import uuid
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

SCOPE_PUBLIC = "00000000-0000-0000-0000-000000000001"
ACTOR_IMPORT = "00000000-0000-0000-0001-000000000001"
ID_NAMESPACE = uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0001")

TERMS = {
    "P1082": "place.population",
    "P2046": "place.area",
    "P17": "place.country",
    "P6": "place.head_of_government",
    "P2044": "place.elevation",
}

# Reihenfolge, in der Referenz-Eigenschaften die Herkunftslinie bestimmen.
# Annahme (open-questions #17): "stated in" und "publisher" benennen die
# Quelle am besten, eine URL nur über ihren Host, "imported from" ist eine
# schwache, aber eigene Linie.
LINEAGE_PRIORITY = [
    ("P248", "wd"),        # stated in
    ("P123", "wd"),        # publisher
    ("P854", "url"),       # reference URL → nur Host
    ("P143", "imported"),  # imported from Wikimedia project
    ("P4656", "imported"),  # Wikimedia import URL → nur Host
]
UNREFERENCED = "wikidata:unreferenced"  # ADR-0013

PRECISION_LEN = {9: 4, 10: 7, 11: 10}  # Jahr, Monat, Tag


def observation_id(row):
    key = f"{row['statement_id']}|{row['rev_id']}|{row['change']}"
    return str(uuid.uuid5(ID_NAMESPACE, key))


def _snak_value(snak):
    dv = snak.get("datavalue") or {}
    return dv.get("value")


def lineage_key(references):
    """Herkunftslinie aus der ersten Referenz; ohne Referenz eine gemeinsame Linie."""
    if not references:
        return UNREFERENCED
    snaks = references[0].get("snaks") or {}
    for prop, prefix in LINEAGE_PRIORITY:
        for snak in snaks.get(prop) or []:
            value = _snak_value(snak)
            if value is None:
                continue
            if isinstance(value, dict) and "id" in value:
                return f"{prefix}:{value['id']}"
            if isinstance(value, str):
                host = urlsplit(value).hostname
                if host:
                    return f"url:{host.lower().removeprefix('www.')}"
    first = next(iter(snaks), None)
    return f"ref:{first}" if first else UNREFERENCED


def point_in_time(qualifiers):
    """P585 als ISO-Präfix gemäß Genauigkeit (Jahr/Monat/Tag), sonst None."""
    for snak in (qualifiers or {}).get("P585") or []:
        value = _snak_value(snak)
        if not value:
            continue
        t = value["time"].lstrip("+")
        n = PRECISION_LEN.get(value.get("precision"))
        if n is None:
            return {"point_in_time": t, "precision": value.get("precision")}
        return {"point_in_time": t[:n]}
    return None


def map_row(row, previous_source):
    """Eine Stromzeile → Beobachtung (dict mit Spalten von observations).

    previous_source: ID der letzten aktuellen source-Beobachtung desselben
    Statements oder None.
    """
    removed = row["change"] == "removed"
    if removed and previous_source is None:
        raise ValueError(f"Entfernung ohne vorherige Beobachtung: {row['statement_id']}")
    payload = {
        "entity": row["entity"],
        "property": row["property"],
        "statement_id": row["statement_id"],
        "rev_id": row["rev_id"],
        "change": row["change"],
        "baseline": row.get("baseline", False),
        "rank": row.get("rank"),
        "snaktype": row.get("snaktype"),
        "value": row.get("value"),
        "qualifiers": row.get("qualifiers") or {},
        "reference_count": len(row.get("references") or []),
    }
    return {
        "id": observation_id(row),
        "scope_id": SCOPE_PUBLIC,
        "kind": "retraction" if removed else "source",
        "term_id": TERMS[row["property"]],
        "payload": payload,
        "conditions": point_in_time(row.get("qualifiers")) or {},
        "lineage_key": lineage_key(row.get("references")),
        "observed_at": row["timestamp"],
        "recorded_by": ACTOR_IMPORT,
        # geändert und entfernt überholen die vorige Beobachtung des Statements
        "supersedes_observation_id": previous_source,
    }


def map_stream(rows):
    """Strom → Beobachtungen in Stromreihenfolge, mit Überholungskette je Statement."""
    last_source = {}
    for row in rows:
        sid = row["statement_id"]
        obs = map_row(row, last_source.get(sid))
        if obs["kind"] == "retraction":
            last_source.pop(sid, None)
        else:
            last_source[sid] = obs["id"]
        yield row, obs


def read_stream(path):
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            yield json.loads(line)


INSERT_SQL = """
insert into observations (id, scope_id, kind, term_id, payload, conditions, lineage_key,
                          observed_at, recorded_by, supersedes_observation_id)
values (%(id)s, %(scope_id)s, %(kind)s, %(term_id)s, %(payload)s, %(conditions)s,
        %(lineage_key)s, %(observed_at)s, %(recorded_by)s, %(supersedes_observation_id)s)
on conflict (id) do nothing
"""


def load(conn, observations):
    from psycopg.types.json import Jsonb

    inserted = 0
    with conn.cursor() as cur:
        for obs in observations:
            params = dict(obs, payload=Jsonb(obs["payload"]), conditions=Jsonb(obs["conditions"]))
            cur.execute(INSERT_SQL, params)
            inserted += cur.rowcount
    return inserted


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    ap.add_argument("--stream", default=None)
    ap.add_argument("--until", default=None, help="nur Zeilen mit timestamp < until (ISO, UTC)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    data_dir = Path(os.environ.get("LM_DATA_DIR", "testbed/data")).expanduser()
    stream = Path(args.stream) if args.stream else data_dir / "stream.jsonl"

    selected, stats = [], Counter()
    for row, obs in map_stream(read_stream(stream)):
        # Kette über den ganzen Strom berechnen, dann erst abschneiden
        if args.until and row["timestamp"] >= args.until:
            continue
        selected.append(obs)
        stats[obs["kind"]] += 1
        stats["lineage:" + obs["lineage_key"].split(":")[0]] += 1

    print(f"{len(selected)} Beobachtungen abgebildet: " +
          ", ".join(f"{k}={v}" for k, v in sorted(stats.items())))
    if args.dry_run:
        return 0

    import psycopg

    with psycopg.connect(args.db) as conn:
        n = load(conn, selected)
        conn.commit()
    print(f"{n} neu eingefügt, {len(selected) - n} bereits vorhanden")
    return 0


if __name__ == "__main__":
    sys.exit(main())
