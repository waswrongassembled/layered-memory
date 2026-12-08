#!/usr/bin/env python3
"""MemDerive / DeriveMem harness (roadmap M9, ADR-0029).

Reimplements the parts of DerivEval needed to compare layered-memory with
BM25 under one fixed answer model, without running DerivEval itself:

  - data: DeriveMem formal-set-v1.16 snapshot (CC BY 4.0) under
    $LM_DATA_DIR/memderive/src-DeriveMem-67C6/benchmark/data
  - BM25 baseline as in DerivEval `persistent_retrieval_v3_session_documents`:
    one document per session, tokens [a-z0-9]+, k1 1.5, b 0.75, sessions
    whose last event is at or before the question time, top k = 15
  - answer prompt v9 ("answering_v9_checkpoint_safe_persona"), copied from
    DerivEval `benchmarks/derivemem/prompts.py` (MIT licence, (c) 2026
    DerivEval contributors), memory mode
  - answer model: one fixed Claude model via `claude -p` (decided
    2026-12-07), no tools, answers cached per (system, model, prompt hash)
  - scoring: DeriveMem `benchmark/scoring/score.py` from the snapshot,
    unchanged (deterministic)

Usage:
  python testbed/memderive/harness.py run --system bm25 [--worlds tripops_w1] [--limit N] [--model haiku]
  python testbed/memderive/harness.py score --system bm25 [--worlds ...] [--out F]
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORLDS = ["tripops_w1", "tripops_w2", "tripops_w3", "tripops_w4", "shopops_w1", "shopops_w2", "shopops_w3",
          "eduops_w1", "eduops_w2", "eduops_w3"]
DEV_WORLDS = ["tripops_w1", "shopops_w1", "eduops_w1"]
TOP_K = 15
LOCK = threading.Lock()


def data_root() -> Path:
    return Path(os.environ.get("LM_DATA_DIR", "~/layered-memory-data")).expanduser() / "memderive"


def bench_dir() -> Path:
    return data_root() / "src-DeriveMem-67C6"


def out_dir() -> Path:
    d = data_root() / "runs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------------------
# data
# ---------------------------------------------------------------------------

def iso(time_text: str) -> str:
    """'2026-01-05 09:00' -> '2026-01-05T09:00:00' (DerivEval adapter)."""
    t = time_text.replace(" ", "T")
    return t + (":00" if len(time_text) == 16 else "")


def instant(ts: str) -> datetime:
    d = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return (d if d.tzinfo else d.replace(tzinfo=UTC)).astimezone(UTC)


def load_world(world: str) -> dict:
    d = bench_dir() / "benchmark" / "data" / world
    events = [json.loads(line) for line in open(d / "chronicle.jsonl") if line.strip()]
    queries = [json.loads(line) for line in open(d / "queries.jsonl") if line.strip()]
    sessions, order = defaultdict(list), []
    for i, e in enumerate(events):
        sid = str(e.get("session_id") or f"event-{i:06d}")
        if sid not in sessions:
            order.append(sid)
        sessions[sid].append(e)
    return {"world": world, "dir": d, "events": events, "queries": queries,
            "sessions": [(sid, sessions[sid]) for sid in order]}


def session_document(sid, events):
    lines = [f"[session_id: {sid}]"]
    for e in events:
        content = f"[event_id: {e['event_id']}][time: {e['time']}][source: {e.get('source') or 'unknown'}] {e.get('text') or ''}"
        lines.append(f"[event_id: {e['event_id']}][time: {iso(e['time'])}][role: user]"
                     f"[speaker: {e.get('source') or 'unknown'}] {content}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# BM25 (DerivEval backends/retrieval.py)
# ---------------------------------------------------------------------------

def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


class BM25:
    def __init__(self, documents, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.docs = [tokenize(d) for d in documents]
        self.avg = sum(map(len, self.docs)) / max(len(self.docs), 1)
        self.freq = [Counter(d) for d in self.docs]
        df = Counter()
        for d in self.docs:
            df.update(set(d))
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query):
        out = []
        for freq, doc in zip(self.freq, self.docs):
            s = 0.0
            for t in tokenize(query):
                tf = freq.get(t, 0)
                if tf:
                    s += self.idf.get(t, 0.0) * tf * (self.k1 + 1) / (
                        tf + self.k1 * (1 - self.b + self.b * len(doc) / max(self.avg, 1)))
            out.append(s)
        return out


def bm25_context(world: dict, question: str, as_of: str, k: int = TOP_K) -> list[dict]:
    """Top-k session documents visible at as_of: [{"text","source_id","timestamp","event_ids"}]."""
    cutoff = instant(as_of)
    docs = []
    for sid, evs in world["sessions"]:
        ts = max((iso(e["time"]) for e in evs), key=instant)
        if instant(ts) <= cutoff:
            docs.append({"text": session_document(sid, evs), "source_id": sid, "timestamp": ts,
                         "event_ids": [e["event_id"] for e in evs]})
    if not docs:
        return []
    scores = BM25([d["text"] for d in docs]).scores(question)
    ranked = sorted(range(len(docs)), key=lambda i: (-scores[i], i))[:k]
    return [docs[i] for i in ranked]


# ---------------------------------------------------------------------------
# answer prompt v9 (DerivEval benchmarks/derivemem/prompts.py, MIT)
# ---------------------------------------------------------------------------

LABELS = "answerable | closed_world_zero | unanswerable_incomplete"
_PERSONAS = {"tripops_w1": ("a traveler named Vera", "trips"), "tripops_w2": ("a traveler named Joren", "trips"),
             "tripops_w3": ("a traveler named Petra", "trips"), "tripops_w4": ("a traveler named Soren", "trips"),
             "tripops": ("a traveler named Dana", "trips"), "shopops_w3": ("a shopper named Wren", "orders"),
             "shopops_w2": ("a shopper named Dara", "orders"), "shopops": ("a shopper named Rina", "orders"),
             "eduops_w3": ("a student named Teo", "courses"), "eduops_w2": ("a student named Isla", "courses"),
             "eduops": ("a student named Milo", "courses")}
_EVIDENCE_RULE = ('- "witness_ids": the minimal set of event ids that prove the answer. Include the policy/rule '
                  'events you relied on and the events showing that superseded facts no longer hold. Do not cite '
                  'stale or merely related events.')


def _persona(world):
    for prefix, spec in _PERSONAS.items():
        if world.startswith(prefix):
            return spec
    return _PERSONAS["tripops"]


def memory_prompt(world: str, query: dict, lines: list[str]) -> str:
    persona, unit = _persona(world)
    intro = (f"You assist with questions about a long-running work activity log of {persona}. "
             f"The log uses fictional places and internal company policies.")
    block = ("A memory system has stored the log; below are the memories it retrieved for this question "
             "(each lists its source event ids):\n" + ("\n".join(lines) if lines else "(no memories retrieved)"))
    judge = "Judge only from the retrieved memories above."
    rules = (f'- "answerability" must be one of: {LABELS}.\n  * answerable: the information supports a definite '
             f'answer.\n  * closed_world_zero: the answer is zero/empty AND the relevant records are explicitly '
             f'declared complete or fully synced. Mere absence of mentions is not enough.\n  * '
             f'unanswerable_incomplete: the needed records are missing or explicitly incomplete, so no exact '
             f'answer is possible; set "answer" to null.\n- Keep different {unit} apart, and do not trust facts '
             f'that later information shows were superseded (canceled, corrected, replaced).\n- Booleans as '
             f'true/false, totals as plain numbers, dates as YYYY-MM-DD, lists as JSON arrays.')
    schema = ('{"query_id": "' + query["query_id"] + '", "answerability": "...", "answer": ..., '
              '"witness_ids": [...], "reasoning": "..."}')
    return (f"{intro}\n\n{block}\n\nQuestion ({query['query_id']}), to be answered as of "
            f"{query['as_of'].replace('T', ' ')}:\n{query['question']}\n\nAnswering rules:\n- {judge} Do not rely "
            f"on outside world knowledge; places and policies here are fictional.\n{rules}\n{_EVIDENCE_RULE}\n\n"
            f"Respond with a single JSON object and nothing else:\n{schema}")


def context_line(item: dict, provenance: str) -> str:
    """DerivEval format_memory_context_line: source_id | timestamp | provenance | text."""
    return f"{item['source_id']} | {item['timestamp']} | {provenance} | {item['text']}"


def extract_json_object(text: str) -> dict:
    try:
        v = json.loads(text)
        if isinstance(v, dict):
            return v
    except (json.JSONDecodeError, TypeError):
        pass
    dec = json.JSONDecoder()
    for i, ch in enumerate(text or ""):
        if ch == "{":
            try:
                v, _ = dec.raw_decode(text[i:])
            except json.JSONDecodeError:
                continue
            if isinstance(v, dict):
                return v
    raise ValueError("no JSON object")


# ---------------------------------------------------------------------------
# answer model
# ---------------------------------------------------------------------------

def call_model(model: str, prompt: str, cwd: str) -> dict:
    cmd = ["claude", "-p", "--model", model, "--setting-sources", "", "--strict-mcp-config", "--tools", "",
           "--no-session-persistence", "--output-format", "json", prompt]
    t0 = time.monotonic()
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=600)
    secs = round(time.monotonic() - t0, 1)
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"error": (r.stderr or r.stdout)[-300:], "seconds": secs}
    usage = next(iter((d.get("modelUsage") or {}).values()), {})
    return {"text": d.get("result"), "is_error": d.get("is_error"), "seconds": secs,
            "model_id": usage.get("canonicalModel"), "cost_usd": d.get("total_cost_usd")}


def answers_path(system: str, model: str) -> Path:
    return out_dir() / f"answers-{system}-{model}.jsonl"


def load_answers(system: str, model: str) -> dict:
    p = answers_path(system, model)
    out = {}
    if p.exists():
        for line in p.read_text().splitlines():
            r = json.loads(line)
            out[r["key"]] = r
    return out


def answer_all(system: str, model: str, tasks: list[dict], workers: int = 3) -> None:
    """tasks: [{"key", "world", "query_id", "checkpoint", "prompt"}]; cached by key + prompt hash."""
    done = load_answers(system, model)
    todo = []
    for t in tasks:
        t["prompt_hash"] = hashlib.sha256(t["prompt"].encode()).hexdigest()[:16]
        k = f"{t['key']}:{t['prompt_hash']}"
        if k not in done:
            todo.append((k, t))
    print(f"[{system}/{model}] {len(tasks)} tasks, {len(tasks) - len(todo)} cached, {len(todo)} to call",
          file=sys.stderr, flush=True)
    cwd = tempfile.mkdtemp(prefix="lm-memderive-")
    path = answers_path(system, model)

    def one(item):
        k, t = item
        res = call_model(model, t["prompt"], cwd)
        try:
            pred = extract_json_object(res.get("text") or "")
        except ValueError:
            pred = None
        return {"key": k, "world": t["world"], "query_id": t["query_id"], "checkpoint": t.get("checkpoint"),
                "prediction": pred, "error": res.get("error"), "seconds": res.get("seconds"),
                "model_id": res.get("model_id")}

    failed = 0
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for i, rec in enumerate(ex.map(one, todo), 1):
            if rec["prediction"] is None:
                failed += 1
                if rec["error"] and "limit" in rec["error"].lower():
                    print(f"usage limit: {rec['error'][:120]}", file=sys.stderr)
                    break
                continue  # retried next run
            with LOCK, open(path, "a") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if i % 50 == 0:
                print(f"  {i}/{len(todo)} done, {failed} failed", file=sys.stderr, flush=True)
    print(f"[{system}/{model}] done, {failed} failed", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# systems
# ---------------------------------------------------------------------------

def bm25_tasks(world: dict, queries: list[dict], checkpoint=None) -> list[dict]:
    out = []
    for q in queries:
        items = bm25_context(world, q["question"], q["as_of"])
        lines = [context_line(i, "bm25") for i in items]
        out.append({"key": f"{world['world']}:{checkpoint or 'end'}:{q['query_id']}", "world": world["world"],
                    "query_id": q["query_id"], "checkpoint": checkpoint,
                    "prompt": memory_prompt(world["world"], q, lines)})
    return out


def system_tasks(system: str, world: dict, queries: list[dict], checkpoint=None) -> list[dict]:
    if system == "bm25":
        return bm25_tasks(world, queries, checkpoint)
    if system in ("lm", "hybrid"):
        import adapter  # layered-memory context (adapter.py)
        return adapter.tasks(world, queries, checkpoint, hybrid=system == "hybrid")
    if system == "mcp":
        import adapter  # hybrid context through the MCP server's recall on lm_pool (ADR-0030)
        return adapter.mcp_tasks(world, queries, checkpoint)
    raise ValueError(system)


# ---------------------------------------------------------------------------
# scoring (DeriveMem benchmark/scoring/score.py, unchanged)
# ---------------------------------------------------------------------------

def score_world(system: str, model: str, world: str, query_ids=None) -> dict:
    sys.path.insert(0, str(bench_dir()))
    from benchmark.scoring.score import score  # noqa: E402
    answers = [r for r in load_answers(system, model).values() if r["world"] == world and not r["checkpoint"]]
    latest = {}
    for r in answers:
        latest[r["query_id"]] = r["prediction"] | {"query_id": r["query_id"]}
    tmp = Path(tempfile.mkstemp(suffix=".jsonl")[1])
    tmp.write_text("".join(json.dumps(p) + "\n" for p in latest.values()))
    return score(tmp, bench_dir() / "benchmark" / "data" / world / "gold.json", query_ids)


# ---------------------------------------------------------------------------
# maintenance: fixed 132-question panel at five checkpoints (paper Q3)
# ---------------------------------------------------------------------------

def checkpoints(world: dict) -> list[dict]:
    rows = [json.loads(line) for line in open(world["dir"] / "checkpoints.jsonl") if line.strip()]
    return [r for r in rows if r.get("type") == "checkpoint"]


def maintenance_tasks(system: str, world: dict) -> list[dict]:
    out = []
    for c in checkpoints(world):
        qs = [{"query_id": g["query_id"], "as_of": c["as_of"], "question": g["question"]} for g in c["panel_gold"]]
        out += system_tasks(system, world, qs, c["checkpoint_id"])
    return out


def score_maintenance(system: str, model: str, worlds: list[str]) -> dict:
    """Per query and checkpoint: correct (answer and answerability as in
    score.py). Refresh: gold changed since the previous checkpoint and the
    system is right at the new one. Preservation: gold unchanged, system was
    right before and is right again. Plus DeriveMem checkpoint_metrics."""
    sys.path.insert(0, str(bench_dir()))
    from benchmark.scoring import checkpoint_metrics as cm  # noqa: E402
    from benchmark.scoring.score import ANSWER_LABELS, answer_matches  # noqa: E402
    answers = {(r["world"], r["checkpoint"], r["query_id"]): r["prediction"]
               for r in load_answers(system, model).values() if r["checkpoint"]}
    refresh = [0, 0]
    preserve = [0, 0]
    per_world = {}
    for w in worlds:
        cps = checkpoints(load_world(w))
        gold_states, correct = defaultdict(list), defaultdict(list)
        for c in cps:
            for g in c["panel_gold"]:
                p = answers.get((w, c["checkpoint_id"], g["query_id"])) or {}
                ok_ab = p.get("answerability") == g["answerability"]
                if g["answerability"] in ANSWER_LABELS:
                    ok = answer_matches(p.get("answer"), g["gold_answer"]) or any(
                        answer_matches(p.get("answer"), a) for a in g.get("accepted_aliases", []))
                else:
                    ok = ok_ab
                gold_states[g["query_id"]].append(json.dumps([g["answerability"], g.get("gold_answer")],
                                                             sort_keys=True))
                correct[g["query_id"]].append(bool(ok))
        for q, states in gold_states.items():
            for i in range(1, len(states)):
                if states[i] != states[i - 1]:
                    refresh[1] += 1
                    refresh[0] += correct[q][i]
                elif correct[q][i - 1]:
                    preserve[1] += 1
                    preserve[0] += correct[q][i]
        per_world[w] = cm.summarize(dict(gold_states), dict(correct))
    return {"refresh": round(refresh[0] / refresh[1], 4) if refresh[1] else None, "refresh_n": refresh[1],
            "preservation": round(preserve[0] / preserve[1], 4) if preserve[1] else None,
            "preservation_n": preserve[1], "per_world": per_world}


def compare(systems: list[str], model: str) -> dict:
    """Aggregate per-query scores over worlds: all, dev, held-out, per family."""
    metrics = ("answer_ok", "witnessed", "evidence_precision", "evidence_recall", "witness_f1", "stale_belief_hit")
    out = {}
    for system in systems:
        rows = []
        for w in WORLDS:
            for r in score_world(system, model, w)["per_query"]:
                r = dict(r)
                r["world"] = w
                r["split"] = "dev" if w in DEV_WORLDS else "held_out"
                r["witnessed"] = r["answer_ok"] and r["evidence_recall"] >= 0.5 and r["evidence_precision"] >= 0.5
                rows.append(r)

        def agg(sel):
            n = len(sel)
            return {"queries": n, **{m: round(sum(float(x[m]) for x in sel) / n, 4) for m in metrics}} if n else {}

        out[system] = {"all": agg(rows), "dev": agg([r for r in rows if r["split"] == "dev"]),
                       "held_out": agg([r for r in rows if r["split"] == "held_out"]),
                       "by_family": {f: agg([r for r in rows if r["family"] == f])
                                     for f in sorted({r["family"] for r in rows})},
                       "by_domain": {d: agg([r for r in rows if r["world"].startswith(d)])
                                     for d in ("tripops", "shopops", "eduops")}}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    cp = sub.add_parser("compare")
    cp.add_argument("--systems", nargs="*", default=["bm25", "lm"])
    cp.add_argument("--model", default="haiku")
    cp.add_argument("--out")
    for name in ("run", "score", "maintain", "maintain-score"):
        p = sub.add_parser(name)
        p.add_argument("--system", choices=["bm25", "lm", "hybrid", "mcp"], required=True)
        p.add_argument("--worlds", nargs="*", default=WORLDS)
        p.add_argument("--model", default="haiku")
        p.add_argument("--limit", type=int)
        p.add_argument("--workers", type=int, default=3)
        p.add_argument("--out")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        out = compare(args.systems, args.model)
        print(json.dumps({s_: {k: v for k, v in d.items() if k in ("all", "dev", "held_out")} for s_, d in out.items()},
                         indent=1))
        if args.out:
            Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
        return 0
    if args.cmd == "maintain":
        tasks = []
        for w in args.worlds:
            tasks += maintenance_tasks(args.system, load_world(w))
        answer_all(args.system, args.model, tasks, args.workers)
        return 0
    if args.cmd == "maintain-score":
        out = score_maintenance(args.system, args.model, args.worlds)
        print(json.dumps({k: v for k, v in out.items() if k != "per_world"}, indent=1))
        if args.out:
            Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
        return 0
    if args.cmd == "run":
        tasks = []
        for w in args.worlds:
            world = load_world(w)
            qs = world["queries"][: args.limit] if args.limit else world["queries"]
            tasks += system_tasks(args.system, world, qs)
        answer_all(args.system, args.model, tasks, args.workers)
        return 0
    summary = {}
    for w in args.worlds:
        world = load_world(w)
        ids = [q["query_id"] for q in world["queries"]][: args.limit] if args.limit else None
        s = score_world(args.system, args.model, w, ids)
        summary[w] = {k: v for k, v in s.items() if k not in ("per_query", "predictions")}
    print(json.dumps({w: {k: s.get(k) for k in ("queries", "answer_accuracy", "witnessed_accuracy",
                                                "mean_witness_f1", "stale_belief_rate")}
                      for w, s in summary.items()}, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(summary, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    raise SystemExit(main())
