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


def tasks(world: dict, queries: list[dict], checkpoint=None) -> list[dict]:
    out = []
    for q in queries:
        c = contexts().get((world["world"], checkpoint, q["query_id"]))
        if c is None:
            raise KeyError(f"no context for {world['world']} {checkpoint} {q['query_id']}: run replay.py first")
        lines = [harness.context_line(i, "layered-memory") for i in c["items"]]
        out.append({"key": f"{world['world']}:{checkpoint or 'end'}:{q['query_id']}", "world": world["world"],
                    "query_id": q["query_id"], "checkpoint": checkpoint,
                    "prompt": harness.memory_prompt(world["world"], c["query"], lines)})
    return out
