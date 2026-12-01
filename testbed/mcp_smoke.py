#!/usr/bin/env python3
"""Rauchtest über echtes MCP (stdio): Server starten, Werkzeuge listen,
eine Abfrage und eine Herkunft abrufen. Nur lesend."""

import asyncio
import json
import sys
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

HERE = Path(__file__).resolve().parent


async def main():
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / "mcp_server.py")],
                                   env={"LM_DB": "dbname=lm_testbed"})
    async with stdio_client(params) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            print("Werkzeuge:", ", ".join(tools))
            r = await s.call_tool("query_claims", {"term": "place.population_density", "subject": "Q1741"})
            rows = r.structured_content.get("result") if r.structured_content else json.loads(r.content[0].text)
            print("Dichte Wien:", rows[0]["value"], "Version", rows[0]["version_id"])
            p = await s.call_tool("get_provenance", {"version_id": rows[0]["version_id"]})
            prov = p.structured_content if p.structured_content else json.loads(p.content[0].text)
            print("Linien:", prov["lineages"], "Revisionen:",
                  sorted({n["rev_id"] for n in prov["nodes"] if n["rev_id"]}))
            assert {"query_claims", "get_provenance", "get_history", "record_episode"} <= set(tools)


if __name__ == "__main__":
    asyncio.run(main())
