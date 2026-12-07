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
