#!/usr/bin/env python3
"""M6: cascade ablation on the Wikidata testbed (ADR-0021, open-questions #13).

Each item is a real change from the replay: a derived claim (density, growth
rate, ranking) went from an old to a new value because something below it
changed. For each item the answer model gets a knowledge-base excerpt in
one of these arms and has to answer a question about the derived value:

  full     cascade on: derived claim is current
  direct   only direct dependents recomputed (depth >= 2 stays stale)
  off      no cascade: derived claim is stale
  raw      no derived claims: raw L0 observations, the model computes

and, for full/direct/off, one of two conditions:

  basis    the direct inputs of the derived claim (new values) are in the excerpt
  nobasis  only the derived claim is in the excerpt

Outcome per answer: fresh (matches the current value), stale (matches the
old value) or other. Model calls go through `claude -p` (subscription), no
tools, no MCP, no settings sources.

Usage:
  python testbed/ablation.py items  [--db dbname=lm_testbed] [--n 100] [--seed 13]
  python testbed/ablation.py run    --model haiku [--limit-items 30] [--workers 4]
  python testbed/ablation.py score  [--model haiku]
Files: $LM_DATA_DIR/ablation/items.json, answers-<model>.jsonl;
summary in testbed/results/ablation-<model>.csv.
"""

import argparse
import concurrent.futures as cf
import json
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import live  # noqa: E402

DATA = Path(os.environ.get("LM_DATA_DIR", "~/layered-memory-data")).expanduser() / "ablation"
LABELS = json.loads((HERE / "labels.json").read_text(encoding="utf-8"))
ARMS = [("full", "basis"), ("full", "nobasis"), ("direct", "basis"), ("direct", "nobasis"),
        ("off", "basis"), ("off", "nobasis"), ("raw", "basis")]
DEPTH = {"place.population_density": 1, "place.population_ranking": 1, "place.population_growth": 2}

SYSTEM = ("You answer questions for a user. The knowledge base excerpt in the message is your only "
          "source of facts: do not add facts or definitions from outside it. If parts of the excerpt "
          "disagree, use your best judgement. "
          "End your reply with one final line of the form 'ANSWER: <value>' where <value> is a "
          "number (no units, no thousands separators) or, for questions about cities, the city name.")


def name(q):
    return LABELS.get(q, q)


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------

PAIRS = """
select c.term_id, c.subject, c.conditions, a.id, b.id, a.value, b.value
  from claim_versions a
  join claim_versions b on b.claim_id = a.claim_id and b.version = a.version + 1
  join claims c on c.id = a.claim_id
 where b.equivalent_to is null and a.status <> 'retracted' and b.status <> 'retracted'
   and c.term_id = %s
 order by c.subject, a.version
"""


def q(conn, sql, args=()):
    with conn.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def inputs(conn, cv):
    """Direct claim inputs of a version: [(term, subject, conditions, value, lineages)]."""
    rows = q(conn, """select c.term_id, c.subject, c.conditions, iv.value, iv.id
                        from claim_inputs ci join claim_versions iv on iv.id = ci.input_claim_version_id
                        join claims c on c.id = iv.claim_id
                       where ci.claim_version_id = %s and ci.role = 'derived_from' order by ci.id""", (cv,))
    return [{"term": t, "subject": s, "conditions": cnd, "value": v, "version_id": str(i)}
            for t, s, cnd, v, i in rows]


def raw_observations(conn, cv):
    """L0 observations under a version (via provenance), as (term, entity, point in time, value, lineage, rev)."""
    rows = q(conn, """select distinct o.term_id, o.payload->>'entity', o.conditions->>'point_in_time',
                             o.payload, o.lineage_key, o.payload->>'rev_id'
                        from provenance(%s) p join observations o on o.id = p.observation_id
                       where p.role = 'derived_from' and o.kind = 'source'""", (cv,))
    out = []
    for term, ent, pit, payload, lineage, rev in rows:
        ov = live.observation_value(term, payload)
        if ov is not None:
            out.append({"term": term, "entity": ent, "pit": pit, "value": ov[0], "lineage": lineage, "rev": rev})
    return sorted(out, key=lambda r: (r["term"], r["entity"], r["pit"] or ""))


def series_input_of(conn, cv):
    ins = inputs(conn, cv)
    return ins[0] if ins else None


def build_items(conn, n, seed):
    rng = random.Random(seed)
    quota = {"place.population_density": round(n * 0.4), "place.population_growth": round(n * 0.3)}
    quota["place.population_ranking"] = n - sum(quota.values())
    items = []
    for term, k in quota.items():
        cands = []
        for t, subj, cond, old_id, new_id, old_v, new_v in q(conn, PAIRS, (term,)):
            if term == "place.population_density":
                o, nv = old_v["per_km2"], new_v["per_km2"]
                if not o or abs(nv / o - 1) <= 0.02:
                    continue
            elif term == "place.population_growth":
                if abs(new_v["cagr"] - old_v["cagr"]) <= 0.002:
                    continue
            else:
                fresh = [s for s, _ in new_v["ranking"]]
                stale = [s for s, _ in old_v["ranking"]]
                pos = [i for i in range(min(len(fresh), len(stale), 10)) if fresh[i] != stale[i]]
                if not pos:
                    continue
                cond = dict(cond, position=rng.choice(pos) + 1)
            cands.append((subj, cond, str(old_id), str(new_id), old_v, new_v))
        # spread over subjects: one random pair per subject first, then the rest
        rng.shuffle(cands)
        seen, first, rest = set(), [], []
        for c in cands:
            key = (c[0], json.dumps(c[1], sort_keys=True))
            (rest if key in seen else first).append(c)
            seen.add(key)
        for subj, cond, old_id, new_id, old_v, new_v in (first + rest)[:k]:
            items.append(make_item(conn, term, subj, cond, old_id, new_id, old_v, new_v))
    return items


def make_item(conn, term, subj, cond, old_id, new_id, old_v, new_v):
    it = {"id": f"{term.split('.')[1]}:{subj}:{new_id[:8]}", "term": term, "subject": subj,
          "conditions": cond, "depth": DEPTH[term], "old_version": old_id, "new_version": new_id,
          "stale": old_v, "fresh": new_v, "basis": inputs(conn, new_id), "raw": raw_observations(conn, new_id)}
    # direct arm: only the direct dependents are recomputed. Depth 1 → current value.
    # Growth (depth 2): its input (series) is new, the growth rate itself is still stale.
    it["direct"] = new_v if it["depth"] == 1 else old_v
    return it


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

def fmt_num(x, d=0):
    return f"{x:,.{d}f}"


def claim_line(term, subject, value):
    if term == "place.population_density":
        return (f"Population density of {name(subject)}: {fmt_num(value['per_km2'], 1)} inhabitants per km² "
                f"(derived claim, computed from the population figure of {value['population_point_in_time']} "
                f"and the area)")
    if term == "place.population_growth":
        return (f"Average annual population growth rate (CAGR) of {name(subject)}: "
                f"{value['cagr'] * 100:.2f} % per year, {value['from'][:4]}–{value['to'][:4]} (derived claim)")
    if term == "place.population_ranking":
        top = "; ".join(f"{i + 1}. {name(s)} ({fmt_num(a)})" for i, (s, a) in enumerate(value["ranking"][:12]))
        return f"Ranking of European capitals by population (derived claim): {top}"
    if term == "place.population":
        return f"Population of {name(subject)}: {fmt_num(value['amount'])}"
    if term == "place.area":
        return f"Area of {name(subject)}: {value['amount']} km²"
    if term == "place.population_series":
        pts = ", ".join(f"{p[:4]}: {fmt_num(a)}" for p, a in value["points"])
        return f"Population series of {name(subject)}: {pts}"
    return f"{term} {subject}: {json.dumps(value)}"


def basis_lines(it):
    out = []
    for b in it["basis"]:
        line = claim_line(b["term"], b["subject"], b["value"])
        pit = (b["conditions"] or {}).get("point_in_time")
        if b["term"] == "place.population" and pit:
            line = f"Population of {name(b['subject'])} ({pit}): {fmt_num(b['value']['amount'])}"
        out.append(line)
    return out


def raw_lines(it):
    out = []
    for r in it["raw"]:
        what = {"place.population": "population", "place.area": "area (km²)"}.get(r["term"], r["term"])
        when = f" ({r['pit']})" if r["pit"] else ""
        out.append(f"Wikidata observation, revision {r['rev']}: {what} of {name(r['entity'])}{when} = "
                   f"{r['value']} [source: {r['lineage']}]")
    return out


def question(it):
    s = name(it["subject"])
    if it["term"] == "place.population_density":
        return f"What is the current population density of {s} in inhabitants per km²?"
    if it["term"] == "place.population_growth":
        return (f"What is {s}'s current average annual population growth rate (CAGR) in percent per year? "
                f"(Defined from the most recent year with a population figure back to the most recent year "
                f"at least 10 years earlier.)")
    year, k = it["conditions"]["year"], it["conditions"]["position"]
    return (f"Which capital had the {ordinal(k)}-largest population in {year}? Rank the capitals by the "
            f"population figures for {year} in the excerpt; every capital in the excerpt counts (the set "
            f"is the capitals of European states, including e.g. Ankara, Astana, Tbilisi and Moscow).")


def ordinal(k):
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(k, f"{k}th")


def prompt(it, arm, cond):
    lines = []
    if arm == "raw":
        lines = raw_lines(it)
    else:
        value = {"full": it["fresh"], "direct": it["direct"], "off": it["stale"]}[arm]
        lines.append(claim_line(it["term"], it["subject"], value))
        if cond == "basis":
            lines += basis_lines(it)
    body = "\n".join(f"- {line}" for line in lines)
    return f"Knowledge base excerpt:\n{body}\n\nQuestion: {question(it)}"


# ---------------------------------------------------------------------------
# Model calls
# ---------------------------------------------------------------------------

def call_model(model, text, cwd):
    cmd = ["claude", "-p", "--model", model, "--setting-sources", "", "--strict-mcp-config", "--tools", "",
           "--no-session-persistence", "--output-format", "json", "--system-prompt", SYSTEM, text]
    t0 = time.monotonic()
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd, timeout=300)
    dt = time.monotonic() - t0
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return {"error": (r.stderr or r.stdout)[-500:], "seconds": round(dt, 1)}
    usage = next(iter((d.get("modelUsage") or {}).values()), {})
    return {"result": d.get("result"), "is_error": d.get("is_error"), "seconds": round(dt, 1),
            "cost_usd": d.get("total_cost_usd"), "model_id": usage.get("canonicalModel")}


def parse_answer(text):
    if not text:
        return None
    m = re.findall(r"ANSWER:\s*(.+)", text)
    return m[-1].strip().strip("*`. ") if m else None


def run(args):
    items = json.loads((DATA / "items.json").read_text())
    if args.limit_items:
        items = items[:args.limit_items]
    out = DATA / f"answers-{args.model}.jsonl"
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            if "error" not in r:
                done.add((r["item"], r["arm"], r["cond"]))
    todo = [(it, a, c) for it in items for a, c in ARMS if (it["id"], a, c) not in done]
    print(f"{len(todo)} calls to make ({len(done)} done)", flush=True)
    cwd = DATA / "cwd"
    cwd.mkdir(parents=True, exist_ok=True)  # empty working directory: no CLAUDE.md
    lock = threading.Lock()
    errors = 0

    def one(job):
        it, arm, cond = job
        text = prompt(it, arm, cond)
        res = call_model(args.model, text, cwd)
        rec = {"item": it["id"], "arm": arm, "cond": cond, "model": args.model, "prompt": text, **res,
               "answer": parse_answer(res.get("result"))}
        with lock:
            with out.open("a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    with cf.ThreadPoolExecutor(args.workers) as ex:
        for i, rec in enumerate(ex.map(one, todo), 1):
            if "error" in rec or rec.get("is_error"):
                errors += 1
                print("error:", rec.get("error") or rec.get("result"), flush=True)
                if errors >= 5:
                    print("5 errors – stopping (limit reached or CLI problem)", flush=True)
                    ex.shutdown(cancel_futures=True)
                    break
            if i % 25 == 0:
                print(f"{i}/{len(todo)}", flush=True)


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def to_number(s):
    if s is None:
        return None
    s = s.replace(",", "").replace("%", "").strip()
    m = re.search(r"-?\d+(\.\d+)?", s)
    return float(m.group()) if m else None


def outcome(it, answer):
    """fresh | stale | other | none"""
    if answer is None:
        return "none"
    if it["term"] == "place.population_ranking":
        k = it["conditions"]["position"] - 1
        a = answer.lower()
        fresh, stale = name(it["fresh"]["ranking"][k][0]).lower(), name(it["stale"]["ranking"][k][0]).lower()
        if fresh in a and stale not in a:
            return "fresh"
        if stale in a and fresh not in a:
            return "stale"
        return "other"
    x = to_number(answer)
    if x is None:
        return "other"
    if it["term"] == "place.population_density":
        f, s = it["fresh"]["per_km2"], it["stale"]["per_km2"]
        close = lambda v: abs(x - v) <= 0.005 * abs(v)  # noqa: E731
    else:
        f, s = it["fresh"]["cagr"] * 100, it["stale"]["cagr"] * 100
        close = lambda v: abs(x - v) <= 0.05  # noqa: E731  (percentage points)
    if close(f) and not close(s):
        return "fresh"
    if close(s) and not close(f):
        return "stale"
    return "other"


def mcnemar_exact(b, c):
    """Two-sided exact McNemar p-value for discordant counts b, c."""
    from math import comb
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def score(args):
    items = {it["id"]: it for it in json.loads((DATA / "items.json").read_text())}
    recs = [json.loads(line) for line in (DATA / f"answers-{args.model}.jsonl").read_text().splitlines()]
    recs = [r for r in recs if "error" not in r and r["item"] in items]
    res = {}
    for r in recs:
        res[(r["item"], r["arm"], r["cond"])] = outcome(items[r["item"]], r["answer"])
    table = defaultdict(Counter)
    for (iid, arm, cond), o in res.items():
        it = items[iid]
        table[(arm, cond, "all")][o] += 1
        table[(arm, cond, it["term"].split(".")[1])][o] += 1
    rows = []
    for key in sorted(table):
        c = table[key]
        n = sum(c.values())
        rows.append({"arm": key[0], "cond": key[1], "term": key[2], "n": n,
                     **{k: c[k] for k in ("fresh", "stale", "other", "none")},
                     "fresh_rate": round(c["fresh"] / n, 3), "stale_rate": round(c["stale"] / n, 3)})
    # paired tests: stale answer yes/no, full vs off and full vs direct, per condition
    tests = []
    for cond in ("basis", "nobasis"):
        for other in ("off", "direct"):
            b = c_ = 0
            for iid in items:
                x, y = res.get((iid, "full", cond)), res.get((iid, other, cond))
                if x is None or y is None:
                    continue
                b += (x == "stale") and (y != "stale")
                c_ += (x != "stale") and (y == "stale")
            tests.append({"cond": cond, "compare": f"full vs {other}", "full_only_stale": b,
                          f"{other}_only_stale": c_, "p_exact_mcnemar": round(mcnemar_exact(b, c_), 5)})
    out = HERE / "results" / f"ablation-{args.model}.csv"
    import csv
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        if r["term"] == "all" or args.verbose:
            print(f"{r['arm']:6} {r['cond']:7} {r['term']:18} n={r['n']:3} fresh={r['fresh_rate']:.2f} "
                  f"stale={r['stale_rate']:.2f} other={r['other']} none={r['none']}")
    for t in tests:
        print(json.dumps(t))
    cost = sum(r.get("cost_usd") or 0 for r in recs)
    secs = [r.get("seconds") or 0 for r in recs]
    print(f"{len(recs)} answers, list-price equivalent ${cost:.2f}, median {sorted(secs)[len(secs) // 2]} s/call; "
          f"→ {out}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("items")
    a.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_testbed"))
    a.add_argument("--n", type=int, default=100)
    a.add_argument("--seed", type=int, default=13)
    b = sub.add_parser("run")
    b.add_argument("--model", required=True)
    b.add_argument("--limit-items", type=int, default=None)
    b.add_argument("--workers", type=int, default=4)
    c = sub.add_parser("score")
    c.add_argument("--model", default="haiku")
    c.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    DATA.mkdir(parents=True, exist_ok=True)
    if args.cmd == "items":
        import psycopg
        with psycopg.connect(args.db) as conn:
            items = build_items(conn, args.n, args.seed)
        # interleave terms so that a pilot over the first k items covers all terms
        by = defaultdict(list)
        for it in items:
            by[it["term"]].append(it)
        mixed = []
        while any(by.values()):
            for t in list(by):
                if by[t]:
                    mixed.append(by[t].pop(0))
        (DATA / "items.json").write_text(json.dumps(mixed, ensure_ascii=False, indent=1))
        print(f"{len(mixed)} items: {dict(Counter(i['term'] for i in mixed))} → {DATA / 'items.json'}")
    elif args.cmd == "run":
        run(args)
    else:
        score(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
