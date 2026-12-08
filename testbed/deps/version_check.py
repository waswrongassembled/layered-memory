#!/usr/bin/env python3
"""Check versions.py against the reference implementations (M11, ADR-0031).

Every distinct version string in the OSV export of an ecosystem (affected
versions and range events) is checked for
  - validity: None in Python  <=>  rejected by the reference
  - order: compare(a, b) for each version against its neighbours in the
    Python order and against random partners (fixed seed)
  - ranges (npm): in_ranges for the enumerated versions, the bounds and
    20 random versions of the export (fixed seed) per GHSA entry against
    node-semver's satisfies on the ranges as an npm range, with and without
    includePrerelease (reported; npm's own pre-release rule differs from
    OSV's plain order)
  - ranges (FriendsOfPHP): every COMPOSER range against Semver::satisfies
    on its constraint string, for 20 random Packagist versions per entry
  - ranges (Packagist): in_ranges for every enumerated version of an OSV
    entry against Composer's Semver::satisfies on the ranges written as a
    Composer constraint (the form GHSA takes them from); the OSV
    enumeration itself is reported, not used as the reference
against
  Packagist  PHP + Composer\\Semver (VersionParser::normalize, Comparator),
             loaded from the installed composer phar
  npm        node + the semver package bundled with npm (valid, compare)

Usage: python testbed/deps/version_check.py [--partners 20] [--out F]
Needs php, composer, node, npm on PATH and the OSV exports (osv.py).
"""

from __future__ import annotations

import argparse
import functools
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import osv  # noqa: E402
import versions  # noqa: E402

PHP = r"""
Phar::loadPhar($argv[1], 'composer.phar');
require 'phar://composer.phar/vendor/autoload.php';
use Composer\Semver\VersionParser; use Composer\Semver\Comparator;
$in = json_decode(stream_get_contents(STDIN), true); $vp = new VersionParser; $norm = [];
foreach ($in['versions'] as $v) {
  try { $n = $vp->normalize($v); $norm[$v] = str_starts_with($n, 'dev-') ? null : $n; }
  catch (Throwable $e) { $norm[$v] = null; }
}
$cmp = [];
foreach ($in['pairs'] as [$a, $b]) {
  $na = $norm[$a]; $nb = $norm[$b];
  $cmp[] = ($na === null || $nb === null) ? null
         : (Comparator::lessThan($na, $nb) ? -1 : (Comparator::equalTo($na, $nb) ? 0 : 1));
}
echo json_encode(['normalized' => $norm, 'compare' => $cmp]);
"""

PHP_RANGES = r"""
Phar::loadPhar($argv[1], 'composer.phar');
require 'phar://composer.phar/vendor/autoload.php';
use Composer\Semver\Semver;
$in = json_decode(stream_get_contents(STDIN), true); $out = [];
foreach ($in as [$v, $c]) {
  try { $out[] = Semver::satisfies($v, $c); } catch (Throwable $e) { $out[] = null; }
}
echo json_encode($out);
"""

NODE = r"""
const semver = require(process.argv[1]);
let buf = ''; process.stdin.on('data', d => buf += d); process.stdin.on('end', () => {
  const inp = JSON.parse(buf), valid = {};
  for (const v of inp.versions) valid[v] = semver.valid(v) !== null;
  const cmp = inp.pairs.map(([a, b]) => (valid[a] && valid[b]) ? semver.compare(a, b) : null);
  process.stdout.write(JSON.stringify({valid, compare: cmp}));
});
"""


def osv_versions(eco):
    out = set()
    for r in osv.records(eco):
        for a in r.get("affected", []):
            if a.get("package", {}).get("ecosystem") != eco:
                continue
            out.update(a.get("versions", []))
            for g in a.get("ranges", []):
                for ev in g.get("events", []):
                    out.update(str(v) for v in ev.values() if v != "0")
    return sorted(out)


def pairs_for(eco, vs, partners, seed):
    valid = [v for v in vs if versions.compare(eco, v, v) is not None]
    ordered = sorted(valid, key=functools.cmp_to_key(lambda a, b: versions.compare(eco, a, b)))
    pairs = list(zip(ordered, ordered[1:]))  # neighbours: the order itself
    rng = random.Random(seed)
    for v in vs:
        pairs += [(v, rng.choice(vs)) for _ in range(partners)]
    return pairs


def reference(eco, vs, pairs):
    payload = json.dumps({"versions": vs, "pairs": pairs})
    if eco == "Packagist":
        phar = str(Path(shutil.which("composer")).resolve())
        out = subprocess.run(["php", "-d", "memory_limit=4G", "-r", PHP, phar], input=payload,
                             capture_output=True, text=True, check=True).stdout
        d = json.loads(out)
        return {v: n is not None for v, n in d["normalized"].items()}, d["compare"], d["normalized"]
    npm_root = Path(shutil.which("npm")).resolve().parent.parent / "node_modules" / "semver"
    out = subprocess.run(["node", "-e", NODE, str(npm_root)], input=payload, capture_output=True, text=True,
                         check=True).stdout
    d = json.loads(out)
    return d["valid"], d["compare"], None


def check(eco, partners, seed):
    vs = osv_versions(eco)
    pairs = pairs_for(eco, vs, partners, seed)
    ref_valid, ref_cmp, ref_norm = reference(eco, vs, pairs)
    validity = [v for v in vs if (versions.compare(eco, v, v) is not None) != ref_valid[v]]
    norm = [v for v in vs if ref_norm is not None and ref_norm[v] is not None
            and versions.composer_normalize(v) != ref_norm[v]]
    order = [(a, b, versions.compare(eco, a, b), r) for (a, b), r in zip(pairs, ref_cmp)
             if versions.compare(eco, a, b) != r]
    return {"versions": len(vs), "pairs": len(pairs), "validity_mismatch": len(validity),
            "normalize_mismatch": len(norm), "order_mismatch": len(order),
            "examples": {"validity": validity[:10], "normalize": [(v, versions.composer_normalize(v), ref_norm[v])
                                                                  for v in norm[:10]] if ref_norm else [],
                         "order": order[:10]}}


def composer_constraint(ranges):
    """OSV ECOSYSTEM ranges as one Composer constraint (intervals joined by ||)."""
    parts = []
    for r in ranges:
        if r.get("type") != "ECOSYSTEM":
            continue
        lower = None
        for e in versions._sorted_events("Packagist", r.get("events", [])):
            (kind, raw), = e.items()
            if kind == "introduced":
                lower = ">=0.0.0-dev" if raw == "0" else f">={raw}"
            elif lower is not None and kind in ("fixed", "limit"):
                parts.append(f"{lower},<{raw}")
                lower = None
            elif lower is not None and kind == "last_affected":
                parts.append(f"{lower},<={raw}")
                lower = None
        if lower is not None:
            parts.append(lower)
    return " || ".join(parts) or None


def check_ranges():
    cases, enumerated_false = [], 0
    for r in osv.records("Packagist"):
        for a in r.get("affected", []):
            if a.get("package", {}).get("ecosystem") != "Packagist" or not a.get("ranges"):
                continue
            c = composer_constraint(a["ranges"])
            if c is None:
                continue
            for v in a.get("versions", []):
                if versions.composer_normalize(v) is None:
                    continue
                cases.append((v, c, versions.in_ranges("Packagist", v, a["ranges"])))
                enumerated_false += cases[-1][2] is False
    phar = str(Path(shutil.which("composer")).resolve())
    ref = json.loads(subprocess.run(["php", "-d", "memory_limit=4G", "-r", PHP_RANGES, phar],
                                    input=json.dumps([[v, c] for v, c, _ in cases]),
                                    capture_output=True, text=True, check=True).stdout)
    # None on both sides: Composer rejects the constraint, we report "cannot be evaluated"
    mismatch = [(v, c, ours, theirs) for (v, c, ours), theirs in zip(cases, ref) if ours != theirs]
    return {"cases": len(cases), "mismatch_vs_composer": len(mismatch),
            "osv_enumerated_but_not_affected_by_composer": enumerated_false, "examples": mismatch[:10], "composer_rejects_constraint": sum(m[3] is None for m in mismatch), "constraints": sorted({m[1] for m in mismatch})[:20]}


NODE_RANGES = r"""
const semver = require(process.argv[1]);
let buf = ''; process.stdin.on('data', d => buf += d); process.stdin.on('end', () => {
  const out = JSON.parse(buf).map(([v, r]) => {
    try { return [semver.satisfies(v, r), semver.satisfies(v, r, {includePrerelease: true})]; }
    catch (e) { return [null, null]; }
  });
  process.stdout.write(JSON.stringify(out));
});
"""


def npm_range(ranges):
    parts = []
    for r in ranges:
        if r.get("type") != "SEMVER":
            continue
        lower = None
        for e in versions._sorted_events("npm", r.get("events", [])):
            (kind, raw), = e.items()
            if kind == "introduced":
                lower = ">=0.0.0-0" if raw == "0" else f">={raw}"
            elif lower is not None and kind in ("fixed", "limit"):
                parts.append(f"{lower} <{raw}")
                lower = None
            elif lower is not None and kind == "last_affected":
                parts.append(f"{lower} <={raw}")
                lower = None
        if lower is not None:
            parts.append(lower)
    return " || ".join(parts) or None


def check_npm_ranges(sample=20, seed=20261208):
    pool = [v for v in osv_versions("npm") if versions.semver_parse(v) is not None]
    rng_ = random.Random(seed)
    cases = []
    for r in osv.records("npm"):
        if r["id"].startswith("MAL-"):
            continue  # malware entries: whole packages, ranges from 0
        for a in r.get("affected", []):
            if a.get("package", {}).get("ecosystem") != "npm" or not a.get("ranges"):
                continue
            rng = npm_range(a["ranges"])
            if rng is None:
                continue
            bounds = [str(x) for g in a["ranges"] for e in g.get("events", []) for x in e.values() if x != "0"]
            for v in set(a.get("versions", []) + bounds + rng_.sample(pool, sample)):
                if versions.semver_parse(v) is not None:
                    cases.append((v, rng, versions.in_ranges("npm", v, a["ranges"])))
    root = Path(shutil.which("npm")).resolve().parent.parent / "node_modules" / "semver"
    ref = json.loads(subprocess.run(["node", "-e", NODE_RANGES, str(root)],
                                    input=json.dumps([[v, r] for v, r, _ in cases]),
                                    capture_output=True, text=True, check=True).stdout)
    plain = [(v, r, o, t[0]) for (v, r, o), t in zip(cases, ref) if o != t[0]]
    incl = [(v, r, o, t[1]) for (v, r, o), t in zip(cases, ref) if o != t[1]]
    return {"cases": len(cases), "mismatch_vs_satisfies": len(plain),
            "mismatch_vs_satisfies_include_prerelease": len(incl),
            "examples": plain[:5], "examples_include_prerelease": incl[:5]}


def check_fop_ranges(sample=20, seed=20261208):
    import friendsofphp
    pool = [v for v in osv_versions("Packagist") if versions.composer_normalize(v) is not None]
    rng = random.Random(seed)
    cases = []
    for raw in friendsofphp.records():
        ranges = raw["affected"][0]["ranges"]
        if not ranges:
            continue
        constraint = " || ".join(",".join(f"{op}{v}" for op, v in r["constraints"]) for r in ranges)
        bounds = [v for r in ranges for _, v in r["constraints"]]
        for v in set(bounds + rng.sample(pool, sample)):
            if versions.composer_normalize(v) is not None:
                cases.append((v, constraint, versions.in_ranges("Packagist", v, ranges)))
    phar = str(Path(shutil.which("composer")).resolve())
    ref = json.loads(subprocess.run(["php", "-d", "memory_limit=4G", "-r", PHP_RANGES, phar],
                                    input=json.dumps([[v, c] for v, c, _ in cases]),
                                    capture_output=True, text=True, check=True).stdout)
    mismatch = [(v, c, o, t) for (v, c, o), t in zip(cases, ref) if o != t]
    return {"cases": len(cases), "mismatch_vs_composer": len(mismatch), "examples": mismatch[:10]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--partners", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261208)
    ap.add_argument("--ecosystems", nargs="*", default=list(osv.ECOSYSTEMS))
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    res = {e: check(e, args.partners, args.seed) for e in args.ecosystems}
    if "Packagist" in args.ecosystems:
        res["Packagist_ranges"] = check_ranges()
        res["FriendsOfPHP_ranges"] = check_fop_ranges()
    if "npm" in args.ecosystems:
        res["npm_ranges"] = check_npm_ranges()
    print(json.dumps(res, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=1) + "\n")
    ok = all(r["validity_mismatch"] == r["normalize_mismatch"] == r["order_mismatch"] == 0
             for e, r in res.items() if e in osv.ECOSYSTEMS)
    ok = ok and all(res.get(k, {}).get("mismatch_vs_composer", 0) == 0
                    for k in ("Packagist_ranges", "FriendsOfPHP_ranges"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
