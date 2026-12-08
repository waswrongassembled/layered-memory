"""OSV exports for Packagist and npm (roadmap M11, ADR-0031).

One zip per ecosystem from the public OSV bucket, kept in
$LM_DATA_DIR/deps/osv-<ecosystem>-all.zip. A refresh sends If-Modified-Since,
so an unchanged export costs one small request. User-Agent with contact
(LM_CONTACT at run time, never in the repository).

The export is a snapshot; the history of an advisory (changed ranges,
withdrawals) comes from the GHSA git clone of domain 2 (step 2).
"""

from __future__ import annotations

import json
import sys
import zipfile
from email.utils import formatdate
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import fetch  # noqa: E402

ECOSYSTEMS = ("Packagist", "npm")
URL = "https://osv-vulnerabilities.storage.googleapis.com/{eco}/all.zip"


def deps_dir() -> Path:
    d = fetch.data_dir() / "deps"
    d.mkdir(parents=True, exist_ok=True)
    return d


def export_path(eco: str) -> Path:
    return deps_dir() / f"osv-{eco}-all.zip"


def refresh(eco: str) -> dict:
    """Download the export if it changed. Returns {'changed', 'last_modified', 'bytes'}."""
    path, meta_path = export_path(eco), deps_dir() / f"osv-{eco}-all.meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    if fetch.offline():
        if not path.exists():
            sys.exit(f"{path.name} missing and LM_OFFLINE=1")
        return {"changed": False, **meta}
    headers = {"User-Agent": fetch.Client().session.headers["User-Agent"]}
    if path.exists() and meta.get("last_modified"):
        headers["If-Modified-Since"] = meta["last_modified"]
    with requests.get(URL.format(eco=eco), headers=headers, stream=True, timeout=600) as r:
        if r.status_code == 304:
            return {"changed": False, **meta}
        r.raise_for_status()
        tmp = path.with_suffix(".tmp")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        zipfile.ZipFile(tmp).testzip()
        tmp.replace(path)
        meta = {"last_modified": r.headers.get("Last-Modified") or formatdate(usegmt=True),
                "bytes": path.stat().st_size}
    meta_path.write_text(json.dumps(meta) + "\n")
    return {"changed": True, **meta}


def records(eco: str):
    """All OSV records of the export (dicts)."""
    with zipfile.ZipFile(export_path(eco)) as z:
        for name in z.namelist():
            if name.endswith(".json"):
                yield json.loads(z.read(name))


if __name__ == "__main__":
    import friendsofphp
    for e in sys.argv[1:] or ECOSYSTEMS:
        print(e, refresh(e))
    if not sys.argv[1:]:
        print("FriendsOfPHP", friendsofphp.refresh())
