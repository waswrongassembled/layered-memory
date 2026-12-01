#!/usr/bin/env python3
"""Rollout eines Ableiters über den Bestand (open-questions #22, ADR-0020).

Ablauf für eine neue Version:
  1. Version als Schatten registrieren (derivers.status = 'shadow')
  2. rollout.py enqueue NAME@VER    → Jobs 'rollout' für alle Eingaben
  3. Worker laufen lassen           → nur shadow_diff, aktive Aussagen bleiben
  4. rollout.py diffs NAME@VER      → Abweichungen prüfen
  5. rollout.py promote NAME@VER    → aktiv, alte Version stillgelegt
  6. rollout.py enqueue NAME@VER    → zweiter Durchlauf schreibt Versionen
Neuer Ableiter ohne Vorgänger: direkt aktiv registrieren, nur Schritt 2.

Aufruf: python testbed/rollout.py [--db dbname=lm_testbed] {enqueue,promote,diffs} NAME@VER
"""

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import derivers as dv  # noqa: E402


def deriver_id(conn, spec):
    name, _, version = spec.partition("@")
    with conn.cursor() as cur:
        cur.execute("select id from derivers where name = %s and version = %s", (name, version or "1"))
        row = cur.fetchone()
    if row is None:
        raise SystemExit(f"unbekannter Ableiter {spec}")
    return row[0]


def enqueue(conn, did, scope=dv.SCOPE_PUBLIC):
    with conn.cursor() as cur:
        cur.execute("select enqueue_rollout(%s, %s)", (did, scope))
        n = cur.fetchone()[0]
    conn.commit()
    return n


def promote(conn, did):
    with conn.cursor() as cur:
        cur.execute("select promote_deriver(%s)", (did,))
    conn.commit()


def diffs(conn, spec):
    with conn.cursor() as cur:
        cur.execute("""select details->>'subject', details->>'term', details->'shadow_value',
                              details->'active_value', details->>'shadow_status', details->>'active_status'
                         from review_items where kind = 'shadow_diff' and details->>'shadow_deriver' = %s
                        order by 2, 1""", (spec,))
        return [dict(zip(("subject", "term", "shadow_value", "active_value", "shadow_status",
                          "active_status"), r)) for r in cur.fetchall()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    ap.add_argument("action", choices=["enqueue", "promote", "diffs"])
    ap.add_argument("deriver", help="NAME@VERSION, z. B. population_density@2")
    args = ap.parse_args(argv)
    import psycopg
    with psycopg.connect(args.db) as conn:
        did = deriver_id(conn, args.deriver)
        if args.action == "enqueue":
            print(f"{enqueue(conn, did)} Rollout-Jobs für {args.deriver}")
        elif args.action == "promote":
            promote(conn, did)
            print(f"{args.deriver} aktiv, ältere Versionen stillgelegt")
        else:
            for d in diffs(conn, args.deriver):
                print(json.dumps(d, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
