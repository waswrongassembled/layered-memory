#!/usr/bin/env python3
"""Domain 2, fetch part 2: advisory history from the two advisory databases.

OSV exports are snapshots without history (ADR-0023). The history comes
from the git repositories the OSV entries are published from:

  pypa   github.com/pypa/advisory-database   (PYSEC-*, YAML, full clone)
  ghsa   github.com/github/advisory-database (GHSA-*, JSON, github-reviewed
         only; blobless partial clone, blobs fetched in batches)

Clones live in $LM_DATA_DIR/security/repos/{pypa,ghsa}. The current OSV
PyPI export only tells which GHSA files concern PyPI.

Output $LM_DATA_DIR/security/advisories.jsonl, one row per advisory
version: the state at the window start (if the advisory existed) and every
change inside the window, ordered by commit time. Each record is reduced to
id, aliases, published, modified, withdrawn, severity and the PyPI entries
of `affected`; free text, references and credits (names of people) are
dropped.

Run after pypi.py (needs releases.jsonl for the set of packages).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import zipfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402
import resolve  # noqa: E402

import requests  # noqa: E402
import yaml  # noqa: E402

OSV_ZIP = "https://osv-vulnerabilities.storage.googleapis.com/PyPI/all.zip"
REPOS = {"pypa": "vulns/", "ghsa": "advisories/github-reviewed/"}
LINEAGE = {"pypa": "osv:pypa", "ghsa": "osv:ghsa"}


def sec_dir() -> Path:
    return fetch.data_dir() / "security"


def git(repo, *args, input=None, lazy=True):
    """lazy=False: a missing blob in the partial clone is reported, not
    fetched one by one (GIT_NO_LAZY_FETCH)."""
    env = None if lazy else dict(os.environ, GIT_NO_LAZY_FETCH="1")
    return subprocess.run(["git", "-C", str(sec_dir() / "repos" / repo), *args], input=input,
                           capture_output=True, check=True, env=env).stdout


def osv_pypi_ids():
    """IDs in the current OSV PyPI export (to select GHSA files)."""
    path = sec_dir() / "osv-PyPI-all.zip"
    if not path.exists():
        if fetch.offline():
            sys.exit("osv-PyPI-all.zip missing and LM_OFFLINE=1")
        ua = fetch.Client().session.headers["User-Agent"]
        r = requests.get(OSV_ZIP, headers={"User-Agent": ua}, timeout=300)
        r.raise_for_status()
        path.write_bytes(r.content)
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as z:
        return {Path(n).stem for n in z.namelist()}


def utc(stamp):
    return datetime.fromisoformat(stamp).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def history(repo):
    """→ {advisory id: [(commit time, blob oid or None for deleted)]} oldest first."""
    raw = git(repo, "log", "--raw", "--no-abbrev", "--no-renames", "--format=C %H %cI",
              "--", REPOS[repo]).decode()
    out = defaultdict(list)
    when = None
    for line in raw.splitlines():
        if line.startswith("C "):
            # commit times carry the committer's offset; compare in UTC
            when = utc(line.split()[2])
        elif line.startswith(":"):
            meta, path = line.split("\t", 1)
            parts = meta.split()
            stem = Path(path).stem
            if not path.endswith((".json", ".yaml")):
                continue
            out[stem].append((when, None if parts[4] == "D" else parts[3]))
    for v in out.values():
        v.sort(key=lambda x: (x[0], x[1] is not None))  # a move in one commit: delete before add
    return out


def fetch_blobs(repo, oids):
    """Partial clone: fetch missing blobs in batches."""
    oids = sorted(set(oids))
    have = git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype)",
               input="\n".join(oids).encode() + b"\n", lazy=False).decode()
    missing = [ln.split()[0] for ln in have.splitlines() if ln.endswith("missing")]
    for i in range(0, len(missing), 500):
        git(repo, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "-q", "--no-tags",
            "--no-write-fetch-head", "--filter=blob:none", "--stdin", "origin",
            input="\n".join(missing[i:i + 500]).encode() + b"\n")
    return len(missing)


def read_blobs(repo, oids):
    """→ {oid: bytes} via one cat-file --batch."""
    oids = sorted(set(oids))
    out, data = {}, git(repo, "cat-file", "--batch", input="\n".join(oids).encode() + b"\n")
    pos = 0
    for oid in oids:
        nl = data.index(b"\n", pos)
        header = data[pos:nl].decode().split()
        size = int(header[2])
        out[oid] = data[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
    return out


def reduce(record):
    affected = []
    for a in record.get("affected") or []:
        pkg = a.get("package") or {}
        if pkg.get("ecosystem") != "PyPI":
            continue
        affected.append({"package": resolve.canonical(pkg["name"]),
                         "ranges": [r for r in a.get("ranges") or [] if r.get("type") == "ECOSYSTEM"],
                         "versions": a.get("versions") or []})
    severity = (record.get("database_specific") or {}).get("severity")
    return {"id": record["id"], "aliases": sorted(record.get("aliases") or []),
            "published": record.get("published"), "modified": record.get("modified"),
            "withdrawn": record.get("withdrawn"),
            "severity": severity.upper() if isinstance(severity, str) else None,
            "cvss": [s for s in record.get("severity") or [] if s.get("type", "").startswith("CVSS")],
            "affected": affected}


def parse(repo, blob):
    text = blob.decode()
    # BaseLoader: every scalar stays a string (safe_load turns version 1.10 into 1.1)
    return yaml.load(text, Loader=yaml.BaseLoader) if repo == "pypa" else json.loads(text)


def versions_to_emit(versions):
    """State at the window start (if present) and every change inside the window."""
    before = [v for v in versions if v[0] < resolve.WINDOW_START]
    inside = [v for v in versions if resolve.WINDOW_START <= v[0] < resolve.WINDOW_END]
    out = []
    if before and before[-1][1] is not None:
        out.append(before[-1])
    for v in inside:
        if v[1] is None and not out:
            continue  # deleted before it was ever seen
        out.append(v)
    return out


def main():
    packages = set()
    with open(sec_dir() / "releases.jsonl") as fh:
        for line in fh:
            packages.add(json.loads(line)["package"])
    pypi_ids = osv_pypi_ids()
    rows = []
    stats = {}
    for repo in REPOS:
        hist = history(repo)
        if repo == "ghsa":
            hist = {k: v for k, v in hist.items() if k in pypi_ids}
        emit = {k: versions_to_emit(v) for k, v in hist.items()}
        oids = [o for v in emit.values() for _, o in v if o]
        fetched = fetch_blobs(repo, oids) if repo == "ghsa" else 0
        blobs = read_blobs(repo, oids)
        kept = unparsable = 0
        for adv_id, versions in emit.items():
            recs = []
            for t, o in versions:
                if o is None:
                    recs.append((t, None))
                    continue
                try:
                    rec = parse(repo, blobs[o])
                    recs.append((t, reduce(rec)))
                except (ValueError, KeyError, TypeError, AttributeError, yaml.YAMLError):
                    unparsable += 1  # broken or non-OSV file version: skipped, counted

            touched = {a["package"] for _, r in recs if r for a in r["affected"]}
            if not touched & packages:
                continue
            kept += 1
            for t, r in recs:
                rows.append({"source": repo, "lineage": LINEAGE[repo], "advisory": adv_id,
                             "committed_at": t, "change": "deleted" if r is None else "state",
                             "record": r})
        stats[repo] = {"advisories_in_repo": len(hist), "advisories_kept": kept,
                       "blobs": len(set(oids)), "blobs_fetched": fetched,
                       "unparsable_versions": unparsable}
    rows.sort(key=lambda r: (r["committed_at"], r["source"], r["advisory"]))
    with open(sec_dir() / "advisories.jsonl", "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
    stats["rows"] = len(rows)
    stats["rows_baseline"] = sum(1 for r in rows if r["committed_at"] < resolve.WINDOW_START)
    (sec_dir() / "advisories-survey.json").write_text(json.dumps(stats, indent=1) + "\n")
    fetch.log(json.dumps(stats))


if __name__ == "__main__":
    main()
