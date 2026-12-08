#!/usr/bin/env python3
"""Lockfile fetch (roadmap M11, ADR-0031): composer.lock and package-lock.json
from local git checkouts -> dep.lockfile observations in project scopes.

Projects are configured outside the repository (project names and paths are
client data): $LM_PROJECTS or ~/.config/layered-memory/projects.json

  {"org": "<org name>",
   "projects": [{"key": "<short key>", "path": "/abs/path/to/checkout",
                 "since": "2025-01-01"}]}          # since: optional history window

Every tracked lockfile (not below vendor/ or node_modules/) is read at every
commit that touched it inside the window, from git (`git show`), never from
the working tree: one observation per commit, superseding the previous one;
a deleted lockfile is a retraction. Only package names, versions and the
dev flag are kept. IDs are deterministic, so a rerun inserts only new
commits. Scopes: org:<org> below public, project:<key> below the org.

Usage: python testbed/deps/lockfiles.py [--db dbname=lm_deps] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import uuid
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import load_l0  # noqa: E402

ACTOR = "00000000-0000-0000-0001-000000000022"
NS = uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0005")
LOCKFILES = {"composer.lock": "Packagist", "package-lock.json": "npm"}
DEFAULT_SINCE = "2024-01-01"


def config_path() -> Path:
    return Path(os.environ.get("LM_PROJECTS", "~/.config/layered-memory/projects.json")).expanduser()


def load_config(path=None):
    return json.loads((path or config_path()).read_text())


def org_scope(org):
    return str(uuid.uuid5(NS, f"scope|org:{org}"))


def project_scope(org, key):
    return str(uuid.uuid5(NS, f"scope|project:{org}/{key}"))


def ensure_scopes(conn, cfg):
    with conn.cursor() as cur:
        org = cfg["org"]
        cur.execute("""insert into scopes (id, parent_id, kind, name) values (%s, %s, 'org', %s)
                       on conflict (id) do nothing""", (org_scope(org), derive.SCOPE_PUBLIC, f"org:{org}"))
        for p in cfg["projects"]:
            cur.execute("""insert into scopes (id, parent_id, kind, name) values (%s, %s, 'project', %s)
                           on conflict (id) do nothing""",
                        (project_scope(org, p["key"]), org_scope(org), f"project:{p['key']}"))


# -- parsing ------------------------------------------------------------------------

def parse_composer(text):
    data = json.loads(text)
    out = set()
    for section, dev in (("packages", False), ("packages-dev", True)):
        for p in data.get(section) or []:
            out.add((p["name"].lower(), str(p["version"]), dev))
    return out


def parse_npm(text):
    data = json.loads(text)
    out = set()
    if data.get("packages"):  # lockfileVersion 2 and 3
        for path, p in data["packages"].items():
            if not path or p.get("link") or "version" not in p or "node_modules/" not in path:
                continue
            out.add((path.rsplit("node_modules/", 1)[1], str(p["version"]), bool(p.get("dev"))))
        return out

    def walk(deps):  # lockfileVersion 1
        for name, p in (deps or {}).items():
            if "version" in p and not str(p["version"]).startswith(("file:", "link:")):
                out.add((name, str(p["version"]), bool(p.get("dev"))))
            walk(p.get("dependencies"))
    walk(data.get("dependencies"))
    return out


def lockfile_payload(key, path, ecosystem, commit, text):
    entries = parse_composer(text) if ecosystem == "Packagist" else parse_npm(text)
    locked = [{"name": n, "version": v, "dev": d} for n, v, d in sorted(entries)]
    return {"entity": f"{key}/{path}", "project": key, "path": path, "ecosystem": ecosystem, "commit": commit,
            "packages": sorted({derive.package_key(ecosystem, n) for n, _, _ in entries}), "locked": locked}


# -- git ----------------------------------------------------------------------------

def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def tracked_lockfiles(repo):
    names = git(repo, "ls-files", "--", *[f"*{n}" for n in LOCKFILES]).split("\n")
    return sorted(n for n in names if n and Path(n).name in LOCKFILES
                  and not any(part in ("vendor", "node_modules") for part in Path(n).parts))


def history(repo, path, since):
    """[(commit, committed_at ISO, text or None if deleted)] oldest first."""
    lines = git(repo, "log", "--reverse", "--format=%H %cI", f"--since={since}", "--", path).split("\n")
    out = []
    for line in filter(None, lines):
        commit, when = line.split(" ", 1)
        try:
            text = git(repo, "show", f"{commit}:{path}")
        except subprocess.CalledProcessError:
            text = None
        out.append((commit, when, text))
    if not out:  # unchanged inside the window: its state at HEAD, observed at its last commit
        last = git(repo, "log", "-1", "--format=%H %cI", "--", path).strip()
        if last:
            commit, when = last.split(" ", 1)
            out.append((commit, when, git(repo, "show", f"{commit}:{path}")))
    return out


# -- observations -------------------------------------------------------------------

def current_lockfiles(conn):
    with conn.cursor() as cur:
        cur.execute("""select payload->>'entity', id::text, payload->>'commit', payload from observations o
                        where term_id = 'dep.lockfile' and observation_is_current(o.id)""")
        return {e: (i, c, p) for e, i, c, p in cur.fetchall()}


def plan_project(org, project, current, git_history=history, lockfiles=tracked_lockfiles):
    """Observations for one project, given the current state in the database."""
    key, repo = project["key"], project["path"]
    scope = project_scope(org, key)
    out, stats = [], Counter()
    for path in lockfiles(repo):
        ecosystem = LOCKFILES[Path(path).name]
        entity = f"{key}/{path}"
        prev = current.get(entity)
        commits = git_history(repo, path, project.get("since", DEFAULT_SINCE))
        if prev is not None:  # continue after the last loaded commit
            loaded = [c for c, _, _ in commits]
            if prev[1] in loaded:
                commits = commits[loaded.index(prev[1]) + 1:]
        prev_id = prev[0] if prev else None
        prev_packages = prev[2]["packages"] if prev else []
        for commit, when, text in commits:
            oid = str(uuid.uuid5(NS, f"lockfile|{org}|{entity}|{commit}"))
            base = {"id": oid, "scope_id": scope, "term_id": "dep.lockfile", "conditions": {},
                    "lineage_key": f"repo:{key}", "observed_at": when, "recorded_by": ACTOR,
                    "supersedes_observation_id": prev_id}
            if text is None:
                if prev_id is None:
                    continue
                out.append(dict(base, kind="retraction",
                                payload={"entity": entity, "commit": commit, "packages": prev_packages,
                                         "reason": "deleted"}))
                prev_id, prev_packages = None, []
                stats["deleted"] += 1
                continue
            try:
                payload = lockfile_payload(key, path, ecosystem, commit, text)
            except (ValueError, KeyError, TypeError):
                stats["unparsable"] += 1
                continue
            out.append(dict(base, kind="source", payload=payload))
            prev_id, prev_packages = oid, payload["packages"]
            stats["commits"] += 1
    return out, stats


def fetch(conn, cfg):
    ensure_scopes(conn, cfg)
    current = current_lockfiles(conn)
    total = Counter()
    for project in cfg["projects"]:
        obs, stats = plan_project(cfg["org"], project, current)
        total.update(stats)
        total["inserted"] += load_l0.load(conn, obs)
    return dict(total)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_deps"))
    ap.add_argument("--config")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    cfg = load_config(Path(args.config) if args.config else None)
    import psycopg
    with psycopg.connect(args.db) as conn:
        if args.dry_run:
            current = current_lockfiles(conn)
            print(json.dumps({p["key"]: dict(plan_project(cfg["org"], p, current)[1]) for p in cfg["projects"]}))
            return 0
        print(json.dumps(fetch(conn, cfg)))
        conn.commit()
    return 0


if __name__ == "__main__":
    sys.exit(main())
