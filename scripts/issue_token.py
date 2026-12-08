#!/usr/bin/env python3
"""Issue, list or revoke access tokens for the MCP server (schema/027, ADR-0030).

The plain token is printed once and never stored; keep it out of the
repository, logs and chats (e.g. in a file with mode 600).

  python scripts/issue_token.py --db dbname=lm_pool --scope project:memderive-tripops_w1 \\
         --actor testbed-agent --label "my laptop" [--ttl-days 30] [--capability ingest]
  python scripts/issue_token.py --db dbname=lm_pool --list
  python scripts/issue_token.py --db dbname=lm_pool --revoke <token id>
"""

import argparse
import sys

import psycopg


def resolve(cur, table, column, value):
    cur.execute(f"select id from {table} where id::text = %s or {column} = %s", (value, value))
    rows = cur.fetchall()
    if len(rows) != 1:
        sys.exit(f"{table}: {value!r} matches {len(rows)} rows")
    return rows[0][0]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dbname=lm_pool")
    ap.add_argument("--scope", help="scope id or name")
    ap.add_argument("--actor", help="actor id or display name")
    ap.add_argument("--label")
    ap.add_argument("--ttl-days", type=int, default=90)
    ap.add_argument("--capability", action="append", default=[], choices=["ingest"],
                    help="ingest: may record raw data (record_observation) into a project scope")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--revoke")
    args = ap.parse_args(argv)
    with psycopg.connect(args.db, autocommit=True) as conn, conn.cursor() as cur:
        if args.list:
            cur.execute("""select t.id, t.label, s.name, a.display_name, t.capabilities, t.expires_at, t.revoked_at,
                                  t.last_used_at
                             from access_tokens t join scopes s on s.id = t.scope_id
                             join actors a on a.id = t.actor_id order by t.created_at""")
            for r in cur.fetchall():
                print(" | ".join("" if x is None else str(x) for x in r))
            return 0
        if args.revoke:
            cur.execute("select revoke_access_token(%s)", (args.revoke,))
            print("revoked" if cur.fetchone()[0] else "not found or already revoked")
            return 0
        if not (args.scope and args.actor and args.label):
            ap.error("--scope, --actor and --label are required to issue a token")
        scope = resolve(cur, "scopes", "name", args.scope)
        actor = resolve(cur, "actors", "display_name", args.actor)
        cur.execute("select issue_access_token(%s, %s, %s, make_interval(days => %s), %s)",
                    (actor, scope, args.label, args.ttl_days, args.capability))
        print(cur.fetchone()[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
