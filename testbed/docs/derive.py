"""Prototype domain (ADR-0032): documents assembled from scanned pages.

  doc.page        L0, one page of one scan batch. Identity = batch + position
                  (the scan instance), never the content: two identical pages
                  are two observations. A page has one or more regions
                  ("full" by default; several receipts on one scan are several
                  regions with a box). Each region carries local signals:
                  layout class, sender, page number "n of m", a reference
                  value, a content hash, "text continues from the previous
                  page", blank.
  doc.correction  L0, a human correction: split_before, join, move (region
                  after another region), hide, unhide. Undo = a retraction
                  observation that supersedes the correction.
  doc.grouping    L1, subject = batch: the documents of the batch as ordered
                  region lists with confidence, the signals used, issues
                  (missing, duplicate or out-of-order pages) and status auto
                  or review. The decision rule and its threshold are part of
                  the deriver version (doc_grouping@1).

The grouping is a pure function of the current pages and corrections, so it
is recomputed from L0 after every change (loss-free). Document IDs are
anchored on the first content region in scan order; IDs that survive a
regrouping (a deleted first page, a split, a merge) come from the overlap
rule (match_overlap) and live in the append-only lineage table (lineage.py,
ADR-0033), because they depend on history, not only on the current L0.

Windows (ADR-0033): a large batch can be cut into windows at intake. A page
then carries "window"; the grouping subject is "<batch>@<window>" and each
window is grouped on its own. The intake cuts only at safe boundaries
(safe_cut), so no document spans two windows unless a human correction
crosses a boundary; such a correction is ignored and reported. A page is
moved into another window by a superseding page observation that differs
only in "window" (same data key); both windows are then regrouped, and a
move correction in the target window puts the page into place.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from derivers import SCOPE_PUBLIC, Deriver, obs_input, target  # noqa: E402,F401

RULE = "doc_grouping@1"
THRESHOLD = 0.8  # minimum confidence for "auto"; part of the rule version
OPS = {"split_before", "join", "move", "hide", "unhide"}


def subject_of(payload):
    """Grouping subject of a page or correction: the batch, or the window."""
    w = payload.get("window")
    return f"{payload['batch']}@{w}" if w else payload["batch"]


def split_subject(subject):
    batch, _, window = subject.partition("@")
    return batch, window


def safe_cut(prev_page, page):
    """May the intake start a new window before page? Only where a document
    certainly starts: a first page ("1 of m") or a new reference value, and a
    different layout than the previous page (a letter scanned back to front
    has the same layout on both pages)."""
    if prev_page is None:
        return True
    r, pr = page["regions"][0], prev_page["regions"][-1]
    starts = (r.get("page_no") == 1 and r.get("page_total")) or (r.get("ref") and r.get("ref") != pr.get("ref"))
    return bool(starts) and r.get("layout") != pr.get("layout")


def assign_windows(pages, size):
    """Intake: window label per page, a new window at the first safe cut once
    the current window has at least `size` pages. Returns the pages with
    "window" set (copies)."""
    out, label, count, prev = [], 0, 0, None
    for p in sorted(pages, key=lambda p: p["position"]):
        if prev is not None and count >= size and safe_cut(prev, p):
            label, count = label + 1, 0
        out.append({**p, "window": f"w{label:04d}"})
        count += 1
        prev = p
    return out


def region_id(page_entity, region):
    return f"{page_entity}#{region}"


def regions_of(pages):
    """Current page observations -> regions in scan order."""
    out = []
    for p in sorted(pages, key=lambda p: p["payload"]["position"]):
        pl = p["payload"]
        for i, r in enumerate(pl["regions"]):
            out.append({**r, "id": region_id(pl["entity"], r["region"]), "page": pl["entity"],
                        "scan_order": (pl["position"], i)})
    return out


def boundary(prev, r, doc_sender, split, join):
    """Does region r start a new document after region prev?
    -> (new_document, confidence, signal)"""
    if r["id"] in split:
        return True, 1.0, "human_split"
    if r["id"] in join:
        return False, 1.0, "human_join"
    pr, rr = prev.get("ref"), r.get("ref")
    if r["page"] == prev["page"] and not (pr and pr == rr):
        return True, 0.9, "separate_region"
    if pr and rr:
        return (True, 0.95, "different_ref") if pr != rr else (False, 0.95, "same_ref")
    if r.get("page_no") == 1:
        return True, 0.95, "first_page"
    pn, pt, rn, rt = prev.get("page_no"), prev.get("page_total"), r.get("page_no"), r.get("page_total")
    if pn and rn and pt and pt == rt:
        if rn == pn + 1:
            return False, 0.95, "page_sequence"
        if rn > pn:
            return False, 0.9, "page_gap"  # same "of m", pages in between missing: reported as issue
    rs = r.get("sender")
    if doc_sender and rs and rs != doc_sender:
        return True, 0.9, "sender_change"
    if r.get("continues_text"):
        return False, 0.7, "text_continuity"  # needs a text evaluation, not a local signal
    if not (rs or rn or rr) and r.get("layout") != prev.get("layout"):
        return False, 0.55, "attachment"
    if r.get("layout") == prev.get("layout"):
        return False, 0.6, "same_layout"
    return True, 0.5, "no_signal"


def page_issues(regions):
    """Missing, duplicate or out-of-order page numbers of one document."""
    numbered = [(r["page_no"], r.get("page_total")) for r in regions if r.get("page_no")]
    issues = []
    totals = {t for _, t in numbered if t}
    for n in sorted(totals):
        found = Counter(no for no, t in numbered if t == n)
        issues += [f"missing page {k} of {n}" for k in range(1, n + 1) if k not in found]
        issues += [f"duplicate page {k} of {n}" for k, c in sorted(found.items()) if c > 1]
    if len(totals) > 1:
        issues.append("page totals differ")
    nos = [no for no, _ in numbered]
    if nos != sorted(nos):
        issues.append("pages out of order")
    return issues


def compute_grouping(batch, pages, corrections, threshold=THRESHOLD):
    """pages: current doc.page observations [{"id","payload"}] of the batch;
    corrections: current doc.correction observations in the order they were
    made. Returns Result or None (no pages left)."""
    from derivers import Result
    if not pages:
        return None
    seq = regions_of(pages)
    by_id = {r["id"]: r for r in seq}
    split, join, hide, unhide = set(), set(), set(), set()
    applied, ignored = [], []
    for c in corrections:
        p = c["payload"]
        op, rid, after = p.get("op"), p.get("region"), p.get("after")
        if op not in OPS or rid not in by_id or (op == "move" and (after not in by_id or after == rid)):
            ignored.append(p["entity"])  # e.g. refers to a deleted page
            continue
        applied.append(c["id"])
        if op == "move":
            seq.remove(by_id[rid])
            seq.insert(seq.index(by_id[after]) + 1, by_id[rid])
        else:
            add, drop = {"split_before": (split, join), "join": (join, split),
                         "hide": (hide, unhide), "unhide": (unhide, hide)}[op]
            add.add(rid)
            drop.discard(rid)

    def hidden(r):
        return r["id"] in hide or (r.get("blank") and r["id"] not in unhide)

    # identical content without page number or reference, several times in the
    # batch: a recurring page (terms on the back side), never a duplicate and
    # never the start of a document
    hashes = Counter(r.get("text_hash") for r in seq if not hidden(r))
    recurring = {r["id"] for r in seq if r.get("text_hash") and hashes[r["text_hash"]] > 1
                 and not r.get("page_no") and not r.get("ref")}

    docs, hidden_ids, cur, last, sender = [], [], None, None, None
    for r in seq:
        if hidden(r):
            hidden_ids.append(r["id"])
            continue
        if r["id"] in recurring and r["id"] not in split:
            if cur is None:
                cur = {"regions": [], "recurring": [], "links": [(1.0, "batch_start")]}
                docs.append(cur)
            cur["regions"].append(r["id"])
            cur["recurring"].append(r["id"])
            continue
        if cur is None:
            new, conf, signal = True, 1.0, "batch_start"
        elif last is None:
            new, conf, signal = False, 0.6, "after_recurring_page"
        else:
            new, conf, signal = boundary(last, r, sender, split, join)
        if new:
            cur = {"regions": [], "recurring": [], "links": []}
            docs.append(cur)
            sender = None
        cur["links"].append((conf, signal))
        cur["regions"].append(r["id"])
        last = r
        sender = sender or r.get("sender")

    out = []
    for d in docs:
        content = [by_id[i] for i in d["regions"] if i not in d["recurring"]] or [by_id[d["regions"][0]]]
        anchor = min(content, key=lambda r: r["scan_order"])["id"]
        conf = min(c for c, _ in d["links"])
        issues = page_issues(content)
        out.append({"id": f"doc:{anchor}", "regions": d["regions"], "recurring": d["recurring"],
                    "confidence": round(conf, 2), "signals": sorted({s for _, s in d["links"]}),
                    "issues": issues, "status": "review" if issues or conf < threshold else "auto"})
    inputs = [obs_input(p["id"]) for p in sorted(pages, key=lambda p: p["id"])]
    inputs += [obs_input(i) for i in sorted(applied)]
    return Result({"batch": batch, "rule": RULE, "threshold": threshold, "documents": out,
                   "hidden": hidden_ids, "ignored_corrections": sorted(ignored)}, inputs)


def match_overlap(old, new):
    """Overlap rule between two consecutive groupings. old, new: {id: regions}.
    A new document keeps the ID of the old document it shares the most regions
    with; when an old document is split, the larger part keeps the ID. On a
    tie the pair that shares the first region (the anchor) wins, then the
    pair where the new document contains the old anchor; IDs only break the
    remaining ties, so the outcome does not depend on how IDs were minted.
    Linear in the number of regions (index region -> old id).
    -> (kept {new id: old id}, overlaps {new id: {old id: shared regions}})"""
    owner = {r: oid for oid, regs in old.items() for r in regs}
    overlaps = {}
    for nid, regs in new.items():
        c = Counter(owner[r] for r in regs if r in owner)
        if c:
            overlaps[nid] = dict(c)

    def rank(pair):
        n, oid, nid = pair
        first = old[oid][0]
        return (-n, first != new[nid][0], first not in new[nid], str(oid), str(nid))

    pairs = sorted(((n, oid, nid) for nid, c in overlaps.items() for oid, n in c.items()), key=rank)
    kept, taken = {}, set()
    for _, oid, nid in pairs:
        if nid not in kept and oid not in taken:
            kept[nid] = oid
            taken.add(oid)
    return kept, overlaps


def stable_ids(old_docs, new_docs):
    """Overlap rule on two groupings (document lists); an unmatched new
    document keeps its anchor ID.
    -> {new anchor id: {"id": stable id, "from": [old ids]}}"""
    kept, overlaps = match_overlap({d["id"]: d["regions"] for d in old_docs},
                                   {d["id"]: d["regions"] for d in new_docs})
    return {n["id"]: {"id": kept.get(n["id"], n["id"]), "from": sorted(overlaps.get(n["id"], {}))}
            for n in new_docs}


# ---------------------------------------------------------------------------
# database access (reader connection under row-level security of the job's
# scope; pages and corrections count only in the job's own scope)
# ---------------------------------------------------------------------------

OWN_SCOPE = ("(nullif(current_setting('app.scope', true), '') is null"
             " or o.scope_id = nullif(current_setting('app.scope', true), '')::uuid)")


def _observation(conn, oid):
    with conn.cursor() as cur:
        cur.execute("""select o.term_id, o.payload, p.payload from observations o
                         left join observations p on p.id = o.supersedes_observation_id
                        where o.id = %s""", (oid,))
        return cur.fetchone()


def current_of(conn, term, subject):
    batch, window = split_subject(subject)
    with conn.cursor() as cur:
        cur.execute(f"""select id::text, payload from observations o
                         where term_id = %s and kind <> 'retraction' and payload->>'batch' = %s
                           and coalesce(payload->>'window', '') = %s
                           and observation_is_current(o.id) and {OWN_SCOPE}
                         order by coalesce(observed_at, recorded_at), recorded_at, id""", (term, batch, window))
        return [{"id": i, "payload": p} for i, p in cur.fetchall()]


class Grouping(Deriver):
    name, version = "doc_grouping", "1"
    subscriptions = [("observation", "doc.page"), ("observation", "doc.correction")]

    def targets(self, conn, event_kind, ref_id):
        row = _observation(conn, ref_id)
        if row is None:
            return []
        _, payload, prev = row
        # a page moved into another window (a superseding page observation
        # with a different "window") changes both groupings
        subjects = {subject_of(p) for p in (payload, prev) if p and p.get("batch")}
        return [target("doc.grouping", s) for s in sorted(subjects)]

    def gather(self, conn, tgt):
        return current_of(conn, "doc.page", tgt.subject), current_of(conn, "doc.correction", tgt.subject)

    def compute(self, tgt, data):
        return compute_grouping(tgt.subject, *data)


ALL = [Grouping()]
BY_NAME = {d.name: d for d in ALL}
BY_KEY = {(d.name, d.version): d for d in ALL}


def register(conn):
    """Register derivers and subscriptions (idempotent). Returns {name: id}."""
    ids = {}
    with conn.cursor() as cur:
        for d in ALL:
            cur.execute("""insert into derivers (name, version, kind, reads_provenance, rule_ref)
                           values (%s, %s, %s, %s, %s) on conflict (name, version) do nothing""",
                        (d.name, d.version, d.kind, d.reads_provenance, f"testbed/docs/derive.py:{type(d).__name__}"))
            cur.execute("select id from derivers where name = %s and version = %s", (d.name, d.version))
            ids[d.name] = cur.fetchone()[0]
            for on_event, term in d.subscriptions:
                cur.execute("""insert into subscriptions (deriver_id, on_event, term_id, include_subterms)
                               values (%s, %s, %s, false) on conflict do nothing""",
                            (ids[d.name], on_event, term))
    return ids
