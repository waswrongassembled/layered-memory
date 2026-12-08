"""layered-memory as system under test for MemDerive (ADR-0029): turns the
contexts written by replay.py into answer tasks with the shared v9 prompt."""

from __future__ import annotations

import json

import harness

_CACHE = {}


def contexts():
    if not _CACHE:
        for line in open(harness.data_root() / "contexts-lm.jsonl"):
            c = json.loads(line)
            _CACHE[(c["world"], c["checkpoint"], c["query"]["query_id"])] = c
    return _CACHE


HYBRID_CARDS, HYBRID_SESSIONS = 5, 10  # fixed before the run (2026-12-07), not tuned


def tasks(world: dict, queries: list[dict], checkpoint=None, hybrid=False) -> list[dict]:
    """Variant 1 (lm): up to 10 subject cards + 5 raw sessions. Hybrid: the
    first 5 cards of variant 1 + the 10 best raw sessions (BM25 baseline
    ranking), k = 15 in both."""
    out = []
    for q in queries:
        c = contexts().get((world["world"], checkpoint, q["query_id"]))
        if c is None:
            raise KeyError(f"no context for {world['world']} {checkpoint} {q['query_id']}: run replay.py first")
        items = c["items"]
        if hybrid:
            cards = [i for i in items if i["kind"] == "state"][:HYBRID_CARDS]
            items = cards + harness.bm25_context(world, c["query"]["question"], c["query"]["as_of"], HYBRID_SESSIONS)
        lines = [harness.context_line(i, "layered-memory") for i in items]
        out.append({"key": f"{world['world']}:{checkpoint or 'end'}:{q['query_id']}", "world": world["world"],
                    "query_id": q["query_id"], "checkpoint": checkpoint,
                    "prompt": harness.memory_prompt(world["world"], c["query"], lines)})
    return out


# ---------------------------------------------------------------------------
# mcp: the hybrid context served by the MCP server's recall tool on the shared
# pool (M10, ADR-0030): 5 state cards + 10 raw sessions, ranked by Postgres
# full text instead of BM25, read with a token of the world's project scope.
# End questions only (the pool holds the final state, not the checkpoints).
# ---------------------------------------------------------------------------

POOL_DSN = "dbname=lm_pool"
_SESSIONS = {}


def _mcp_session(world: str):
    if world not in _SESSIONS:
        import sys
        from pathlib import Path

        import psycopg

        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        import mcp_core
        import replay

        with psycopg.connect(POOL_DSN, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute("""insert into actors (id, kind, display_name)
                           values ('00000000-0000-0000-0010-0000000000b1', 'model', 'memderive-answerer')
                           on conflict (id) do nothing""")
            cur.execute("""select issue_access_token('00000000-0000-0000-0010-0000000000b1', %s,
                                                     'memderive mcp run', interval '1 day')""",
                        (replay.world_scope(world),))
            token = cur.fetchone()[0]
        _SESSIONS[world] = mcp_core.Session.from_token(POOL_DSN, token)
    return _SESSIONS[world]


def _utc(ts: str) -> str:
    return ts if ts.endswith("Z") or "+" in ts[10:] else ts + "Z"


def mcp_items(world: str, q: dict) -> list[dict]:
    import derive

    r = _mcp_session(world).recall(q["question"], observed_until=_utc(q["as_of"]), k_cards=HYBRID_CARDS,
                                   k_observations=HYBRID_SESSIONS, group_by="session", within="own",
                                   terms=["md.state"])
    items = []
    for card in r["cards"]:
        values = [c["value"] for c in card["claims"] if c["term"] == "md.state"]
        if not values:
            continue
        parts, ids, since = [], [], []
        name = next((v["subject"] for v in values if v.get("subject")), card["card"])
        for v in sorted(values, key=lambda v: v["attribute"]):
            text, vids = derive.render(v)
            parts.append(text.split(" · ", 1)[1] if " · " in text else text)
            ids += vids
            since.append(v["since"])
        items.append({"source_id": "state", "timestamp": harness.iso(max(since)), "kind": "state",
                      "text": f"[event_ids: {', '.join(dict.fromkeys(ids))}] {name}: " + " | ".join(parts)})
    for g in r["observations"]:
        events = [o["payload"]["raw"] for o in g["observations"]]
        items.append({"source_id": g["group"], "timestamp": harness.iso(max(e["time"] for e in events)),
                      "kind": "session", "text": harness.session_document(g["group"], events)})
    return items


def mcp_tasks(world: dict, queries: list[dict], checkpoint=None) -> list[dict]:
    if checkpoint is not None:
        raise ValueError("system mcp answers end questions only")
    out = []
    for q in queries:
        lines = [harness.context_line(i, "layered-memory") for i in mcp_items(world["world"], q)]
        out.append({"key": f"{world['world']}:end:{q['query_id']}", "world": world["world"],
                    "query_id": q["query_id"], "checkpoint": None,
                    "prompt": harness.memory_prompt(world["world"], q, lines)})
    return out
