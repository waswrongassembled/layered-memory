"""MemDerive derivers (roadmap M9, ADR-0029): generic, no world rules.

Terms:
  L0  md.event   entity <world>/<event_id>; time, source, text, session
  L1  md.facts   subject <world>/<session>: facts extracted by a model from
                 the session's events (extract.py cache), kind
                 state|retract|policy|complete, each tied to its event
  L2  md.state   subject <world>/<key>, key = lower(subject)|attribute:
                 current value of the key folded over all facts in event
                 time order; earlier values and retractions kept as history
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import extract  # noqa: E402
import harness  # noqa: E402
from derivers import (SCOPE_PUBLIC, Deriver, Result, Target, claim_input, obs_input,  # noqa: E402,F401
                      target)

MODEL = "haiku"
CURRENT = "('active','stale','contested')"


class Extractions:
    def __init__(self, model=MODEL):
        self.model, self._cache, self.misses = model, None, 0

    def get(self, world, sid, events):
        if self._cache is None:
            self._cache = extract.load_cache(self.model)
        rec = self._cache.get(extract.cache_key(world, sid, events))
        if rec is None:
            self.misses += 1
            return None
        return rec["facts"]


EXTRACTIONS = Extractions()


# ---------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------

def norm_subject(subject):
    """'Conference-Anser' and 'conference anser' are one subject."""
    return " ".join(subject.replace("-", " ").replace("_", " ").lower().split())


def fact_key(f):
    subject = "policy" if f["kind"] == "policy" else norm_subject(f["subject"])
    attribute = "records" if f["kind"] == "complete" else f["attribute"]
    return f"{subject}|{attribute}"


def compute_facts(tgt, observations, facts):
    """observations: current md.event observations of the session, ordered;
    facts: cached extraction (list) or None."""
    if not observations or facts is None:
        return None
    by_event = {o["payload"]["event_id"]: o for o in observations}
    out = []
    for f in facts:
        o = by_event.get(f["event_id"])
        if o is None:
            continue
        out.append({**f, "time": o["payload"]["time"], "key": fact_key(f)})
    out.sort(key=lambda f: (f["time"], f["event_id"], f["key"], f["kind"], f["value"]))
    keys = sorted({f["key"] for f in out})
    inputs = [obs_input(o["id"]) for o in observations]
    return Result({"facts": out, "keys": keys}, inputs)


def compute_state(tgt, rows):
    """rows: [{"id": facts claim version, "facts": [facts of this key or of
    subject|*]}]. Fold in event time order."""
    key = tgt.subject.split("/", 1)[1]
    facts = sorted((f for r in rows for f in r["facts"]), key=lambda f: (f["time"], f["event_id"], f["kind"]))
    if not any(f["key"] == key for f in facts):
        return None
    current, history, since, establishing, subject = None, [], None, [], None
    status = "unknown"
    for f in facts:
        if f["key"] == key and f["kind"] in ("state", "policy", "complete"):
            if current is not None and f["value"] != current:
                history.append({"value": current, "event_ids": establishing, "since": since})
            if f["value"] != current or status != "current":
                establishing = [f["event_id"]]
                since = f["time"]
            else:
                establishing = establishing + [f["event_id"]]
            current, status, subject = f["value"], "current", f["subject"]
        elif f["kind"] == "retract" and status == "current":
            history.append({"value": current, "event_ids": establishing, "since": since})
            current, status, since, establishing = None, "retracted", f["time"], [f["event_id"]]
            subject = subject or f["subject"]
            history[-1]["retracted_because"] = f["value"]
            history[-1]["retracted_by"] = f["event_id"]
    if status == "unknown":
        return None
    used = sorted({r["id"] for r in rows if any(f["key"] == key or f["attribute"] == "*" for f in r["facts"])})
    value = {"subject": subject, "attribute": key.split("|", 1)[1], "status": status, "value": current,
             "since": since, "event_ids": establishing, "history": history}
    return Result(value, [claim_input(i) for i in used])


def render(value):
    """One context entry: text and the event ids it rests on."""
    head = f"{value['subject']} · {value['attribute'].replace('_', ' ')}"
    if value["status"] == "current":
        text = f"{head}: {value['value']} (since {value['since']})"
    else:
        text = f"{head}: no longer valid since {value['since']}"
    if value["history"]:
        earlier = "; ".join(f"{h['value']} (from {h['since']}"
                            + (f", retracted: {h['retracted_because']}" if h.get("retracted_because") else "")
                            + ")" for h in value["history"][-3:])
        text += f". Earlier: {earlier}"
    ids = list(dict.fromkeys(value["event_ids"] + [i for h in value["history"][-3:]
                                                   for i in h["event_ids"] + [h.get("retracted_by")] if i]))
    return text, ids


def card_text(key, values):
    """E5 subject card of all md.state values of one subject: text, event ids
    and the latest 'since' (replay.state_entries, adapter.mcp_items, recall)."""
    parts, ids, since = [], [], []
    name = next((v["subject"] for v in values if v.get("subject")), key)
    for v in sorted(values, key=lambda v: v["attribute"]):
        text, vids = render(v)
        parts.append(text.split(" · ", 1)[1] if " · " in text else text)
        ids += vids
        since.append(v["since"])
    return f"{name}: " + " | ".join(parts), list(dict.fromkeys(ids)), max(since)


# Document text for MCP recall (mcp_core, ADR-0030): the same text the E5
# hybrid context ranks with BM25, so recall serves that context.
RECALL_TEXT = {
    "md.state": lambda card, values: card_text(card.split("/", 1)[-1], values)[0],
    "md.event": lambda group, payloads: harness.session_document(group, [p["raw"] for p in payloads]),
}


# ---------------------------------------------------------------------------
# database access
# ---------------------------------------------------------------------------

def _observation(conn, oid):
    with conn.cursor() as cur:
        cur.execute("select payload from observations where id = %s", (oid,))
        return cur.fetchone()[0]


def session_obs(conn, world, sid):
    with conn.cursor() as cur:
        cur.execute("""select id::text, payload from observations o
                        where term_id = 'md.event' and payload->>'world' = %s and payload->>'session' = %s
                          and kind = 'source' and observation_is_current(o.id)
                        order by payload->>'time', payload->>'event_id'""", (world, sid))
        return [{"id": i, "payload": p} for i, p in cur.fetchall()]


def facts_rows(conn, world, key):
    subject = key.split("|", 1)[0]
    with conn.cursor() as cur:
        cur.execute(f"""select cv.id::text, cv.value from claims c
                          join claim_versions cv on cv.claim_id = c.id and cv.status in {CURRENT}
                         where c.term_id = 'md.facts' and c.subject like %s
                           and cv.value->'keys' ?| %s""",
                    (world.replace("_", r"\_") + "/%", [key, f"{subject}|*"]))
        return [{"id": i, "facts": [f for f in v["facts"] if f["key"] in (key, f"{subject}|*")]}
                for i, v in cur.fetchall()]


def state_keys_of_subject(conn, world, subject):
    with conn.cursor() as cur:
        cur.execute("""select subject from claims where term_id = 'md.state' and subject like %s""",
                    (f"{world}/{subject}|%".replace("_", r"\_"),))
        return [r[0].split("/", 1)[1] for r in cur.fetchall()]


class Facts(Deriver):
    name, version = "md_facts", "1"
    kind = "model"
    confidence_kind = "raw"
    subscriptions = [("observation", "md.event")]

    @property
    def prompt_hash(self):
        return extract.prompt_hash()

    def targets(self, conn, event_kind, ref_id):
        p = _observation(conn, ref_id)
        return [target("md.facts", f"{p['world']}/{p['session']}")]

    def gather(self, conn, tgt):
        world, sid = tgt.subject.split("/", 1)
        obs = session_obs(conn, world, sid)
        events = [o["payload"]["raw"] for o in obs]
        return obs, EXTRACTIONS.get(world, sid, events) if obs else None

    def compute(self, tgt, data):
        return compute_facts(tgt, *data)


class State(Deriver):
    name, version = "md_state", "1"
    subscriptions = [("claim", "md.facts")]

    def targets(self, conn, event_kind, ref_id):
        with conn.cursor() as cur:
            cur.execute("""select c.subject, cv.value,
                                  (select p.value from claim_versions p where p.claim_id = cv.claim_id
                                      and p.version < cv.version order by p.version desc limit 1)
                             from claim_versions cv join claims c on c.id = cv.claim_id where cv.id = %s""", (ref_id,))
            subject, value, prev = cur.fetchone()
        world = subject.split("/", 1)[0]
        keys = set((value or {}).get("keys", [])) | set((prev or {}).get("keys", []))
        out = set()
        for k in keys:
            subj, attr = k.split("|", 1)
            if attr == "*":
                out.update(state_keys_of_subject(conn, world, subj))
            else:
                out.add(k)
        return [target("md.state", f"{world}/{k}") for k in sorted(out)]

    def gather(self, conn, tgt):
        world, key = tgt.subject.split("/", 1)
        return facts_rows(conn, world, key)

    def compute(self, tgt, data):
        return compute_state(tgt, data)


ALL = [Facts(), State()]
BY_NAME = {d.name: d for d in ALL}
BY_KEY = {(d.name, d.version): d for d in ALL}


def register(conn):
    ids = {}
    with conn.cursor() as cur:
        for d in ALL:
            cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref, prompt_hash)
                           values (%s, %s, %s, false, %s, %s) on conflict (name, version) do nothing""",
                        (d.name, d.version, d.kind, f"testbed/memderive/derive.py:{type(d).__name__}",
                         getattr(d, "prompt_hash", None)))
            cur.execute("select id from derivers where name = %s and version = %s", (d.name, d.version))
            ids[d.name] = cur.fetchone()[0]
            for on_event, term in d.subscriptions:
                cur.execute("""insert into subscriptions (deriver_id, on_event, term_id, include_subterms)
                               values (%s, %s, %s, false) on conflict do nothing""", (ids[d.name], on_event, term))
    return ids
