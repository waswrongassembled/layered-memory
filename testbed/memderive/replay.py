#!/usr/bin/env python3
"""MemDerive replay into layered-memory (roadmap M9, ADR-0029).

Per world, session by session in log order (the memory is updated, never
rebuilt): the session's events go to L0, the worker derives md.facts (model
extraction from the cache) and md.state until idle. At each maintenance
checkpoint (after its boundary session) and at the end, the context for the
due questions is assembled and written to
$LM_DATA_DIR/memderive/contexts-lm.jsonl:

  - up to 10 md.state entries (current or retracted values with history),
    ranked by BM25 against the question, each with its event ids;
  - up to 5 raw sessions from L0, ranked as in the BM25 baseline.

After each world: loss-free check (incremental state == full recomputation
from current L0 and the extraction cache) and provenance.

--scope-per-world (shared pool, ADR-0030): each world is the memory of one
agent project: its events go to a project scope of its own under
org:memderive, the derived claims follow them there (schema/027).

Usage (fresh DB: make memderive-db):
  python testbed/memderive/replay.py [--db dbname=lm_memderive] [--worlds ...] [--out results.csv]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import derive  # noqa: E402
import harness  # noqa: E402
import load_l0  # noqa: E402
import reference as ref1  # noqa: E402
from worker import Worker  # noqa: E402

ACTOR = "00000000-0000-0000-0001-000000000013"
NS = uuid.UUID("5d0c7a1e-2b1f-4c55-9a51-6c6d1e0a0004")
N_STATE, N_DIRECT, N_SESSIONS = 10, 5, 5


ORG_SCOPE = str(uuid.uuid5(NS, "scope|org:memderive"))


def world_scope(world):
    return str(uuid.uuid5(NS, f"scope|{world}"))


def ensure_world_scopes(conn, worlds):
    with conn.cursor() as cur:
        cur.execute("""insert into scopes (id, parent_id, kind, name) values (%s, %s, 'org', 'org:memderive')
                       on conflict (id) do nothing""", (ORG_SCOPE, derive.SCOPE_PUBLIC))
        for w in worlds:
            cur.execute("""insert into scopes (id, parent_id, kind, name) values (%s, %s, 'project', %s)
                           on conflict (id) do nothing""", (world_scope(w), ORG_SCOPE, f"project:memderive-{w}"))
    conn.commit()


def observation(world, e, scope=None):
    return {"id": str(uuid.uuid5(NS, f"{world}|{e['event_id']}")), "scope_id": scope or derive.SCOPE_PUBLIC,
            "kind": "source", "term_id": "md.event",
            "payload": {"entity": f"{world}/{e['event_id']}", "world": world, "event_id": e["event_id"],
                        "session": e["session_id"], "time": e["time"], "raw": e},
            "conditions": {}, "lineage_key": f"src:{e.get('source') or 'unknown'}",
            "observed_at": harness.iso(e["time"]) + "Z", "recorded_by": ACTOR, "supersedes_observation_id": None}


def state_entries(conn, world):
    """One entry per subject ("subject card"): all its md.state values with
    history, ordered by attribute; event ids of all of them."""
    with conn.cursor() as cur:
        cur.execute(f"""select c.subject, cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                         where c.term_id = 'md.state' and c.subject like %s and cv.status in {derive.CURRENT}
                         order by c.subject""", (world.replace("_", r"\_") + "/%",))
        cards = defaultdict(list)
        for subject, v in cur.fetchall():
            cards[subject.split("/", 1)[1].split("|", 1)[0]].append(v)
    out = []
    for key, values in sorted(cards.items()):
        parts, ids, since = [], [], []
        name = next((v["subject"] for v in values if v.get("subject")), key)
        for v in sorted(values, key=lambda v: v["attribute"]):
            text, vids = derive.render(v)
            parts.append(text.split(" · ", 1)[1] if " · " in text else text)
            ids += vids
            since.append(v["since"])
        out.append({"key": key, "name": name, "text": f"{name}: " + " | ".join(parts),
                    "event_ids": list(dict.fromkeys(ids)), "timestamp": harness.iso(max(since))})
    return out


def context(world_data, entries, q):
    """Up to N_STATE subject cards: the best BM25 matches, then cards of
    subjects named in them (linked subjects), then N_SESSIONS raw sessions."""
    items, chosen = [], []
    if entries:
        scores = harness.BM25([e["text"] for e in entries]).scores(q["question"])
        ranked = [i for i in sorted(range(len(entries)), key=lambda i: (-scores[i], entries[i]["key"]))
                  if scores[i] > 0]
        by_key = {e["key"]: i for i, e in enumerate(entries)}
        for i in ranked[:N_DIRECT]:
            chosen.append(i)
        for i in list(chosen):
            text = derive.norm_subject(entries[i]["text"])
            for k, j in by_key.items():
                if len(chosen) >= N_STATE:
                    break
                if j not in chosen and k != "policy" and len(k) > 3 and f" {k} " in f" {text} ":
                    chosen.append(j)
        for i in ranked:
            if len(chosen) >= N_STATE:
                break
            if i not in chosen:
                chosen.append(i)
    for i in chosen[:N_STATE]:
        e = entries[i]
        items.append({"source_id": "state", "timestamp": e["timestamp"],
                      "text": f"[event_ids: {', '.join(e['event_ids'])}] {e['text']}", "kind": "state"})
    for s in harness.bm25_context(world_data, q["question"], q["as_of"], N_SESSIONS):
        items.append({**s, "kind": "session"})
    return items


def recompute_state(conn, world):
    """Full recomputation of md.facts and md.state for one world from current L0."""
    with conn.cursor() as cur:
        cur.execute("""select id::text, payload from observations o
                        where term_id = 'md.event' and payload->>'world' = %s and kind = 'source'
                          and observation_is_current(o.id)""", (world,))
        obs = [{"id": i, "payload": p} for i, p in cur.fetchall()]
    by_session = defaultdict(list)
    for o in obs:
        by_session[o["payload"]["session"]].append(o)
    out, facts_rows = {}, []
    for sid, os_ in by_session.items():
        os_.sort(key=lambda o: (o["payload"]["time"], o["payload"]["event_id"]))
        t = derive.target("md.facts", f"{world}/{sid}")
        r = derive.compute_facts(t, os_, derive.EXTRACTIONS.get(world, sid, [o["payload"]["raw"] for o in os_]))
        if r is not None:
            out[ref1.key(t.term, t.subject, {})] = (ref1.canonical(r.value), ref1.status_of(r))
            facts_rows.append({"id": f"facts|{sid}", "facts": r.value["facts"]})
    keys = {f["key"] for row in facts_rows for f in row["facts"] if not f["key"].endswith("|*")}
    for k in keys:
        subject = k.split("|", 1)[0]
        rows = [{"id": r["id"], "facts": [f for f in r["facts"] if f["key"] in (k, f"{subject}|*")]}
                for r in facts_rows]
        rows = [r for r in rows if r["facts"]]
        t = derive.target("md.state", f"{world}/{k}")
        r = derive.compute_state(t, rows)
        if r is not None:
            out[ref1.key(t.term, t.subject, {})] = (ref1.canonical(r.value), ref1.status_of(r))
    return out


def compare(conn, world):
    ref = recompute_state(conn, world)
    with conn.cursor() as cur:
        cur.execute(f"""select c.term_id, c.subject, c.conditions, cv.value, cv.status from claims c
                          join claim_versions cv on cv.claim_id = c.id
                         where c.term_id in ('md.facts','md.state') and c.subject like %s
                           and cv.status in ('active','contested','stale')""", (world.replace("_", r"\_") + "/%",))
        inc = {ref1.key(t, s, c): (ref1.canonical(v), st) for t, s, c, v, st in cur.fetchall()}
    diffs = [k for k in set(ref) | set(inc) if ref.get(k) != inc.get(k)]
    return not diffs, sorted(diffs)[:10]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LM_DB", "dbname=lm_memderive"))
    ap.add_argument("--worlds", nargs="*", default=harness.WORLDS)
    ap.add_argument("--out", default=str(HERE.parent / "results" / "memderive-replay.csv"))
    ap.add_argument("--contexts", default=str(harness.data_root() / "contexts-lm.jsonl"),
                    help="where the answer contexts are appended")
    ap.add_argument("--scope-per-world", action="store_true", help="one project scope per world (pool)")
    args = ap.parse_args(argv)
    import psycopg
    ctx_path = Path(args.contexts)
    rows = []
    with psycopg.connect(args.db) as conn:
        derive.register(conn)
        conn.commit()
        if args.scope_per_world:
            ensure_world_scopes(conn, args.worlds)
        for w in args.worlds:
            wd = harness.load_world(w)
            d = wd["dir"]
            cps = [json.loads(line) for line in open(d / "checkpoints.jsonl") if line.strip()]
            cps = [c for c in cps if c.get("type") == "checkpoint"]
            due = defaultdict(list)
            for c in cps:
                due[c["boundary_session_id"]].append(c)
            stats = defaultdict(int)
            t_world = time.perf_counter()
            contexts = []
            last_sid = wd["sessions"][-1][0]
            for sid, events in wd["sessions"]:
                for e in events:
                    e.setdefault("session_id", sid)
                load_l0.load(conn, [observation(w, e, world_scope(w) if args.scope_per_world else None)
                                    for e in events])
                conn.commit()
                wk = Worker(conn, f"md-{os.getpid()}", derivers=derive)
                wk.run_until_idle()
                for k in ("computed", "written", "unchanged", "retracted", "nothing", "failed"):
                    stats[k] += wk.stats.get(k, 0)
                for c in due.get(sid, []):
                    entries = state_entries(conn, w)
                    for g in c["panel_gold"]:
                        q = {"query_id": g["query_id"], "as_of": c["as_of"], "question": g["question"]}
                        contexts.append({"world": w, "checkpoint": c["checkpoint_id"], "query": q,
                                         "items": context(wd, entries, q)})
                if sid == last_sid:
                    entries = state_entries(conn, w)
                    for q in wd["queries"]:
                        contexts.append({"world": w, "checkpoint": None, "query": q,
                                         "items": context(wd, entries, q)})
            ms = round((time.perf_counter() - t_world) * 1000)
            ok, diffs = compare(conn, w)
            with conn.cursor() as cur:
                cur.execute("select count(*) from ungrounded_claim_versions()")
                ungrounded = cur.fetchone()[0]
                cur.execute("""select count(*) filter (where c.term_id = 'md.state'),
                                      count(*) filter (where c.term_id = 'md.facts')
                                 from claims c join claim_versions cv on cv.claim_id = c.id
                                where c.subject like %s and cv.status in ('active','contested')""",
                            (w.replace("_", r"\_") + "/%",))
                n_state, n_facts = cur.fetchone()
            conn.commit()
            with open(ctx_path, "a") as fh:
                for c in contexts:
                    fh.write(json.dumps(c, ensure_ascii=False) + "\n")
            row = {"world": w, "events": len(wd["events"]), "sessions": len(wd["sessions"]), "ms": ms,
                   **{k: stats[k] for k in ("computed", "written", "unchanged", "retracted", "nothing", "failed")},
                   "facts_claims": n_facts, "state_claims": n_state, "extraction_misses": derive.EXTRACTIONS.misses,
                   "contexts": len(contexts), "loss_free": ok, "provenance": ungrounded == 0}
            rows.append(row)
            print(json.dumps(row) + (f"  diffs: {diffs}" if diffs else ""), flush=True)
    with open(args.out, "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0]))
        wr.writeheader()
        wr.writerows(rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
