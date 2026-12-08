#!/usr/bin/env python3
"""M11 acceptance (ADR-0031): dep.exposure against the package managers' own
audits, per configured lockfile at HEAD.

  composer audit --locked --format=json      (Packagist advisory database)
  npm audit --package-lock-only --json       (npm registry advisories)

The lockfile and its manifest (composer.json / package.json) are taken from
git HEAD into a temporary directory, so the working tree does not matter.
Both audits call their registry (network). A finding of an audit matches
when the exposure lists the same package with the same GHSA id or CVE; a
finding without either (FriendsOfPHP entries without CVE) by its title.
npm audit's indirect entries (a package vulnerable only through a
dependency) are not advisories and are not compared.

Reported per lockfile: audit findings, matched, missed by us (with the
advisory ids), extra in ours (advisory groups the audit does not report for
that package), and package-level agreement.

Usage: python testbed/deps/audit_compare.py --db dbname=lm_deps --config projects.json [--out F]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import lockfiles  # noqa: E402

MANIFEST = {"composer.lock": "composer.json", "package-lock.json": "package.json"}


def audit(repo, path):
    name = Path(path).name
    with tempfile.TemporaryDirectory() as tmp:
        for f in (path, str(Path(path).with_name(MANIFEST[name]))):
            (Path(tmp) / Path(f).name).write_text(lockfiles.git(repo, "show", f"HEAD:{f}"))
        if name == "composer.lock":
            r = subprocess.run(["composer", "audit", "--locked", "--format=json", "--no-interaction"], cwd=tmp,
                               capture_output=True, text=True)
            data = json.loads(r.stdout)
            out = []
            for pkg, items in (data.get("advisories") or {}).items():
                for a in items:
                    ids = {s["remoteId"] for s in a.get("sources", []) if s.get("remoteId", "").startswith("GHSA-")}
                    if a.get("cve"):
                        ids.add(a["cve"])
                    out.append({"package": pkg.lower(), "id": a["advisoryId"], "ids": sorted(ids),
                                "title": a.get("title"), "severity": a.get("severity")})
            return out
        r = subprocess.run(["npm", "audit", "--package-lock-only", "--json"], cwd=tmp, capture_output=True, text=True)
        data = json.loads(r.stdout)
        out, seen = [], set()
        for v in (data.get("vulnerabilities") or {}).values():
            for via in v.get("via", []):
                if not isinstance(via, dict):
                    continue  # indirect: vulnerable through a dependency
                ghsa = via.get("url", "").rstrip("/").rsplit("/", 1)[-1]
                key = (via["name"], ghsa)
                if key in seen:
                    continue
                seen.add(key)
                out.append({"package": via["name"], "id": ghsa, "ids": [ghsa] if ghsa.startswith("GHSA-") else [],
                            "severity": via.get("severity")})
        return out


def exposure(conn, entity):
    with conn.cursor() as cur:
        cur.execute("""select cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'dep.exposure' and c.subject = %s and cv.status in ('active','contested')""",
                    (entity,))
        r = cur.fetchone()
        return r[0] if r else None


def compare(findings, value):
    groups = [(g, {p["name"].lower() for p in g["packages"]}, set(g["ids"]) | set(g["aliases"]))
              for g in value["exposed"]]
    matched, missed = [], []
    used = set()
    for f in findings:
        # by GHSA id or CVE; an audit finding without either (FriendsOfPHP only) by its title
        hit = [i for i, (g, pkgs, ids) in enumerate(groups) if f["package"] in pkgs
               and (ids & set(f["ids"]) or (not f["ids"] and f.get("title") and f["title"] == g.get("summary")))]
        (matched if hit else missed).append(f)
        used.update((i, f["package"]) for i in hit)
    extra = [{"vuln": g["vuln"], "ids": g["ids"], "packages": sorted(p for p in pkgs if (i, p) not in used)}
             for i, (g, pkgs, _) in enumerate(groups) if any((i, p) not in used for p in pkgs)]
    audit_pkgs = {f["package"] for f in findings}
    our_pkgs = {p for _, pkgs, _ in groups for p in pkgs}
    unevaluable = {p["name"].lower() for g in value["unevaluable"] for p in g["packages"]}
    return {"audit_findings": len(findings), "matched": len(matched), "missed": len(missed),
            "missed_examples": missed[:10], "missed_unevaluable_package": sum(f["package"] in unevaluable for f in missed),
            "extra_groups": len(extra), "extra_examples": extra[:10],
            "packages": {"audit": len(audit_pkgs), "ours": len(our_pkgs), "both": len(audit_pkgs & our_pkgs),
                         "only_audit": sorted(audit_pkgs - our_pkgs), "only_ours": sorted(our_pkgs - audit_pkgs)}}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default="dbname=lm_deps")
    ap.add_argument("--config")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    cfg = lockfiles.load_config(Path(args.config) if args.config else None)
    import psycopg
    res = {}
    with psycopg.connect(args.db) as conn:
        for p in cfg["projects"]:
            for path in lockfiles.tracked_lockfiles(p["path"]):
                value = exposure(conn, f"{p['key']}/{path}")
                if value is None:
                    res[f"{p['key']}/{path}"] = {"error": "no exposure claim"}
                    continue
                res[f"{p['key']}/{path}"] = compare(audit(p["path"], path), value)
    print(json.dumps(res, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
