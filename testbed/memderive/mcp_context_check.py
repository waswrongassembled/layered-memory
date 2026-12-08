#!/usr/bin/env python3
"""Offline comparison of the context served by MCP recall (system mcp) with
the E5 hybrid context and the BM25 baseline, end questions of all worlds, no
model calls (M10, ADR-0030):

  overlap   Jaccard of the session ids and of the card subjects, mcp vs hybrid
  witness   share of questions whose gold witness event ids all occur in the
            context text (gold.json, answerable questions with witnesses)
  prompts   answer prompts of system mcp byte-identical to system hybrid
            (then mcp's answers are hybrid's by construction: same model input)

Needs lm_pool (make pool-replay) and the E5 contexts (make memderive-replay).
Usage: python testbed/memderive/mcp_context_check.py --out testbed/results/memderive-mcp-context.json
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

import adapter
import harness


def card_name(item):
    return item["text"].split("] ", 1)[-1].split(":")[0]


def jaccard(a, b):
    return len(a & b) / len(a | b) if a | b else 1.0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    sess_j, card_j = [], []
    witness = {"bm25": [0, 0], "hybrid": [0, 0], "mcp": [0, 0]}
    for w in harness.WORLDS:
        world = harness.load_world(w)
        gold = {g["query_id"]: g for g in json.load(open(world["dir"] / "gold.json"))}
        for q in world["queries"]:
            c = adapter.contexts()[(w, None, q["query_id"])]
            h_cards = [i for i in c["items"] if i["kind"] == "state"][:adapter.HYBRID_CARDS]
            h_sess = harness.bm25_context(world, c["query"]["question"], c["query"]["as_of"], adapter.HYBRID_SESSIONS)
            m = adapter.mcp_items(w, q)
            m_cards = [i for i in m if i["kind"] == "state"]
            m_sess = [i for i in m if i["kind"] == "session"]
            sess_j.append(jaccard({i["source_id"] for i in h_sess}, {i["source_id"] for i in m_sess}))
            card_j.append(jaccard({card_name(i) for i in h_cards}, {card_name(i) for i in m_cards}))
            wit = gold[q["query_id"]].get("witness") or []
            if not wit:
                continue
            for name, items in (("bm25", harness.bm25_context(world, q["question"], q["as_of"])),
                                ("hybrid", h_cards + h_sess), ("mcp", m)):
                text = " ".join(i["text"] for i in items)
                witness[name][0] += all(x in text for x in wit)
                witness[name][1] += 1
    identical = 0
    for w in harness.WORLDS:
        world = harness.load_world(w)
        a = harness.system_tasks("hybrid", world, world["queries"])
        b = harness.system_tasks("mcp", world, world["queries"])
        identical += sum(x["key"] == y["key"] and x["prompt"] == y["prompt"] for x, y in zip(a, b))
    out = {"questions": len(sess_j), "prompts_identical_to_hybrid": identical,
           "mcp_vs_hybrid": {"session_jaccard_mean": round(statistics.mean(sess_j), 3),
                             "card_jaccard_mean": round(statistics.mean(card_j), 3)},
           "witness_in_context": {k: {"covered": v[0], "questions": v[1], "share": round(v[0] / v[1], 3)}
                                  for k, v in witness.items()}}
    print(json.dumps(out, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
