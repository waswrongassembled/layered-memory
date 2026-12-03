#!/usr/bin/env python3
"""Domain 2 end-to-end smoke test on a tiny synthetic data set (no network).

Graph: app -> lib -> base, lib <-> plug (cycle), other -> base.
Advisories on base: GHSA (HIGH, < 2.0) and PYSEC for the same CVE with a
wider range (< 2.1) -> contested for base 2.0; later the GHSA entry is
withdrawn, and base 2.1 is released.

A GHSA entry on `other` without aliases is later linked to a CVE by a
PyPA entry: the two groups merge into one.

Checks: every replay step loss-free with provenance; vulnerability paths
through the cycle; the withdrawn advisory removes exactly the claims it
supported; safe_upgrade for the root `app`.

Creates and drops the database lm_sec_smoke and a temporary data dir.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
DB = "lm_sec_smoke"

RELEASES = [  # package, version, uploaded, requires_dist
    ("base", "1.0", "2024-01-01T00:00:00Z", []),
    ("base", "2.0", "2024-06-01T00:00:00Z", []),
    ("plug", "1.0", "2024-01-01T00:00:00Z", ["lib>=1"]),
    ("lib", "1.0", "2024-01-01T00:00:00Z", ["base>=1", "plug"]),
    ("app", "1.0", "2024-02-01T00:00:00Z", ["lib"]),
    ("app", "1.1", "2024-12-05T00:00:00Z", ["lib", 'colorama; sys_platform == "win32"']),
    ("other", "1.0", "2024-03-01T00:00:00Z", ["base<2"]),
    ("base", "2.1", "2024-12-10T00:00:00Z", []),
]


def adv(source, ident, at, ranges, severity=None, withdrawn=None, aliases=("CVE-2024-0001",), package="base"):
    rec = {"id": ident, "aliases": list(aliases), "published": at, "modified": at,
           "withdrawn": withdrawn, "severity": severity, "cvss": [],
           "affected": [{"package": package, "versions": [],
                         "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": ranges}]}]}]}
    return {"source": source, "lineage": f"osv:{source}", "advisory": ident, "committed_at": at,
            "change": "state", "record": rec}


ADVISORIES = [
    adv("ghsa", "GHSA-aaaa-bbbb-cccc", "2024-11-01T00:00:00Z", "2.0", "HIGH"),
    adv("pypa", "PYSEC-2024-1", "2024-12-03T00:00:00Z", "2.1"),
    adv("ghsa", "GHSA-aaaa-bbbb-cccc", "2024-12-07T00:00:00Z", "2.0", "HIGH", withdrawn="2024-12-07T00:00:00Z"),
    # alias closure: GHSA without alias, later a PyPA entry links it to a CVE -> one group
    adv("ghsa", "GHSA-zzzz-yyyy-xxxx", "2024-11-02T00:00:00Z", "9", "LOW", aliases=(), package="other"),
    adv("pypa", "PYSEC-2024-2", "2024-12-04T00:00:00Z", "9", aliases=("CVE-2024-0002", "GHSA-zzzz-yyyy-xxxx"),
        package="other"),
]


def sh(*cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def main():
    py = sys.executable
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "security"
        d.mkdir()
        with open(d / "releases.jsonl", "w") as fh:
            for p, v, at, reqs in sorted(RELEASES, key=lambda r: r[2]):
                fh.write(json.dumps({"package": p, "version": v, "uploaded": at, "requires_python": None,
                                     "requires_dist": reqs}) + "\n")
        with open(d / "advisories.jsonl", "w") as fh:
            for a in ADVISORIES:
                fh.write(json.dumps(a) + "\n")
        roots = Path(tmp) / "roots.json"
        roots.write_text(json.dumps({"packages": ["app"]}))

        sh("dropdb", "--if-exists", DB)
        sh("createdb", DB)
        for f in sorted((REPO / "schema").glob("*.sql")) + [HERE / "ontology.sql"]:
            sh("psql", "-q", "-v", "ON_ERROR_STOP=1", "-d", DB, "-f", str(f))
        env = dict(os.environ, LM_DATA_DIR=tmp, LM_OFFLINE="1")
        out = Path(tmp) / "run.csv"
        code = (f"import sys; sys.path.insert(0, {str(HERE)!r}); import derive; "
                f"derive.ROOTS.clear(); derive.ROOTS.update({{'app'}}); import replay; "
                f"sys.exit(replay.main(['--db', 'dbname={DB}', '--limit-steps', '12', '--out', {str(out)!r}]))")
        r = subprocess.run([py, "-c", code], env=env, capture_output=True, text=True)
        print(r.stdout[-3000:], r.stderr[-3000:])
        assert r.returncode == 0, "replay failed"
        rows = list(csv.DictReader(out.open()))
        assert rows and all(x["loss_free"] == "True" and x["provenance"] == "True" and x["failed"] == "0"
                            for x in rows), "a step is not loss-free / grounded / has failed jobs"

        import psycopg
        with psycopg.connect(f"dbname={DB}") as conn, conn.cursor() as cur:
            def claim(term, subject, cond="{}"):
                cur.execute("""select cv.value, cv.status from claims c join claim_versions cv on cv.claim_id = c.id
                                where c.term_id = %s and c.subject = %s and c.conditions = %s::jsonb
                                  and cv.status in ('active','contested','stale')""", (term, subject, cond))
                return cur.fetchone()

            v = claim("pkg.vulnerable", "app@1.1")[0]
            # after the withdrawal only PYSEC (< 2.1) remains; base resolved to 2.1 for lib -> clean
            assert v["vulns"] == {}, v
            assert claim("pkg.vulnerable", "plug@1.0")[0]["vulns"] == {}
            # other pins base<2 -> base 1.0, affected by PYSEC
            o = claim("pkg.vulnerable", "other@1.0")[0]
            assert o["vulns"]["CVE-2024-0001"]["path"] == ["other@1.0", "base@1.0"], o
            assert o["vulns"]["CVE-2024-0001"]["severity"] == "UNKNOWN", o
            assert set(o["vulns"]) == {"CVE-2024-0001", "CVE-2024-0002"}, o
            # merged alias group: one claim under the CVE, the GHSA-only claim retracted
            m = claim("pkg.affected", "other@1.0", '{"vuln": "CVE-2024-0002"}')
            assert m is not None and m[0]["advisories"] == ["GHSA-zzzz-yyyy-xxxx", "PYSEC-2024-2"], m
            assert claim("pkg.affected", "other@1.0", '{"vuln": "GHSA-zzzz-yyyy-xxxx"}') is None
            cur.execute("""select count(*) from claims c join claim_versions cv on cv.claim_id = c.id
                            where c.subject = 'other@1.0' and c.conditions = '{"vuln": "GHSA-zzzz-yyyy-xxxx"}'
                              and cv.status = 'retracted'""")
            assert cur.fetchone()[0] == 1, "GHSA-only group was not retracted"
            a = claim("pkg.affected", "base@2.0", '{"vuln": "CVE-2024-0001"}')
            assert a is not None and a[0]["advisories"] == ["PYSEC-2024-1"], a
            # base 2.1 makes every app version clean again; before that an upgrade was needed
            s = claim("pkg.safe_upgrade", "app")[0]
            assert s["upgrade_needed"] is False, s
            cur.execute("""select cv.value from claim_versions cv join claims c on c.id = cv.claim_id
                            where c.term_id = 'pkg.safe_upgrade' and c.subject = 'app' order by cv.version""")
            history = [r[0] for r in cur.fetchall()]
            assert any(h["upgrade_needed"] for h in history), history

            # history: while GHSA was valid, base 2.0 was contested (PYSEC says affected, GHSA not)
            cur.execute("""select count(*) from claim_versions cv join claims c on c.id = cv.claim_id
                            where c.term_id = 'pkg.affected' and c.subject = 'base@2.0'
                              and cv.status in ('contested','superseded','retracted')
                              and exists (select 1 from claim_inputs ci where ci.claim_version_id = cv.id
                                           and ci.role = 'contradicts')""")
            assert cur.fetchone()[0] >= 1, "no contested version for base@2.0"
            # cycle: lib and plug depend on each other's resolved claims, not on each other's vulnerable claim
            cur.execute("""select count(*) from claim_inputs ci
                             join claim_versions cv on cv.id = ci.claim_version_id
                             join claims c on c.id = cv.claim_id
                             join claim_versions iv on iv.id = ci.input_claim_version_id
                             join claims ic on ic.id = iv.claim_id
                            where c.term_id = 'pkg.vulnerable' and ic.term_id = 'pkg.vulnerable'
                              and c.subject in ('lib@1.0','plug@1.0') and ic.subject in ('lib@1.0','plug@1.0')""")
            assert cur.fetchone()[0] == 0, "claim cycle between lib and plug"
            cur.execute("select max(depth) from jobs")
            print("max job depth", cur.fetchone()[0])
        sh("dropdb", DB)
    print("security smoke test passed")


if __name__ == "__main__":
    main()
