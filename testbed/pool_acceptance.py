#!/usr/bin/env python3
"""M10 acceptance on the shared pool (roadmap M10, ADR-0030).

Runs on a copy of lm_pool (lm_pool_accept), because it issues tokens,
writes proposals and switches on the evidence check:

  1. questions: ten fixed questions per domain through the MCP core with a
     token-authenticated session; the provenance returned by MCP is checked
     against the raw observations read independently by the owner:
       wikidata  place.population_density: some population and area leaf in
                 the provenance reproduce per_km2 (0.5 %)
       security  pkg.vulnerable: the release of the package is a leaf, and
                 every vulnerability id in the value occurs in an advisory leaf
       science   finding.target: every work in the value is a paper.work leaf,
                 and the distinct lab lineages of those leaves equal the value
  2. weakness 1 over MCP: propose_claim with two suitable papers from two labs
     is accepted, with a real but unsuitable paper rejected; a reported
     contradiction backed by a paper with another role ends in review, one
     with unsuitable evidence is rejected; the claim stays unchanged
  3. scopes: a session of one MemDerive world cannot read another world's
     claims, versions, history, observations, proposals – not even by direct
     id – nor cite them as evidence; recall stays in visible scopes; no tool
     takes a scope; bad, expired and revoked tokens are refused; lm_reader
     cannot read tokens
  4. HTTP: streamable HTTP with a bearer token answers, without one 401

Usage: python testbed/pool_acceptance.py [--source lm_pool] [--out testbed/results/pool-acceptance.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import psycopg

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "memderive"))

import mcp_core  # noqa: E402

COPY = "lm_pool_accept"
PUBLIC = "00000000-0000-0000-0000-000000000001"
ORG_TESTBED = "00000000-0000-0000-0000-0000000000c2"
ACCEPT_SCOPE = "00000000-0000-0000-0010-0000000000a0"
AGENT = "00000000-0000-0000-0010-0000000000a1"
AGENT_B = "00000000-0000-0000-0010-0000000000a2"
WORLD_A, WORLD_B = "tripops_w1", "shopops_w1"


def check(name, ok, details):
    print(f"{'ok ' if ok else 'FAIL'} {name}: {json.dumps(details, default=str)[:300]}", flush=True)
    return {"name": name, "ok": bool(ok), "details": details}


def setup(owner):
    with owner.cursor() as cur:
        cur.execute("""insert into scopes (id, parent_id, kind, name) values (%s, %s, 'project', 'project:m10-acceptance')
                       on conflict (id) do nothing""", (ACCEPT_SCOPE, ORG_TESTBED))
        cur.execute("""insert into actors (id, kind, display_name) values (%s, 'model', 'm10-agent'),
                       (%s, 'model', 'm10-agent-b') on conflict (id) do nothing""", (AGENT, AGENT_B))


def token(owner, actor, scope, label, ttl="1 hour"):
    with owner.cursor() as cur:
        cur.execute("select issue_access_token(%s, %s, %s, %s::interval)", (actor, scope, label, ttl))
        return cur.fetchone()[0]


def payloads(owner, ids):
    with owner.cursor() as cur:
        cur.execute("select id::text, term_id, lineage_key, payload from observations where id = any(%s::uuid[])",
                    (list(ids),))
        return {r[0]: {"term": r[1], "lineage": r[2], "payload": r[3]} for r in cur.fetchall()}


WD = "http://www.wikidata.org/entity/"
AREA_KM2 = {WD + "Q712226": 1.0, WD + "Q25343": 1e-6, WD + "Q35852": 0.01}  # km², m², ha (as derivers.py)


def amount(v, factors=None):
    """Quantity of a Wikidata statement value; with factors, converted by unit."""
    try:
        x = float(str(v["value"]["amount"]).lstrip("+"))
    except (KeyError, TypeError, ValueError):
        return None
    if factors is None:
        return x
    f = factors.get(v["value"].get("unit"))
    return x * f if f else None


# -- 1. ten questions per domain ------------------------------------------------
def questions(owner, s):
    out = []
    with owner.cursor() as cur:
        cur.execute("""select c.subject from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'place.population_density' and c.conditions = '{}'
                          and cv.status = 'active' order by c.subject limit 10""")
        wikidata = [r[0] for r in cur.fetchall()]
        cur.execute("""select c.subject from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'pkg.vulnerable' and cv.status = 'active' and cv.value->'vulns' <> '{}'
                        order by md5(c.subject) limit 10""")
        security = [r[0] for r in cur.fetchall()]
        cur.execute("""select c.subject from claims c join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'finding.target' and cv.status = 'active'
                          and (cv.value->>'lineages')::int >= 2 order by c.subject limit 10""")
        science = [r[0] for r in cur.fetchall()]

    def ask(term, subject):
        rows = s.query_claims(term, subject, conditions=None if term != "place.population_density" else {})
        rows = [r for r in rows if r["conditions"] == {}] if term == "place.population_density" else rows
        assert len(rows) == 1, (term, subject, len(rows))
        prov = s.get_provenance(rows[0]["version_id"])
        leaves = [n for n in prov["nodes"] if n["observation_id"]]
        return rows[0], leaves, payloads(owner, {n["observation_id"] for n in leaves})

    res = []
    for subject in wikidata:
        claim, leaves, obs = ask("place.population_density", subject)
        pops = [amount(o["payload"].get("value")) for o in obs.values() if o["term"] == "place.population"]
        areas = [(amount(o["payload"].get("value"), AREA_KM2), o["payload"]) for o in obs.values()
                 if o["term"] == "place.area"]
        target = claim["value"]["per_km2"]
        ok = all(o["payload"].get("entity") == subject for o in obs.values()) and any(
            p and a and abs(p / a - target) / target < 0.005 for p in pops for a, _ in areas)
        res.append({"subject": subject, "version_id": claim["version_id"], "leaves": len(leaves),
                    "ok": ok})
    out.append(check("questions wikidata (density from population and area leaves)",
                     len(res) == 10 and all(r["ok"] for r in res), res))

    res = []
    for subject in security:
        claim, leaves, obs = ask("pkg.vulnerable", subject)
        releases = {o["payload"].get("entity") for o in obs.values() if o["term"] == "pkg.release"}
        advisory_text = [json.dumps(o["payload"]) for o in obs.values() if o["term"] == "vuln.advisory"]
        vulns = list(claim["value"]["vulns"])
        ok = subject in releases and all(any(v in t for t in advisory_text) for v in vulns)
        res.append({"subject": subject, "vulns": len(vulns), "leaves": len(leaves), "ok": ok})
    out.append(check("questions security (release and advisory leaves for every vulnerability)",
                     len(res) == 10 and all(r["ok"] for r in res), res))

    res = []
    for subject in science:
        claim, leaves, obs = ask("finding.target", subject)
        works = {o["payload"].get("entity"): o["lineage"] for o in obs.values() if o["term"] == "paper.work"}
        v = claim["value"]
        ok = set(v["works"]) <= set(works) and len({works[w] for w in v["works"]}) == v["lineages"]
        res.append({"subject": subject, "papers": v["papers"], "lineages": v["lineages"], "ok": ok})
    out.append(check("questions science (works and lab lineages from paper leaves)",
                     len(res) == 10 and all(r["ok"] for r in res), res))
    return out


# -- 2. weakness 1 over MCP ---------------------------------------------------------
def _work_with_symbol(cur, symbol, role, exclude_labs=(), other=False):
    cur.execute(f"""select c.subject, o.id::text, o.lineage_key, o.payload->>'abstract'
                      from claims c join claim_versions cv on cv.claim_id = c.id and cv.status in ('active','contested')
                      join observations o on o.term_id = 'paper.work' and o.kind = 'source'
                                         and o.payload->>'entity' = c.subject
                     where c.term_id = 'paper.claim' and {'not' if other else ''} (cv.value->'targets' @> %s::jsonb)
                       and observation_is_current(o.id) and not (o.lineage_key = any(%s))
                       and coalesce(o.payload->>'abstract', '') <> ''
                     order by c.subject limit 1""",
                (json.dumps([{"symbol": symbol, "role": role}]), list(exclude_labs)))
    return cur.fetchone()


def weakness1(owner, s):
    with owner.cursor() as cur:
        cur.execute("""insert into term_contracts (term_id, evidence_check) values ('finding.target', true)
                       on conflict (term_id) do update set evidence_check = true""")
        # a well-supported public finding whose symbol some paper names with another role
        cur.execute("""select c.subject, cv.value->>'role', cv.id, alt.role
                         from claims c join claim_versions cv on cv.claim_id = c.id
                         cross join lateral (
                           select t->>'role' as role from claims pc
                             join claim_versions pv on pv.claim_id = pc.id and pv.status in ('active','contested')
                             cross join jsonb_array_elements(pv.value->'targets') t
                            where pc.term_id = 'paper.claim' and t->>'symbol' = c.subject
                              and t->>'role' <> cv.value->>'role'
                            order by 1 limit 1) alt
                        where c.term_id = 'finding.target' and cv.status = 'active'
                          and (cv.value->>'lineages')::int >= 3 order by (cv.value->>'lineages')::int desc, c.subject
                        limit 1""")
        symbol, role, public_version, other_role = cur.fetchone()
        counter = _work_with_symbol(cur, symbol, other_role)
        a = _work_with_symbol(cur, symbol, role)
        b = _work_with_symbol(cur, symbol, role, exclude_labs=[a[2]])
        unsuitable = _work_with_symbol(cur, symbol, role, exclude_labs=[a[2]], other=True)

    def ev(work):
        return {"kind": "observation", "id": work[1], "role": "supports",
                "locator": {"path": ["abstract"], "quote": " ".join(work[3].split()[:8])}}

    suitable = s.propose_claim("finding.target", symbol, {"role": role}, [ev(a), ev(b)])
    bad = s.propose_claim("finding.target", symbol, {"role": role}, [ev(a), ev(unsuitable)])
    contra = s.report_contradiction(str(public_version), [ev(counter)], {"role": other_role}, "acceptance")
    contra_bad = s.report_contradiction(str(public_version), [ev(unsuitable)], {"role": other_role}, "acceptance")
    with owner.cursor() as cur:
        cur.execute("select status, superseded_at from claim_versions where id = %s", (public_version,))
        public_after = cur.fetchone()
        cur.execute("select scope_id::text from claim_versions where id = %s", (suitable["claim_version_id"],))
        accepted_scope = cur.fetchone()[0] if suitable["claim_version_id"] else None
    details = {"symbol": symbol, "role": role, "suitable": suitable["status"], "unsuitable": bad["status"],
               "unsuitable_failed": [c for c in bad["checks"] if c.get("ok") is False],
               "contradiction_role": other_role, "contradiction": contra["status"],
               "contradiction_unsuitable": contra_bad["status"],
               "public_claim_after": public_after,
               "accepted_in_scope": accepted_scope}
    ok = (suitable["status"] == "accepted" and bad["status"] == "rejected"
          and any(c.get("check") == "evidence_supports" for c in details["unsuitable_failed"])
          and contra["status"] == "needs_review" and contra_bad["status"] == "rejected"
          and public_after[0] == "active" and public_after[1] is None
          and accepted_scope == ACCEPT_SCOPE)
    return [check("weakness 1 over MCP (suitable accepted in own scope, unsuitable rejected, "
                  "contradiction to review)", ok, details)]


# -- 3. scopes --------------------------------------------------------------------
def scopes(owner, dsn, s_public):
    import replay as md_replay

    out = []
    scope_a, scope_b = md_replay.world_scope(WORLD_A), md_replay.world_scope(WORLD_B)
    ta = token(owner, AGENT, scope_a, "m10 world A")
    tb = token(owner, AGENT_B, scope_b, "m10 world B")
    sa, sb = mcp_core.Session.from_token(dsn, ta), mcp_core.Session.from_token(dsn, tb)
    with owner.cursor() as cur:
        cur.execute("""select c.id::text, cv.id::text, c.subject, cv.value->>'subject' from claims c
                         join claim_versions cv on cv.claim_id = c.id
                        where c.term_id = 'md.state' and c.scope_id = %s and cv.status = 'active'
                        order by c.subject limit 1""", (scope_b,))
        claim_b, version_b, subject_b, name_b = cur.fetchone()
        cur.execute("""select id::text, payload->>'entity', payload->'raw'->>'text' from observations
                        where scope_id = %s order by payload->>'entity' limit 1""", (scope_b,))
        obs_b, entity_b, text_b = cur.fetchone()
    prop_b = sb.propose_claim("md.state", subject_b, {"value": "x"},
                              [{"kind": "observation", "id": obs_b, "role": "supports"}])
    own = sb.query_claims("md.state", subject_b)
    leaks = {
        "query_claims": len(sa.query_claims("md.state", subject_b)),
        "get_provenance": len(sa.get_provenance(version_b)["nodes"]),
        "get_history": len(sa.get_history(claim_b)),
        "get_observations": len(sa.get_observations("md.event", entity_b)),
        "get_proposal": int("note" not in sa.get_proposal(prop_b["proposal_id"])),
        "public_session_query": len(s_public.query_claims("md.state", subject_b)),
        "public_session_history": len(s_public.get_history(claim_b)),
    }
    rec = sa.recall(f"{name_b} {text_b}", k_cards=10, k_observations=20)
    leaks["recall_cards"] = sum(1 for c in rec["cards"] for r in c["claims"] if r["subject"].startswith(WORLD_B))
    with owner.cursor() as cur:
        cur.execute("select count(*) from observations where id = any(%s::uuid[]) and scope_id <> all(%s::uuid[])",
                    ([o["id"] for o in rec["observations"]], [scope_a, md_replay.ORG_SCOPE, PUBLIC]))
        leaks["recall_observations"] = cur.fetchone()[0]
    try:
        sa.report_contradiction(version_b, [{"kind": "observation", "id": obs_b, "role": "supports"}])
        leaks["report_contradiction"] = 1
    except LookupError:
        leaks["report_contradiction"] = 0
    cite = sa.propose_claim("md.state", subject_b, {"value": "x"},
                            [{"kind": "observation", "id": obs_b, "role": "supports"}])
    leaks["cite_foreign_evidence_not_rejected"] = int(cite["status"] != "rejected" or not any(
        c.get("check") == "evidence_resolvable" and c.get("ok") is False for c in cite["checks"]))
    with sa.reader.cursor() as cur:
        cur.execute("select count(*) from claims where scope_id = %s", (scope_b,))
        leaks["raw_sql_claims"] = cur.fetchone()[0]
        cur.execute("select count(*) from observations where scope_id = %s", (scope_b,))
        leaks["raw_sql_observations"] = cur.fetchone()[0]
        try:
            cur.execute("select count(*) from access_tokens")
            leaks["reader_reads_tokens"] = 1
        except psycopg.errors.InsufficientPrivilege:
            leaks["reader_reads_tokens"] = 0
    out.append(check("scopes: no access to another world by direct id",
                     len(own) == 1 and not any(leaks.values()),
                     {"own_visible": len(own), **leaks}))

    refused = {}
    for name, tok in [("garbage", "lm_" + "0" * 64), ("expired", token(owner, AGENT, scope_a, "exp", "-1 second"))]:
        try:
            mcp_core.authenticate(dsn, tok)
            refused[name] = False
        except PermissionError:
            refused[name] = True
    with owner.cursor() as cur:
        cur.execute("update access_tokens set revoked_at = now() where label = 'm10 world A'")
    try:
        mcp_core.authenticate(dsn, ta)
        refused["revoked"] = False
    except PermissionError:
        refused["revoked"] = True
    out.append(check("tokens: garbage, expired and revoked refused", all(refused.values()), refused))

    import mcp_server
    server = mcp_server.build()
    mcp_server.register_tools(server)
    tools = asyncio.run(server.list_tools())
    params = {t.name: sorted((t.input_schema or {}).get("properties", {})) for t in tools}
    bad = {n: [p for p in ps if "scope" in p or "actor" in p or "token" in p] for n, ps in params.items()}
    bad = {n: ps for n, ps in bad.items() if ps}
    out.append(check("no tool takes a scope, actor or token", not bad and len(params) >= 14,
                     {"tools": len(params), "offending": bad}))
    for s in (sa, sb):
        s.close()
    return out


# -- 4. HTTP ----------------------------------------------------------------------
def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def http_call(url, tok):
    import httpx2
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok}"}, timeout=30) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                r = await s.call_tool("list_terms", {"prefix": "finding"})
                return r.structured_content.get("result") if r.structured_content else json.loads(r.content[0].text)


def http(owner, dsn):
    import httpx2

    port = free_port()
    url = f"http://127.0.0.1:{port}/mcp"
    proc = subprocess.Popen([sys.executable, str(HERE / "mcp_server.py"), "--http", "--port", str(port)],
                            env={**os.environ, "LM_DB": dsn}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(60):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                time.sleep(0.5)
        tok = token(owner, AGENT, ACCEPT_SCOPE, "m10 http")
        terms = asyncio.run(http_call(url, tok))
        anon = httpx2.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                           headers={"Accept": "application/json, text/event-stream"}, timeout=10).status_code
        wrong = httpx2.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                            headers={"Accept": "application/json, text/event-stream",
                                     "Authorization": "Bearer lm_" + "1" * 64}, timeout=10).status_code
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    ids = sorted(t["id"] for t in terms)
    return [check("HTTP: bearer token answers, none or wrong token 401",
                  "finding.target" in ids and anon == 401 and wrong == 401,
                  {"terms": ids, "no_token": anon, "wrong_token": wrong})]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--source", default="lm_pool")
    ap.add_argument("--out", default=str(HERE / "results" / "pool-acceptance.json"))
    args = ap.parse_args(argv)
    subprocess.run(["dropdb", "--if-exists", COPY], check=True)
    subprocess.run(["createdb", "-T", args.source, COPY], check=True)
    dsn = f"dbname={COPY}"
    results = []
    try:
        with psycopg.connect(dsn, autocommit=True) as owner:
            setup(owner)
            s = mcp_core.Session.from_token(dsn, token(owner, AGENT, ACCEPT_SCOPE, "m10 acceptance"))
            s_public = mcp_core.Session.from_token(dsn, token(owner, AGENT, PUBLIC, "m10 public"))
            results += questions(owner, s)
            results += weakness1(owner, s)
            results += scopes(owner, dsn, s_public)
            results += http(owner, dsn)
            s.close()
            s_public.close()
    finally:
        subprocess.run(["dropdb", "--if-exists", COPY], check=True)
    ok = all(r["ok"] for r in results)
    Path(args.out).write_text(json.dumps({"ok": ok, "checks": results}, indent=1, default=str) + "\n")
    print("M10 acceptance", "passed" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
