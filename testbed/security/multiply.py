#!/usr/bin/env python3
"""Domain 2 bottleneck measurement: multiply the data set k-fold (roadmap M7).

Copy i (1..k-1) renames every package of the data set to `<name>-x<i>`
(requirements are rewritten, packages outside the set stay shared) and
every advisory to `<id>-x<i>` with suffixed aliases, so copies have their
own vulnerability groups. Copy 0 is the original. The copies are
independent graphs with the same shape and timing, so per-step work grows
k-fold while the change pattern stays real.

Output: $LM_DATA_DIR/security-x<k>/security/{releases,advisories}.jsonl and
roots.json; run the replay with LM_DATA_DIR=$LM_DATA_DIR/security-x<k> and
LM_SECURITY_ROOTS pointing at that roots.json.

Usage: python testbed/security/multiply.py 10
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402
from packaging.requirements import InvalidRequirement, Requirement  # noqa: E402

import resolve  # noqa: E402


def suffix(name, i):
    # must survive name canonicalization (PEP 503 folds "--" into "-")
    return name if i == 0 else f"{name}-x{i}"


def rename_requirement(line, names, i):
    try:
        req = Requirement(line)
    except InvalidRequirement:
        return line
    if resolve.canonical(req.name) in names:
        req.name = suffix(resolve.canonical(req.name), i)
    return str(req)


def main(k):
    src = fetch.data_dir() / "security"
    dst = fetch.data_dir() / f"security-x{k}" / "security"
    dst.mkdir(parents=True, exist_ok=True)
    releases = [json.loads(line) for line in open(src / "releases.jsonl")]
    advisories = [json.loads(line) for line in open(src / "advisories.jsonl")]
    names = {r["package"] for r in releases}
    roots = json.loads((HERE / "roots.json").read_text())["packages"]

    with open(dst / "releases.jsonl", "w") as fh:
        for i in range(k):
            for r in releases:
                reqs = r["requires_dist"]
                fh.write(json.dumps(dict(r, package=suffix(r["package"], i),
                                         requires_dist=None if reqs is None else
                                         [rename_requirement(x, names, i) for x in reqs])) + "\n")
    rows = []
    for i in range(k):
        for a in advisories:
            rec = a["record"]
            if rec is not None:
                rec = dict(rec, id=suffix(rec["id"], i), aliases=[suffix(x, i) for x in rec["aliases"]],
                           affected=[dict(x, package=suffix(x["package"], i)) for x in rec["affected"]])
            rows.append(dict(a, advisory=suffix(a["advisory"], i), record=rec))
    rows.sort(key=lambda r: (r["committed_at"], r["source"], r["advisory"]))
    with open(dst / "advisories.jsonl", "w") as fh:
        for r in rows:
            fh.write(json.dumps(r, sort_keys=True) + "\n")
    (dst / "roots.json").write_text(json.dumps({"packages": [suffix(p, i) for i in range(k) for p in roots]}))
    copies = {suffix(n, i) for i in range(k) for n in names}
    assert len(copies) == len(names) * k, "copy names collide"
    assert all(resolve.canonical(c) == c for c in copies), "copy names are not canonical"
    print(json.dumps({"k": k, "releases": len(releases) * k, "advisory_rows": len(rows), "dir": str(dst.parent)}))


if __name__ == "__main__":
    main(int(sys.argv[1]))
