#!/usr/bin/env python3
"""Smoke test over real MCP (stdio): issue a token, start the server with
it, list tools, run one query and one provenance lookup, then check that
the revoked token is refused. Read only (plus the token, revoked at the end)."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = Path(__file__).resolve().parent
DB = os.environ.get("LM_DB", "dbname=lm_testbed")
sys.path.insert(0, str(HERE))
from mcp_core import AGENT_ACTOR, PROJECT_SCOPE  # noqa: E402


def issue():
    with psycopg.connect(DB, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("select issue_access_token(%s, %s, 'mcp_smoke', interval '10 minutes')",
                    (AGENT_ACTOR, PROJECT_SCOPE))
        token = cur.fetchone()[0]
        cur.execute("select id from access_tokens where label = 'mcp_smoke' order by created_at desc limit 1")
        return token, cur.fetchone()[0]


def revoke(token_id):
    with psycopg.connect(DB, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("select revoke_access_token(%s)", (token_id,))


async def run(token):
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / "mcp_server.py")],
                                   env={"LM_DB": DB, "LM_TOKEN": token})
    async with stdio_client(params) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            print("tools:", ", ".join(tools))
            r = await s.call_tool("query_claims", {"term": "place.population_density", "subject": "Q1741"})
            rows = r.structured_content.get("result") if r.structured_content else json.loads(r.content[0].text)
            print("density Vienna:", rows[0]["value"], "version", rows[0]["version_id"])
            p = await s.call_tool("get_provenance", {"version_id": rows[0]["version_id"]})
            prov = p.structured_content if p.structured_content else json.loads(p.content[0].text)
            print("lineages:", prov["lineages"], "revisions:",
                  sorted({n["rev_id"] for n in prov["nodes"] if n["rev_id"]}))
            assert {"query_claims", "get_provenance", "get_history", "record_episode", "recall",
                    "propose_claim", "report_contradiction"} <= set(tools)


def main():
    token, token_id = issue()
    try:
        asyncio.run(run(token))
    finally:
        revoke(token_id)
    bad = subprocess.run([sys.executable, str(HERE / "mcp_server.py")], capture_output=True, text=True,
                         env={**os.environ, "LM_DB": DB, "LM_TOKEN": token}, timeout=60)
    assert bad.returncode != 0 and "revoked" in bad.stderr, bad.stderr[-300:]
    print("revoked token refused")


if __name__ == "__main__":
    main()
