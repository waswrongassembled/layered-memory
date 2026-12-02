#!/usr/bin/env python3
"""Domain 2, fetch part 1: PyPI packages, releases and declared dependencies.

Subcommands (idempotent, everything cached under $LM_DATA_DIR/cache):

  roots     freeze the 200 most downloaded packages (hugovk/top-pypi-packages,
            30-day list) into testbed/security/roots.json (first run only)
  closure   fixpoint: starting from the roots, find every release that the
            simplified resolver (resolve.py) can select at any time in the
            window, fetch its declared dependencies, add new package names;
            writes $LM_DATA_DIR/security/releases.jsonl and a survey
  all       roots + closure

Only package names, version numbers, upload times, requires_python and
requires_dist are kept (no maintainer or author fields; ADR-0023).

Environment: LM_CONTACT (required online), LM_DATA_DIR, LM_OFFLINE=1.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import fetch  # noqa: E402  (Client with cache and User-Agent)
import resolve  # noqa: E402

import requests  # noqa: E402

ROOTS_FILE = HERE / "roots.json"
TOP_URL = "https://hugovk.dev/top-pypi-packages/top-pypi-packages.min.json"
PYPI = "https://pypi.org/pypi"
N_ROOTS = 200
MIN_INTERVAL_S = 0.5  # at most two requests per second to PyPI


def out_dir() -> Path:
    d = fetch.data_dir() / "security"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Client(fetch.Client):
    """fetch.Client with a PyPI rate limit; 404 is an answer, not an error."""

    def _fetch(self, url, params):
        backoff = 5.0
        for _ in range(8):
            wait = MIN_INTERVAL_S - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            try:
                r = self.session.get(url, params=params, timeout=120)
            except requests.RequestException as e:
                fetch.log(f"network error {e!r}, waiting {backoff:.0f} s")
                time.sleep(backoff)
                backoff *= 2
                continue
            if r.status_code == 404:
                return {"_status": 404}
            if r.status_code in (429, 500, 502, 503, 504):
                retry = float(r.headers.get("Retry-After", backoff))
                fetch.log(f"HTTP {r.status_code}, waiting {retry:.0f} s")
                time.sleep(retry)
                backoff *= 2
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"gave up: {url}")


# ---------------------------------------------------------------------------
# roots
# ---------------------------------------------------------------------------

def cmd_roots(client) -> list[str]:
    if ROOTS_FILE.exists():
        return json.loads(ROOTS_FILE.read_text())["packages"]
    data = client._fetch(TOP_URL, {})
    rows = sorted(data["rows"], key=lambda r: -r["download_count"])[:N_ROOTS]
    names = [resolve.canonical(r["project"]) for r in rows]
    ROOTS_FILE.write_text(json.dumps({
        "rule": f"Top {N_ROOTS} PyPI projects by downloads, 30-day list of hugovk/top-pypi-packages",
        "list_last_update": data.get("last_update"),
        "frozen_at": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "packages": names,
    }, indent=1) + "\n")
    return names


# ---------------------------------------------------------------------------
# package and release metadata
# ---------------------------------------------------------------------------

def reduce_project(data):
    """Project JSON → {version: {"uploaded": earliest file upload, "requires_python"}}."""
    if data.get("_status") == 404:
        return data
    out = {}
    for ver, files in (data.get("releases") or {}).items():
        if not files:
            continue
        first = min(files, key=lambda f: f["upload_time_iso_8601"])
        out[ver] = {"uploaded": first["upload_time_iso_8601"],
                    "requires_python": first.get("requires_python")}
    return {"name": resolve.canonical(data["info"]["name"]), "releases": out}


def reduce_release(data):
    if data.get("_status") == 404:
        return data
    info = data["info"]
    return {"requires_dist": info.get("requires_dist"), "requires_python": info.get("requires_python")}


def project(client, name):
    return client.get_json(f"{PYPI}/{name}/json", {}, reduce=reduce_project)


def release(client, name, version):
    return client.get_json(f"{PYPI}/{name}/{version}/json", {}, reduce=reduce_release)


# ---------------------------------------------------------------------------
# closure
# ---------------------------------------------------------------------------

def cmd_closure(client, roots):
    """Fixpoint over (package, version) pairs the resolver can select.

    Needed versions of a package: every final release uploaded in the window,
    the newest final release before the window start, and every version the
    resolver selects for some requirement at the window start or at an
    upload time of that package inside the window (the selection only
    changes at those times).
    """
    projects = {}      # name -> {version: meta}
    deps = {}          # (name, version) -> requires_dist list or None
    missing = set()
    needed = set()
    todo_names = list(roots)
    todo_versions = []

    def need(name, ver):
        if (name, ver) not in needed:
            needed.add((name, ver))
            todo_versions.append((name, ver))

    def load_project(name):
        if name in projects or name in missing:
            return name in projects
        p = project(client, name)
        if p.get("_status") == 404:
            missing.add(name)
            return False
        projects[name] = p["releases"]
        for ver in resolve.window_baseline_versions(p["releases"]):
            need(name, ver)
        return True

    t0 = time.monotonic()
    while todo_names or todo_versions:
        while todo_names:
            load_project(todo_names.pop())
        if not todo_versions:
            break
        name, ver = todo_versions.pop()
        r = release(client, name, ver)
        reqs = None if r.get("_status") == 404 else r["requires_dist"]
        deps[(name, ver)] = reqs
        for dep, spec in resolve.applicable_requirements(reqs).items():
            if not load_project(dep):
                continue
            for sel in resolve.possible_selections(spec, projects[dep]):
                need(dep, sel)
        if len(deps) % 500 == 0:
            fetch.log(f"{len(deps)} releases, {len(projects)} packages, "
                      f"{client.requests} requests, {time.monotonic() - t0:.0f} s")

    path = out_dir() / "releases.jsonl"
    with open(path, "w") as fh:
        for (name, ver) in sorted(deps, key=lambda nv: (projects[nv[0]][nv[1]]["uploaded"], nv)):
            meta = projects[name][ver]
            fh.write(json.dumps({"package": name, "version": ver, "uploaded": meta["uploaded"],
                                 "requires_python": meta["requires_python"],
                                 "requires_dist": deps[(name, ver)]}) + "\n")
    survey = {"roots": len(roots), "packages": len(projects), "missing_packages": sorted(missing),
              "releases": len(deps),
              "releases_in_window": sum(1 for (n, v) in deps
                                        if projects[n][v]["uploaded"] >= resolve.WINDOW_START),
              "releases_without_metadata": sum(1 for v in deps.values() if v is None),
              "requests": client.requests, "cache_hits": client.cache_hits}
    (out_dir() / "pypi-survey.json").write_text(json.dumps(survey, indent=1) + "\n")
    fetch.log(json.dumps(survey))
    return survey


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("command", choices=["roots", "closure", "all"])
    args = ap.parse_args(argv)
    client = Client()
    roots = cmd_roots(client)
    if args.command in ("closure", "all"):
        cmd_closure(client, roots)
    return 0


if __name__ == "__main__":
    sys.exit(main())
