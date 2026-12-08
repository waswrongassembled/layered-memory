"""FriendsOfPHP security advisories (roadmap M11, ADR-0031).

github.com/FriendsOfPHP/security-advisories (Unlicense) is the second source
of `composer audit` next to GHSA, and OSV does not import it: without it,
15 of 61 findings of composer audit on the PHP fixture were missing.

Clone in $LM_DATA_DIR/deps/repos/friendsofphp, refreshed with git pull. Each
YAML file becomes one OSV-shaped record:
  id        FRIENDSOFPHP-<vendor>/<package>/<file name>
  aliases   cve, ghsa (when given)
  modified  time of the last commit that touched the file
  affected  one COMPOSER range per branch: the branch's constraints, ANDed
            (versions.in_ranges evaluates them as Composer does)
Title becomes the summary; the link is dropped like other references.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import fetch  # noqa: E402

URL = "https://github.com/FriendsOfPHP/security-advisories.git"
_CONSTRAINT = re.compile(r"^\s*(<=|>=|<|>|==|=|!=)?\s*(\S+)\s*$")


def repo_dir() -> Path:
    return fetch.data_dir() / "deps" / "repos" / "friendsofphp"


def refresh() -> dict:
    d = repo_dir()
    if fetch.offline():
        return {"changed": False}
    if not (d / ".git").exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", URL, str(d)], check=True)
        return {"changed": True}
    before = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    subprocess.run(["git", "-C", str(d), "pull", "-q", "--ff-only"], check=True)
    after = subprocess.run(["git", "-C", str(d), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    return {"changed": before != after, "head": after.strip()}


def last_commit_times(d: Path) -> dict:
    """file -> ISO time of the last commit touching it (one git log)."""
    out, when = {}, None
    log = subprocess.run(["git", "-C", str(d), "log", "--format=@%cI", "--name-only"], capture_output=True,
                         text=True, check=True).stdout
    for line in log.splitlines():
        if line.startswith("@"):
            when = line[1:]
        elif line and line not in out:
            out[line] = when
    return out


def to_record(rel: str, doc: dict, modified: str):
    ref = str(doc.get("reference") or "")
    if not ref.startswith("composer://"):
        return None
    ranges = []
    for branch in (doc.get("branches") or {}).values():
        vs = branch.get("versions") or []
        vs = [vs] if isinstance(vs, str) else vs
        cons = []
        for v in vs:
            m = _CONSTRAINT.match(str(v))
            cons.append([m.group(1) or "==", m.group(2)] if m else ["?", str(v)])
        if cons:
            ranges.append({"type": "COMPOSER", "constraints": cons})
    times = [str(b.get("time")) for b in (doc.get("branches") or {}).values() if b.get("time")]
    aliases = sorted({str(x) for x in (doc.get("cve"), doc.get("ghsa")) if x})
    return {"id": "FRIENDSOFPHP-" + rel.removesuffix(".yaml"), "aliases": aliases, "summary": doc.get("title"),
            "published": min(times) if times else None, "modified": modified,
            "affected": [{"package": {"ecosystem": "Packagist", "name": ref.removeprefix("composer://").lower()},
                          "ranges": ranges, "versions": []}]}


def records():
    d = repo_dir()
    times = last_commit_times(d)
    for f in sorted(d.glob("*/*/*.yaml")):
        rel = str(f.relative_to(d))
        rec = to_record(rel, yaml.safe_load(f.read_text()) or {}, times.get(rel) or "1970-01-01T00:00:00Z")
        if rec is not None:
            yield rec


if __name__ == "__main__":
    print(refresh())
