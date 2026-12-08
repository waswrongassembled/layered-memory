#!/usr/bin/env python3
"""Domain 4 end-to-end smoke test (M11, ADR-0031): synthetic OSV records and
two temporary git repositories, no network.

Org "demo" with project a (composer.lock + package-lock.json) and project b
(composer.lock). Steps, each followed by advisory sync, lockfile fetch and
the worker until idle:
  1. initial state: a/composer exposed to CVE-1 (GHSA + Drupal, 2 lineages)
     and one advisory that cannot be evaluated; a/npm exposed to a
     left-pad advisory (only the top-level 1.0.0, not the nested 1.3.0) and
     to a malicious package; b exposed to CVE-1; an advisory of a package no
     project uses is loaded all the same (the public selection must not
     depend on private lockfiles)
  2. the left-pad advisory narrows its range -> a/npm no longer exposed to it
     (public change reaches the project scope through fan-out)
  3. the Drupal advisory is withdrawn -> CVE-1 rests on one lineage
  4. project a upgrades acme/lib past the fix -> CVE-1 gone for a, still in b
  5. CI of project b pushes a fixed lockfile over MCP (record_observation
     with b's token) -> b no longer exposed; b cannot read a's exposure;
     malformed content, other terms, a future observed_at, a public, an org
     and a read-only token are refused; an org-scope lockfile with the same
     entity does not count for project b
Every step: claims equal a recomputation from current L0 (loss-free), every
claim input is a current observation, project b's job cannot see project a's
lockfiles (row-level security), a rerun inserts nothing.

Creates and drops the database lm_deps_smoke and a temporary directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import advisories  # noqa: E402
import derive  # noqa: E402
import lockfiles  # noqa: E402

DB = "lm_deps_smoke"
PY = sys.executable


def osv(ident, eco, name, events, severity=None, aliases=(), modified="2025-01-05T00:00:00Z", withdrawn=None,
        summary=None):
    rec = {"id": ident, "aliases": list(aliases), "modified": modified, "published": "2025-01-01T00:00:00Z",
           "summary": summary or f"{ident} in {name}",
           "affected": [{"package": {"ecosystem": eco, "name": name},
                         "ranges": [{"type": "SEMVER" if eco == "npm" else "ECOSYSTEM", "events": events}]}]}
    if severity:
        rec["database_specific"] = {"severity": severity}
    if withdrawn:
        rec["withdrawn"] = withdrawn
    return rec


def records(step):
    left_pad_fix = "1.2.0" if step < 2 else "0.9.0"
    out = [
        osv("GHSA-aaaa-1111-aaaa", "Packagist", "acme/lib", [{"introduced": "0"}, {"fixed": "1.1.0"}], "HIGH",
            ["CVE-2025-0001"]),
        osv("DRUPAL-SA-2025-001", "Packagist", "acme/lib", [{"introduced": "0"}, {"fixed": "1.1.0"}], None,
            ["CVE-2025-0001"], withdrawn="2025-02-01T00:00:00Z" if step >= 3 else None,
            modified="2025-02-01T00:00:00Z" if step >= 3 else "2025-01-05T00:00:00Z"),
        osv("GHSA-dddd-2222-dddd", "Packagist", "acme/lib", [{"introduced": "0"}, {"fixed": "1.5.7c"}], "LOW"),
        osv("GHSA-bbbb-3333-bbbb", "npm", "left-pad", [{"introduced": "0"}, {"fixed": left_pad_fix}], "MODERATE",
            modified="2025-01-05T00:00:00Z" if step < 2 else "2025-01-20T00:00:00Z"),
        osv("MAL-2025-0001", "npm", "@scope/x", [{"introduced": "0"}]),
        osv("GHSA-cccc-4444-cccc", "Packagist", "unused/pkg", [{"introduced": "0"}], "CRITICAL"),
    ]
    return [derive.reduce_record(r) for r in out]


def composer_lock(lib_version):
    return json.dumps({"packages": [{"name": "acme/lib", "version": lib_version}],
                       "packages-dev": [{"name": "acme/devtool", "version": "2.0.0-beta1"}]})


NPM_LOCK = json.dumps({"lockfileVersion": 3, "packages": {
    "": {"name": "a", "version": "1.0.0"},
    "node_modules/left-pad": {"version": "1.0.0"},
    "node_modules/@scope/x": {"version": "0.1.0", "dev": True},
    "node_modules/other/node_modules/left-pad": {"version": "1.3.0"},
    "node_modules/linked": {"link": True, "resolved": "../linked"}}})


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def commit(repo, files, when):
    for name, text in files.items():
        (repo / name).write_text(text)
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
           "GIT_AUTHOR_NAME": "smoke", "GIT_AUTHOR_EMAIL": "smoke@example.invalid",
           "GIT_COMMITTER_NAME": "smoke", "GIT_COMMITTER_EMAIL": "smoke@example.invalid"}
    run("git", "-C", str(repo), "add", ".", env=env)
    run("git", "-C", str(repo), "commit", "-q", "-m", "lock", env=env)


def project_scopes(conn):
    with conn.cursor() as cur:
        cur.execute("select id::text from scopes where kind = 'project'")
        return [r[0] for r in cur.fetchall()]


def exposures(conn):
    """Exposure claims of the project scopes, by subject."""
    with conn.cursor() as cur:
        cur.execute("""select c.subject, cv.value, cv.id::text, c.scope_id::text from claims c
                         join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'dep.exposure' and cv.status in ('active','contested')
                          and c.scope_id = any(%s::uuid[])""", (project_scopes(conn),))
        return {s: {"value": v, "version": i, "scope": sc} for s, v, i, sc in cur.fetchall()}


def recompute(conn):
    """Loss-free reference: exposure straight from current L0, per project
    scope (app.scope set on the owner connection limits the lockfile lookup)."""
    out = {}
    with conn.cursor() as cur:
        for scope in project_scopes(conn):
            cur.execute("select set_config('app.scope', %s, false)", (scope,))
            cur.execute("""select distinct payload->>'entity' from observations o
                            where term_id = 'dep.lockfile' and kind = 'source' and scope_id = %s
                              and observation_is_current(o.id)""", (scope,))
            for (entity,) in cur.fetchall():
                lock = derive.current_lockfile(conn, entity)
                r = derive.compute_exposure(None, lock, derive.advisories_for(conn, lock["payload"]["packages"]))
                out[entity] = r.value
        cur.execute("select set_config('app.scope', '', false)")
    return out


def check_step(conn, step, cfg):
    ex = exposures(conn)
    assert {k: v["value"] for k, v in ex.items()} == recompute(conn), f"step {step}: not loss-free"
    with conn.cursor() as cur:
        cur.execute("""select count(*) from claim_inputs ci join claim_versions cv on cv.id = ci.claim_version_id
                         join claims c on c.id = cv.claim_id
                        where c.term_id = 'dep.exposure' and cv.status in ('active','contested')
                          and ci.input_observation_id is not null
                          and not observation_is_current(ci.input_observation_id)""")
        assert cur.fetchone()[0] == 0, f"step {step}: input not current"
        cur.execute("begin; set local role lm_reader")
        cur.execute("select set_config('app.scope', %s, true)", (lockfiles.project_scope("demo", "b"),))
        cur.execute("select count(*) from observations where term_id = 'dep.lockfile' and payload->>'project' = 'a'")
        assert cur.fetchone()[0] == 0, "project b sees project a's lockfiles"
        cur.execute("rollback")
    for k, v in ex.items():
        assert v["scope"] == lockfiles.project_scope("demo", k.split("/")[0]), (k, v["scope"])
    return ex


def vulns(ex, entity):
    return {x["vuln"]: x for x in ex[entity]["value"]["exposed"]}


def main():
    run("dropdb", "--if-exists", DB)
    run("createdb", DB)
    closers = []
    with tempfile.TemporaryDirectory() as tmp:
        try:
            for f in sorted((REPO / "schema").glob("*.sql")) + [HERE / "ontology.sql"]:
                run("psql", "-q", "-v", "ON_ERROR_STOP=1", "-d", DB, "-f", str(f))
            repos = {k: Path(tmp) / k for k in ("a", "b")}
            for r in repos.values():
                r.mkdir()
                run("git", "-C", str(r), "init", "-q")
            commit(repos["a"], {"composer.lock": composer_lock("1.0.0"), "package-lock.json": NPM_LOCK},
                   "2025-01-10T00:00:00Z")
            commit(repos["b"], {"composer.lock": composer_lock("v1.0.0")}, "2025-01-11T00:00:00Z")
            cfg = {"org": "demo", "projects": [{"key": k, "path": str(p), "since": "2025-01-01"}
                                               for k, p in repos.items()]}
            import psycopg
            conn = psycopg.connect(f"dbname={DB}", autocommit=True)
            closers.append(conn.close)

            def cycle(step):
                lockfiles.fetch(conn, cfg)
                advisories.sync(conn, records(step), now="2025-03-01T00:00:00Z")
                run(PY, str(HERE.parent / "worker.py"), "--db", f"dbname={DB}", "--domain", "deps", "--until-idle")
                return check_step(conn, step, cfg)

            ex = cycle(1)
            a_c, a_n, b_c = "a/composer.lock", "a/package-lock.json", "b/composer.lock"
            assert set(ex) == {a_c, a_n, b_c}, set(ex)
            v = vulns(ex, a_c)
            assert set(v) == {"CVE-2025-0001"}, v
            assert v["CVE-2025-0001"]["ids"] == ["DRUPAL-SA-2025-001", "GHSA-aaaa-1111-aaaa"]
            assert v["CVE-2025-0001"]["lineages"] == 2 and v["CVE-2025-0001"]["severity"] == "HIGH"
            assert [u["vuln"] for u in ex[a_c]["value"]["unevaluable"]] == ["GHSA-dddd-2222-dddd"]
            v = vulns(ex, a_n)
            assert set(v) == {"GHSA-bbbb-3333-bbbb", "MAL-2025-0001"}, v
            assert v["GHSA-bbbb-3333-bbbb"]["packages"] == [{"name": "left-pad", "version": "1.0.0", "dev": False}]
            assert v["MAL-2025-0001"]["malicious"] and ex[a_n]["value"]["malicious"]
            assert set(vulns(ex, b_c)) == {"CVE-2025-0001"}
            with conn.cursor() as cur:  # all advisories are public, independent of any lockfile
                cur.execute("""select scope_id::text from observations
                                where payload->>'entity' = 'GHSA-cccc-4444-cccc'""")
                assert [r[0] for r in cur.fetchall()] == [derive.SCOPE_PUBLIC], "advisory not loaded to public"
            before_b = ex[b_c]["version"]

            ex = cycle(2)
            assert set(vulns(ex, a_n)) == {"MAL-2025-0001"}, vulns(ex, a_n)
            assert ex[b_c]["version"] == before_b, "project b changed by an npm advisory"

            ex = cycle(3)
            v = vulns(ex, a_c)["CVE-2025-0001"]
            assert v["ids"] == ["GHSA-aaaa-1111-aaaa"] and v["lineages"] == 1, v

            commit(repos["a"], {"composer.lock": composer_lock("1.2.0")}, "2025-03-01T00:00:00Z")
            ex = cycle(4)
            assert vulns(ex, a_c) == {}, vulns(ex, a_c)
            assert ex[a_c]["value"]["commit"] != ex[b_c]["value"]["commit"]
            assert set(vulns(ex, b_c)) == {"CVE-2025-0001"}

            # 5. CI push over MCP: project b records a new lockfile with its own token
            import mcp_core
            with conn.cursor() as cur:
                cur.execute("""insert into actors (id, kind, display_name) values
                               ('00000000-0000-0000-0010-0000000000e1', 'service', 'ci') on conflict do nothing""")
                cur.execute("""select issue_access_token('00000000-0000-0000-0010-0000000000e1', %s, 'smoke ci',
                                                         interval '1 hour', array['ingest'])""",
                            (lockfiles.project_scope("demo", "b"),))
                tok_b = cur.fetchone()[0]
                cur.execute("select issue_access_token('00000000-0000-0000-0010-0000000000e1', %s, 'smoke read')",
                            (lockfiles.project_scope("demo", "b"),))
                tok_b_read = cur.fetchone()[0]
                cur.execute("""select issue_access_token('00000000-0000-0000-0010-0000000000e1', %s, 'smoke org',
                                                         interval '1 hour', array['ingest'])""",
                            (lockfiles.org_scope("demo"),))
                tok_org = cur.fetchone()[0]
                cur.execute("select issue_access_token('00000000-0000-0000-0010-0000000000e1', %s, 'smoke public')",
                            (derive.SCOPE_PUBLIC,))
                tok_pub = cur.fetchone()[0]
            sb = mcp_core.Session.from_token(f"dbname={DB}", tok_b)
            closers.append(sb.close)
            r = sb.record_observation("dep.lockfile", "composer.lock", composer_lock("1.1.0"), ref="ci-1")
            assert r["status"] == "recorded" and r["supersedes"], r
            assert sb.record_observation("dep.lockfile", "composer.lock", composer_lock("1.1.0"),
                                         ref="ci-1")["status"] == "unchanged"
            for bad in (lambda: sb.record_observation("dep.lockfile", "composer.lock", "{not json"),
                        lambda: sb.record_observation("dep.lockfile", "Gemfile.lock", "x"),
                        lambda: sb.record_observation("dep.advisory", "x", "{}")):
                try:
                    bad()
                    raise AssertionError("bad record accepted")
                except ValueError:
                    pass
            try:
                sb.record_observation("dep.lockfile", "composer.lock", composer_lock("1.0.0"),
                                      observed_at="2999-01-01T00:00:00Z")
                raise AssertionError("future observed_at accepted")
            except ValueError:
                pass
            for tok, what in ((tok_pub, "public"), (tok_b_read, "token without ingest"), (tok_org, "org scope")):
                sx = mcp_core.Session.from_token(f"dbname={DB}", tok)
                closers.append(sx.close)
                try:
                    sx.record_observation("dep.lockfile", "composer.lock", composer_lock("1.0.0"))
                    raise AssertionError(f"raw data recorded by {what}")
                except PermissionError:
                    pass
            # an org-scope lockfile with the entity of project b's lockfile must not count for b
            with conn.cursor() as cur:
                cur.execute("""insert into observations (scope_id, kind, term_id, payload, lineage_key, recorded_by)
                               values (%s, 'source', 'dep.lockfile', %s::jsonb, 'repo:spoof',
                                       '00000000-0000-0000-0001-000000000022')""",
                            (lockfiles.org_scope("demo"),
                             json.dumps(derive.lockfile_payload("b", "composer.lock", "Packagist", "spoof",
                                                                composer_lock("1.0.0")))))
            run(PY, str(HERE.parent / "worker.py"), "--db", f"dbname={DB}", "--domain", "deps", "--until-idle")
            ex = check_step(conn, 5, cfg)
            assert vulns(ex, b_c) == {} and ex[b_c]["value"]["commit"] == "ci-1", ex[b_c]["value"]
            assert ex[b_c]["scope"] == lockfiles.project_scope("demo", "b")
            with conn.cursor() as cur:  # the spoofed lockfile only yields a claim in the org's own scope
                cur.execute("""select count(*) from claims c join claim_versions cv on cv.claim_id = c.id
                                where c.term_id = 'dep.exposure' and c.subject = %s and c.scope_id = %s
                                  and cv.status = 'active' and cv.value->>'commit' = 'spoof'""",
                            (b_c, lockfiles.org_scope("demo")))
                assert cur.fetchone()[0] == 1
            # b also sees claims of its ancestor org (scope model); its own claim is the CI one.
            # Lockfiles enter only project scopes (record_observation, lockfiles.py); the spoofed
            # org lockfile above needs the database owner.
            rows = sb.query_claims("dep.exposure", b_c)
            assert ex[b_c]["version"] in {r["version_id"] for r in rows}, rows
            assert sb.query_claims("dep.exposure", a_c) == [], "project b reads project a's exposure"

            assert lockfiles.fetch(conn, cfg).get("inserted", 0) == 0, "lockfile rerun inserted"
            assert advisories.sync(conn, records(4), now="2025-03-01T00:00:00Z")["inserted"] == 0, "sync rerun"
            print(json.dumps({k: [x["vuln"] for x in v["value"]["exposed"]] for k, v in sorted(ex.items())}))
        finally:
            for close in closers:
                close()
            run("dropdb", "--if-exists", DB)
    print("deps smoke test passed")


if __name__ == "__main__":
    main()
