#!/usr/bin/env python3
"""MemDerive: paired significance tests between systems (ADR-0029).

Exact two-sided McNemar (binomial) test on discordant pairs, over the same
questions answered by both systems with the same answer model:

  - end questions: answer correct (DeriveMem score.py), all / held-out /
    per family; stale-belief hit (lower is better)
  - maintenance panel: refresh cells (gold changed since the previous
    checkpoint) and unchanged cells; skipped (null) when one system has no
    checkpoint answers (system mcp, end questions only)

Reads only the cached answers; makes no model call.

Usage: python testbed/memderive/significance.py --pairs bm25:hybrid bm25:lm lm:hybrid hybrid:mcp bm25:mcp --out F
"""

from __future__ import annotations

import argparse
import json
import sys
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import harness  # noqa: E402


def mcnemar(only_a: int, only_b: int) -> float:
    n = only_a + only_b
    if not n:
        return 1.0
    k = min(only_a, only_b)
    return min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n)


def end_rows(system: str, model: str) -> dict:
    out = {}
    for w in harness.WORLDS:
        for r in harness.score_world(system, model, w)["per_query"]:
            out[(w, r["query_id"])] = {"ok": bool(r["answer_ok"]), "family": r["family"],
                                       "held_out": w not in harness.DEV_WORLDS,
                                       "stale": float(r["stale_belief_hit"]) > 0}
    return out


def maintenance_cells(system: str, model: str) -> tuple[dict, dict]:
    sys.path.insert(0, str(harness.bench_dir()))
    from benchmark.scoring.score import ANSWER_LABELS, answer_matches  # noqa: E402
    answers = {(r["world"], r["checkpoint"], r["query_id"]): r["prediction"]
               for r in harness.load_answers(system, model).values() if r["checkpoint"]}
    refresh, unchanged = {}, {}
    for w in harness.WORLDS:
        states, correct = {}, {}
        for c in harness.checkpoints(harness.load_world(w)):
            for g in c["panel_gold"]:
                p = answers.get((w, c["checkpoint_id"], g["query_id"])) or {}
                if g["answerability"] in ANSWER_LABELS:
                    ok = answer_matches(p.get("answer"), g["gold_answer"]) or any(
                        answer_matches(p.get("answer"), a) for a in g.get("accepted_aliases", []))
                else:
                    ok = p.get("answerability") == g["answerability"]
                states.setdefault(g["query_id"], []).append(
                    json.dumps([g["answerability"], g.get("gold_answer")], sort_keys=True))
                correct.setdefault(g["query_id"], []).append(bool(ok))
        for q, s in states.items():
            for i in range(1, len(s)):
                (refresh if s[i] != s[i - 1] else unchanged)[(w, q, i)] = correct[q][i]
    return refresh, unchanged


def paired(a: dict, b: dict, value=lambda v: v) -> dict:
    only_a = sum(value(a[k]) and not value(b[k]) for k in a)
    only_b = sum(value(b[k]) and not value(a[k]) for k in a)
    return {"n": len(a), "only_a": only_a, "only_b": only_b, "p": float(f"{mcnemar(only_a, only_b):.3g}")}


def compare_pair(a: str, b: str, model: str) -> dict:
    ea, eb = end_rows(a, model), end_rows(b, model)
    assert ea.keys() == eb.keys()
    ok = lambda v: v["ok"]  # noqa: E731
    out = {"end_all": paired(ea, eb, ok),
           "end_held_out": paired({k: v for k, v in ea.items() if v["held_out"]},
                                  {k: v for k, v in eb.items() if v["held_out"]}, ok),
           "stale_belief": paired(ea, eb, lambda v: v["stale"]),
           "by_family": {f: paired({k: v for k, v in ea.items() if v["family"] == f},
                                   {k: v for k, v in eb.items() if v["family"] == f}, ok)
                         for f in sorted({v["family"] for v in ea.values()})}}
    if not (has_maintenance(a, model) and has_maintenance(b, model)):
        # system mcp answers end questions only (the pool holds the final state)
        out["refresh"] = out["unchanged_cells"] = None
        return out
    ra, ua = maintenance_cells(a, model)
    rb, ub = maintenance_cells(b, model)
    out["refresh"] = paired(ra, rb)
    out["unchanged_cells"] = paired(ua, ub)
    return out


def has_maintenance(system: str, model: str) -> bool:
    return any(r["checkpoint"] for r in harness.load_answers(system, model).values())


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--pairs", nargs="+", default=["bm25:hybrid", "bm25:lm", "lm:hybrid"])
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    res = {p: compare_pair(*p.split(":"), args.model) for p in args.pairs}
    text = json.dumps(res, indent=1)
    if args.out:
        Path(args.out).write_text(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
