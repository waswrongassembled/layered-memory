"""Domain 3 derivers (science with retractions, OpenAlex + Retraction
Watch), ADR-0026.

Same interface as testbed/derivers.py (targets / gather / compute; pure
compute functions are tested without a database), so the worker and the
replay run this domain like the others.

Terms:
  L0  paper.work      entity OpenAlex work id; abstract, references, author
                      pseudonyms; lineage lab:<last author>; a retraction
                      supersedes it at the Retraction Watch date
  L1  paper.claim     work id: model extraction (finding, targets with role)
      paper.cites     work id: cited works of the set, current or retracted
  L2  finding.target  target symbol: role backed by most lineages, papers,
                      lineages, independent author groups; min 2 lineages
  L3  paper.basis     work id: cited works and the findings they feed
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import extract  # noqa: E402
from derivers import (SCOPE_PUBLIC, Deriver, Result, Target, claim_input, obs_input,  # noqa: E402,F401
                      target)

EXTRACTOR = "haiku"
ROLES = ("protective", "harmful")
MIN_LINEAGES = 2


# ---------------------------------------------------------------------------
# Model extractions (cache first, model only on a miss)
# ---------------------------------------------------------------------------

class Extractions:
    """Cache of extract.py, loaded once; a miss calls the model and appends."""

    def __init__(self, extractor=EXTRACTOR):
        self.extractor = extractor
        self._cache = None
        self.calls = 0
        self.offline = False  # recompute: never call the model

    def get(self, work_payload):
        if self._cache is None:
            self._cache = extract.load_cache(self.extractor)
        w = {"id": work_payload["entity"], "title": work_payload.get("title"),
             "abstract": work_payload.get("abstract")}
        if not w["abstract"]:
            return None
        k = extract.cache_key(self.extractor, w)
        rec = self._cache.get(k)
        if rec is None:
            if self.offline:
                raise RuntimeError(f"extraction missing for {w['id']} (offline)")
            rec = extract.extract_one(self.extractor, w)
            self.calls += 1
            if rec is None:
                return None
            self._cache[k] = rec
        return rec["extraction"]


EXTRACTIONS = Extractions()


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------

def expand_targets(targets):
    """Model targets -> [{"symbol", "role"}], pathways split at '/', one
    entry per symbol; conflicting roles within one paper -> unclear."""
    roles = defaultdict(set)
    for t in targets or []:
        for sym in t["symbol"].split("/"):
            sym = sym.strip()
            if sym:
                roles[sym].add(t["role"])
    return [{"symbol": s, "role": r.pop() if len(r) == 1 else "unclear"} for s, r in sorted(roles.items())]


def compute_claim(tgt, work, extraction):
    """work: current paper.work observation or None; extraction: cached
    model output or None."""
    if work is None or extraction is None:
        return None
    targets = expand_targets(extraction["targets"])
    value = {"finding": extraction["finding"], "study_type": extraction["study_type"],
             "system": extraction["system"], "targets": targets,
             "symbols": sorted(t["symbol"] for t in targets if t["role"] in ROLES),
             "extractor": EXTRACTIONS.extractor}
    return Result(value, [obs_input(work["id"])])


def compute_cites(tgt, work, refs):
    """work: current paper.work observation of the citing work or None.
    refs: {work id: {"id": observation id, "kind": "source"|"retraction"}}
    for the cited works of the set (current work or its retraction)."""
    if work is None or not refs:
        return None
    cites = sorted(w for w, r in refs.items() if r["kind"] == "source")
    retracted = sorted(w for w, r in refs.items() if r["kind"] == "retraction")
    inputs = [obs_input(work["id"])] + [obs_input(refs[w]["id"]) for w in sorted(refs)]
    return Result({"cites": cites, "retracted": retracted}, inputs)


def author_groups(papers):
    """Number of groups of papers linked by a shared author pseudonym."""
    parent = {p["work"]: p["work"] for p in papers}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    first = {}
    for p in papers:
        for a in p["authors"]:
            if a in first:
                parent[find(p["work"])] = find(first[a])
            else:
                first[a] = p["work"]
    return len({find(p["work"]) for p in papers})


def compute_finding(tgt, papers):
    """papers: current paper.claim versions naming the symbol, each
    {"id", "work", "role", "lineage", "authors"}."""
    papers = [p for p in papers if p["role"] in ROLES]
    if not papers:
        return None
    by_role = {r: [p for p in papers if p["role"] == r] for r in ROLES}
    lin = {r: {p["lineage"] for p in by_role[r]} for r in ROLES}
    role = max(ROLES, key=lambda r: (len(lin[r]), len(by_role[r]), r == "protective"))
    other = "harmful" if role == "protective" else "protective"
    support = sorted(by_role[role], key=lambda p: p["id"])
    against = [p for p in sorted(by_role[other], key=lambda p: p["id"]) if p["lineage"] not in lin[role]]
    inputs = [claim_input(support[0]["id"])] + [claim_input(p["id"], "supports") for p in support[1:]]
    inputs += [claim_input(p["id"], "contradicts") for p in against]
    value = {"role": role, "papers": len(support), "lineages": len(lin[role]),
             "author_groups": author_groups(support), "works": sorted(p["work"] for p in support),
             "against_papers": len(by_role[other]), "against_lineages": len(lin[other])}
    return Result(value, inputs)


def compute_basis(tgt, cites, symbols_of, findings):
    """cites: current paper.cites version of the work {"id", "value"} or
    None; symbols_of: {cited work: [symbols]} from current paper.claim;
    findings: {symbol: {"id", "value"}} current finding.target."""
    if cites is None:
        return None
    used = sorted({s for w in cites["value"]["cites"] for s in symbols_of.get(w, []) if s in findings})
    supported = [s for s in used if findings[s]["value"]["lineages"] >= MIN_LINEAGES]
    value = {"cited": len(cites["value"]["cites"]), "cited_retracted": len(cites["value"]["retracted"]),
             "findings": len(used), "findings_supported": len(supported)}
    return Result(value, [claim_input(cites["id"])] + [claim_input(findings[s]["id"]) for s in used])


# ---------------------------------------------------------------------------
# Database access
# ---------------------------------------------------------------------------

CURRENT = "('active','stale','contested')"


def _obs(cur):
    return [{"id": str(r[0]), "kind": r[1], "lineage_key": r[2], "payload": r[3]} for r in cur.fetchall()]


def _observation(conn, oid):
    with conn.cursor() as cur:
        cur.execute("""select o.term_id, o.kind, o.payload, p.payload from observations o
                         left join observations p on p.id = o.supersedes_observation_id
                        where o.id = %s""", (oid,))
        return cur.fetchone()


def _claim_versions(conn, cvid):
    """(term, subject, value of this version, value of the previous one)."""
    with conn.cursor() as cur:
        cur.execute("""select c.term_id, c.subject, cv.value,
                              (select p.value from claim_versions p where p.claim_id = cv.claim_id
                                  and p.version < cv.version order by p.version desc limit 1)
                         from claim_versions cv join claims c on c.id = cv.claim_id where cv.id = %s""", (cvid,))
        return cur.fetchone()


def work_obs(conn, entity):
    """Current observation of a work: its source, or the retraction that
    superseded it; None if unknown."""
    with conn.cursor() as cur:
        cur.execute("""select id, kind, lineage_key, payload from observations o
                        where term_id = 'paper.work' and payload->>'entity' = %s
                          and observation_is_current(o.id)""", (entity,))
        rows = _obs(cur)
    return rows[0] if rows else None


def citing_works(conn, entity):
    with conn.cursor() as cur:
        cur.execute("""select distinct payload->>'entity' from observations o
                        where term_id = 'paper.work' and kind = 'source'
                          and payload->'references' ? %s and observation_is_current(o.id)""", (entity,))
        return [r[0] for r in cur.fetchall()]


def claims_with_symbol(conn, symbol):
    with conn.cursor() as cur:
        cur.execute(f"""select cv.id::text, c.subject, cv.value from claims c
                          join claim_versions cv on cv.claim_id = c.id and cv.status in {CURRENT}
                         where c.term_id = 'paper.claim' and cv.value->'symbols' ? %s""", (symbol,))
        return cur.fetchall()


def current_claim(conn, term, subject):
    with conn.cursor() as cur:
        cur.execute(f"""select cv.id::text, cv.value from claims c join claim_versions cv on cv.claim_id = c.id
                         where c.term_id = %s and c.subject = %s and cv.status in {CURRENT}""", (term, subject))
        row = cur.fetchone()
    return {"id": row[0], "value": row[1]} if row else None


def cites_of(conn, works):
    """Works whose current paper.cites lists any of the given works."""
    with conn.cursor() as cur:
        cur.execute(f"""select distinct c.subject from claims c
                          join claim_versions cv on cv.claim_id = c.id and cv.status in {CURRENT}
                         where c.term_id = 'paper.cites' and cv.value->'cites' ?| %s""", (list(works),))
        return [r[0] for r in cur.fetchall()]


# ---------------------------------------------------------------------------
# Derivers
# ---------------------------------------------------------------------------

class PaperClaim(Deriver):
    name, version = "paper_claim", "1"
    kind = "model"
    confidence_kind = "raw"
    subscriptions = [("observation", "paper.work")]

    @property
    def prompt_hash(self):
        return extract.prompt_hash(extract.EXTRACTORS[EXTRACTIONS.extractor][1])

    def targets(self, conn, event_kind, ref_id):
        _, _, payload, prev = _observation(conn, ref_id)
        return [target("paper.claim", (payload or prev)["entity"])]

    def gather(self, conn, tgt):
        w = work_obs(conn, tgt.subject)
        if w is None or w["kind"] != "source":
            return None, None
        return w, EXTRACTIONS.get(w["payload"])

    def compute(self, tgt, data):
        return compute_claim(tgt, *data)


class Cites(Deriver):
    name, version = "cites", "1"
    subscriptions = [("observation", "paper.work")]

    def targets(self, conn, event_kind, ref_id):
        _, kind, payload, prev = _observation(conn, ref_id)
        entity = (payload or prev)["entity"]
        subjects = set(citing_works(conn, entity))
        if kind == "source":
            subjects.add(entity)
        return [target("paper.cites", s) for s in sorted(subjects)]

    def gather(self, conn, tgt):
        w = work_obs(conn, tgt.subject)
        if w is None or w["kind"] != "source":
            return None, {}
        refs = {}
        for r in w["payload"].get("references") or []:
            o = work_obs(conn, r)
            if o is not None:
                refs[r] = {"id": o["id"], "kind": o["kind"]}
        return w, refs

    def compute(self, tgt, data):
        return compute_cites(tgt, *data)


class Finding(Deriver):
    name, version = "finding", "1"
    reads_provenance = True  # lineages decide role and contested
    subscriptions = [("claim", "paper.claim")]

    def targets(self, conn, event_kind, ref_id):
        _, _, value, prev = _claim_versions(conn, ref_id)
        symbols = set((value or {}).get("symbols", [])) | set((prev or {}).get("symbols", []))
        return [target("finding.target", s) for s in sorted(symbols)]

    def gather(self, conn, tgt):
        papers = []
        for cvid, work, value in claims_with_symbol(conn, tgt.subject):
            w = work_obs(conn, work)
            if w is None or w["kind"] != "source":
                continue
            role = next(t["role"] for t in value["targets"] if t["symbol"] == tgt.subject)
            papers.append({"id": cvid, "work": work, "role": role, "lineage": w["lineage_key"],
                           "authors": w["payload"].get("authors") or []})
        return papers

    def compute(self, tgt, data):
        return compute_finding(tgt, data)


class Basis(Deriver):
    name, version = "basis", "1"
    subscriptions = [("claim", "paper.cites"), ("claim", "finding.target")]

    def targets(self, conn, event_kind, ref_id):
        term, subject, value, prev = _claim_versions(conn, ref_id)
        if term == "paper.cites":
            return [target("paper.basis", subject)]
        works = set((value or {}).get("works", [])) | set((prev or {}).get("works", []))
        return [target("paper.basis", s) for s in sorted(cites_of(conn, works))] if works else []

    def gather(self, conn, tgt):
        cites = current_claim(conn, "paper.cites", tgt.subject)
        if cites is None:
            return None, {}, {}
        symbols_of, findings = {}, {}
        for w in cites["value"]["cites"]:
            c = current_claim(conn, "paper.claim", w)
            symbols_of[w] = c["value"]["symbols"] if c else []
            for s in symbols_of[w]:
                if s not in findings:
                    f = current_claim(conn, "finding.target", s)
                    if f is not None:
                        findings[s] = f
        return cites, symbols_of, findings

    def compute(self, tgt, data):
        return compute_basis(tgt, *data)


ALL = [PaperClaim(), Cites(), Finding(), Basis()]
BY_NAME = {d.name: d for d in ALL}
BY_KEY = {(d.name, d.version): d for d in ALL}


def register(conn):
    """Register derivers and subscriptions (idempotent). Returns {name: id}."""
    ids = {}
    with conn.cursor() as cur:
        for d in ALL:
            cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref, prompt_hash)
                           values (%s, %s, %s, %s, %s, %s) on conflict (name, version) do nothing""",
                        (d.name, d.version, d.kind, d.reads_provenance,
                         f"testbed/science/derive.py:{type(d).__name__}", getattr(d, "prompt_hash", None)))
            cur.execute("select id from derivers where name = %s and version = %s", (d.name, d.version))
            ids[d.name] = cur.fetchone()[0]
            for on_event, term in d.subscriptions:
                cur.execute("""insert into subscriptions (deriver_id, on_event, term_id, include_subterms)
                               values (%s, %s, %s, false) on conflict do nothing""",
                            (ids[d.name], on_event, term))
    return ids
