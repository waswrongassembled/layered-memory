#!/usr/bin/env python3
"""Domain 2: cross-check the final replay state against the OSV API (ADR-0023).

The OSV API only serves the current state, so this compares only the end of
the replay. For a random sample of release versions (seeded), it asks
`POST https://api.osv.dev/v1/query` for the vulnerabilities of that version
and compares it with the current `pkg.affected` claims. A group matches an
OSV entry if they share an id or alias (OSV merges aliases from sources we
do not read). Expected differences, reported separately:
  - MAL-* (malicious packages) are not in our sources;
  - advisories changed after the window end (2026-12-01).
Responses are cached in $LM_DATA_DIR/security/osv-api/.

Usage: python testbed/security/crosscheck.py [--db dbname=lm_security] [--n 200] [--seed 7]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import fetch  # noqa: E402

API = "https://api.osv.dev/v1/query"


def query(session, package, version, cache):
    body = {"package": {"name": package, "ecosystem": "PyPI"}, "version": version}
    path = cache / (hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() + ".json")
    if path.exists():
        return json.loads(path.read_text())
    if fetch.offline():
        raise RuntimeError(f"not cached: {package} {version}")
    vulns, token = [], None
    while True:
        time.sleep(1.0)  # one request per second
        r = session.post(API, json=dict(body, **({"page_token": token} if token else {})), timeout=60)
        r.raise_for_status()
        data = r.json()
        vulns += [{"id": v["id"], "aliases": v.get("aliases", []), "modified": v.get("modified")}
                  for v in data.get("vulns", [])]
        token = data.get("next_page_token")
        if not token:
            break
    path.write_text(json.dumps(vulns))
    return vulns


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_security"))
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)

    import psycopg
    session = fetch.Client().session
    cache = fetch.data_dir() / "security" / "osv-api"
    cache.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(args.db) as conn, conn.cursor() as cur:
        cur.execute("""select payload->>'entity' from observations o where term_id = 'pkg.release'
                         and kind = 'source' and observation_is_current(o.id) order by 1""")
        nodes = [r[0] for r in cur.fetchall()]
        # half the sample from versions we consider affected, half at random
        cur.execute("""select distinct c.subject from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'pkg.affected' and cv.status in ('active','contested') order by 1""")
        affected_nodes = [r[0] for r in cur.fetchall()]
        rng = random.Random(args.seed)
        sample = sorted(set(rng.sample(affected_nodes, min(args.n // 2, len(affected_nodes)))
                            + rng.sample(nodes, min(args.n // 2, len(nodes)))))
        agree = disagree = 0
        details = []
        for n in sample:
            package, version = derive.split_node(n)
            cur.execute("""select c.conditions->>'vuln' from claims c join claim_versions cv on cv.claim_id = c.id
                            where c.term_id = 'pkg.affected' and c.subject = %s
                              and cv.status in ('active','contested')""", (n,))
            ours = {r[0] for r in cur.fetchall()}
            # our group -> all ids and aliases of its advisories (alias closure)
            advs = derive.advisories_for(conn, package)
            label = derive.alias_groups(advs)
            ids = {g: set() for g in ours}
            for a in advs:
                if label[a["id"]] in ids:
                    ids[label[a["id"]]].update(derive.record_ids(a["payload"]["record"]))
            # OSV merges aliases from further sources: same vulnerability if any id is shared
            api = [v for v in query(session, package, version, cache) if not v["id"].startswith("MAL-")]
            osv_ids = [(v, {v["id"], *v["aliases"]}) for v in api]
            only_ours = {g for g in ours if not any(ids[g] & s for _, s in osv_ids)}
            only_theirs = {v["id"] for v, s in osv_ids if not any(s & x for x in ids.values())}
            late = {v["id"] for v in api if (v.get("modified") or "") >= "2026-12-01"}
            explained = only_theirs <= late and not only_ours
            if not only_ours and not only_theirs:
                agree += 1
            else:
                disagree += 1
                details.append({"node": n, "only_ours": sorted(only_ours), "only_osv": sorted(only_theirs),
                                "explained_by_later_change": explained})
    result = {"sample": len(sample), "agree": agree, "disagree": disagree,
              "disagree_unexplained": sum(1 for d in details if not d["explained_by_later_change"]),
              "details": details[:50]}
    out = fetch.data_dir() / "security" / "crosscheck.json"
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "details"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
