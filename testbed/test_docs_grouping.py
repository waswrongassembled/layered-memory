"""Document prototype (ADR-0032): grouping of a synthetic scan batch, one test
per edge case, corrections and undo, stable IDs. Pure functions, no database."""

import importlib.util
import sys
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent / "docs"
sys.path.insert(0, str(DOCS.parent))


def _load(name, file):
    # own module names: other domains also have a module called derive
    spec = importlib.util.spec_from_file_location(name, DOCS / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dv = _load("docs_derive", "derive.py")
sc = _load("docs_scenario", "scenario.py")
rid, doc_id = sc.rid, sc.doc_id


def obs(payloads, prefix):
    return [{"id": f"{prefix}{i:03d}", "payload": p} for i, p in enumerate(payloads)]


def correction(n, op, region, after=None):
    p = {"entity": f"{sc.BATCH}/c{n}", "batch": sc.BATCH, "op": op, "region": region}
    if after:
        p["after"] = after
    return {"id": f"c{n:03d}", "payload": p}


def group(pages=None, corrections=()):
    r = dv.compute_grouping(sc.BATCH, obs(pages or sc.pages(), "p"), list(corrections))
    return r, {d["id"]: d for d in r.value["documents"]}


def partition_ok(value, pages):
    seen = [x for d in value["documents"] for x in d["regions"]] + value["hidden"]
    want = [dv.region_id(p["entity"], r["region"]) for p in pages for r in p["regions"]]
    return sorted(seen) == sorted(want) and len(seen) == len(set(seen))


class EdgeCases(unittest.TestCase):
    def setUp(self):
        self.r, self.docs = group()

    def test_every_region_exactly_once(self):
        self.assertTrue(partition_ok(self.r.value, sc.pages()))
        self.assertEqual(self.r.value["hidden"], [rid(15)])

    def test_1_attachment_stays_with_letter(self):
        a = self.docs[doc_id(1)]
        self.assertEqual(a["regions"], [rid(1), rid(2), rid(3), rid(4), rid(5)])
        self.assertIn("attachment", a["signals"])
        self.assertEqual((a["status"], a["confidence"]), ("review", 0.55))  # uncertain -> review

    def test_2_recurring_back_side_is_no_duplicate(self):
        a, b = self.docs[doc_id(1)], self.docs[doc_id(6)]
        self.assertEqual(a["recurring"], [rid(2), rid(4)])
        self.assertEqual(b["recurring"], [rid(8)])
        for position in (2, 4, 8):  # never the start of a document of its own
            self.assertNotIn(doc_id(position), self.docs)
        # identity is the scan instance: three regions, same content hash
        terms = [r for p in sc.pages() for r in p["regions"] if r["text_hash"] == sc.TERMS]
        self.assertEqual(len(terms), 3)

    def test_3_missing_page_is_reported_never_auto(self):
        b = self.docs[doc_id(6)]
        self.assertEqual(b["issues"], ["missing page 2 of 3"])
        self.assertEqual(b["status"], "review")

    def test_4_two_receipts_on_one_scan(self):
        self.assertEqual(self.docs[doc_id(9, "r1")]["regions"], [rid(9, "r1")])
        self.assertEqual(self.docs[doc_id(9, "r2")]["regions"], [rid(9, "r2")])
        self.assertEqual(self.docs[doc_id(9, "r2")]["status"], "auto")

    def test_5_long_document_without_page_numbers(self):
        c = self.docs[doc_id(10)]
        self.assertEqual(c["regions"], [rid(10), rid(11), rid(12)])
        self.assertEqual(c["signals"], ["same_layout", "sender_change", "text_continuity"])
        self.assertEqual(c["status"], "review")  # local signals alone are not enough

    def test_6_same_template_different_documents(self):
        self.assertEqual(self.docs[doc_id(13)]["regions"], [rid(13)])
        self.assertEqual(self.docs[doc_id(14)]["regions"], [rid(14)])
        self.assertIn("different_ref", self.docs[doc_id(14)]["signals"])

    def test_reversed_pages_split_until_moved(self):
        self.assertEqual(self.docs[doc_id(16)]["issues"], ["missing page 1 of 2"])
        self.assertEqual(self.docs[doc_id(17)]["issues"], ["missing page 2 of 2"])
        _, docs = group(corrections=[correction(1, "move", rid(16), rid(17))])
        e = docs[doc_id(16)]  # anchor = first region in scan order, independent of the move
        self.assertEqual((e["regions"], e["status"], e["issues"]), ([rid(17), rid(16)], "auto", []))
        self.assertNotIn(doc_id(17), docs)


class Corrections(unittest.TestCase):
    def test_join_split_and_undo_lose_nothing(self):
        base, _ = group()
        joins = [correction(1, "join", rid(5)), correction(2, "join", rid(11)), correction(3, "join", rid(12))]
        r, docs = group(corrections=joins)
        self.assertEqual(docs[doc_id(1)]["status"], "auto")
        self.assertEqual(docs[doc_id(10)]["status"], "auto")
        more = joins + [correction(4, "split_before", rid(12)), correction(5, "join", rid(9, "r2"))]
        r2, docs2 = group(corrections=more)
        self.assertEqual(docs2[doc_id(10)]["regions"], [rid(10), rid(11)])
        self.assertEqual(docs2[doc_id(12)]["regions"], [rid(12)])
        self.assertEqual(docs2[doc_id(9, "r1")]["regions"], [rid(9, "r1"), rid(9, "r2")])
        self.assertTrue(partition_ok(r2.value, sc.pages()))
        # undo = the corrections are no longer current
        self.assertEqual(group(corrections=joins)[0].value, r.value)
        self.assertEqual(group()[0].value, base.value)

    def test_hide_unhide(self):
        _, docs = group(corrections=[correction(1, "unhide", rid(15))])
        self.assertIn(rid(15), [x for d in docs.values() for x in d["regions"]])
        r, _ = group(corrections=[correction(1, "hide", rid(5))])
        self.assertEqual(r.value["hidden"], [rid(5), rid(15)])

    def test_correction_of_missing_page_is_ignored(self):
        pages = [p for p in sc.pages() if p["position"] != 5]
        r, _ = group(pages, [correction(1, "join", rid(5))])
        self.assertEqual(r.value["ignored_corrections"], [f"{sc.BATCH}/c1"])
        self.assertNotIn({"kind": "observation", "id": "c001", "role": "derived_from"}, r.inputs)


class StableIds(unittest.TestCase):
    def test_deleted_first_page_keeps_document_id(self):
        old, _ = group()
        new, docs = group([p for p in sc.pages() if p["position"] != 1])
        a = docs[doc_id(3)]
        self.assertEqual(a["issues"], ["missing page 1 of 2"])
        ids = dv.stable_ids(old.value["documents"], new.value["documents"])
        self.assertEqual(ids[doc_id(3)], {"id": doc_id(1), "from": [doc_id(1)]})

    def test_split_larger_part_keeps_id(self):
        old, _ = group(corrections=[correction(1, "join", rid(11)), correction(2, "join", rid(12))])
        new, _ = group(corrections=[correction(3, "split_before", rid(12))])
        ids = dv.stable_ids(old.value["documents"], new.value["documents"])
        self.assertEqual(ids[doc_id(10)]["id"], doc_id(10))
        self.assertEqual(ids[doc_id(12)], {"id": doc_id(12), "from": [doc_id(10)]})

    def test_merge_keeps_larger_id(self):
        old, _ = group()
        new, _ = group(corrections=[correction(1, "join", rid(9, "r2"))])
        ids = dv.stable_ids(old.value["documents"], new.value["documents"])
        self.assertEqual(ids[doc_id(9, "r1")], {"id": doc_id(9, "r1"), "from": [doc_id(9, "r1"), doc_id(9, "r2")]})


if __name__ == "__main__":
    unittest.main()


ln = _load("docs_lineage", "lineage.py")


class Lineage(unittest.TestCase):
    """Stable IDs over consecutive groupings (ADR-0033)."""

    def ids(self):
        n = iter(range(1, 1000))
        return lambda anchor: f"S{next(n)}"

    def test_first_grouping_mints_one_id_per_document(self):
        r, docs = group()
        rows, ids = ln.next_lineage({}, r.value["documents"], self.ids())
        self.assertEqual({x["event"] for x in rows}, {"new"})
        self.assertEqual(len(rows), len(docs))
        self.assertEqual(len(set(ids.values())), len(docs))

    def test_unchanged_grouping_writes_nothing(self):
        r, _ = group()
        rows, ids = ln.next_lineage({}, r.value["documents"], self.ids())
        live = {x["stable_id"]: x["regions"] for x in rows}
        again, ids2 = ln.next_lineage(live, r.value["documents"], self.ids())
        self.assertEqual(again, [])
        self.assertEqual(ids, ids2)

    def test_split_then_undo_restores_the_ids(self):
        r0, docs0 = group()
        self.assertEqual(docs0[doc_id(10)]["regions"], [rid(10), rid(11), rid(12)])
        rows, ids0 = ln.next_lineage({}, r0.value["documents"], self.ids())
        live = {x["stable_id"]: x["regions"] for x in rows}
        r1, _ = group(corrections=[correction(1, "split_before", rid(12))])
        rows1, ids1 = ln.next_lineage(live, r1.value["documents"], self.ids())
        contract = ids0[doc_id(10)]
        self.assertEqual(ids1[doc_id(10)], contract, "larger part keeps the ID")
        split = [x for x in rows1 if x["event"] == "split"]
        self.assertEqual([(x["from_ids"], x["regions"]) for x in split], [([contract], [rid(12)])])
        part = split[0]["stable_id"]
        live = {**live, **{x["stable_id"]: x["regions"] for x in rows1}}
        rows2, ids2 = ln.next_lineage(live, r0.value["documents"], self.ids())  # undo
        self.assertEqual(ids2, ids0)
        self.assertIn({"stable_id": part, "event": "merged", "from_ids": [], "into_ids": [contract],
                       "regions": []}, rows2)

    def test_deleted_first_page_keeps_the_id(self):
        r0, _ = group()
        _, ids0 = ln.next_lineage({}, r0.value["documents"], self.ids())
        live = {ids0[d["id"]]: d["regions"] for d in r0.value["documents"]}
        r1, _ = group(pages=[p for p in sc.pages() if p["position"] != 1])
        rows, ids1 = ln.next_lineage(live, r1.value["documents"], self.ids())
        self.assertEqual(ids1[doc_id(3)], ids0[doc_id(1)])
        self.assertEqual([x["event"] for x in rows if x["stable_id"] == ids0[doc_id(1)]], ["kept"])

    def test_hidden_document_is_retired(self):
        r0, _ = group()
        _, ids0 = ln.next_lineage({}, r0.value["documents"], self.ids())
        live = {ids0[d["id"]]: d["regions"] for d in r0.value["documents"]}
        r1, _ = group(corrections=[correction(1, "hide", rid(13))])
        rows, _ = ln.next_lineage(live, r1.value["documents"], self.ids())
        self.assertIn({"stable_id": ids0[doc_id(13)], "event": "retired", "from_ids": [], "into_ids": [],
                       "regions": []}, rows)


    def ids_descending(self):
        n = iter(range(999, 0, -1))
        return lambda anchor: f"S{next(n):03d}"

    def test_merge_then_undo_does_not_depend_on_id_order(self):
        self.ids = self.ids_descending
        self.test_merge_then_undo_revives_the_id()

    def test_merge_then_undo_revives_the_id(self):
        r0, _ = group()
        rows, ids0 = ln.next_lineage({}, r0.value["documents"], self.ids())
        live = {x["stable_id"]: x["regions"] for x in rows}
        r1, _ = group(corrections=[correction(1, "join", rid(9, "r2"))])
        rows1, _ = ln.next_lineage(live, r1.value["documents"], self.ids())
        gone = [x for x in rows1 if x["event"] == "merged"]
        self.assertEqual([x["stable_id"] for x in gone], [ids0[doc_id(9, "r2")]])
        dormant = {ids0[doc_id(9, "r2")]: live[ids0[doc_id(9, "r2")]]}
        live = {k: v for k, v in {**live, **{x["stable_id"]: x["regions"] for x in rows1}}.items()
                if k not in dormant}
        rows2, ids2 = ln.next_lineage(live, r0.value["documents"], self.ids(), dormant)
        self.assertEqual(ids2, ids0)
        self.assertEqual([x["event"] for x in rows2 if x["stable_id"] == ids0[doc_id(9, "r2")]], ["revived"])


class Windows(unittest.TestCase):
    """Windows at safe boundaries give the same documents as the whole batch."""

    def test_windows_equal_whole_batch(self):
        pages = sc.big_batch(17 * 12)
        whole = dv.compute_grouping("batch-big", obs(pages, "p"), [])
        windowed = dv.assign_windows(pages, 40)
        labels = sorted({p["window"] for p in windowed})
        self.assertGreater(len(labels), 3)
        docs = []
        for w in labels:
            part = [p for p in windowed if p["window"] == w]
            docs += dv.compute_grouping(f"batch-big@{w}", obs(part, f"p{w}"), []).value["documents"]
        strip = lambda ds: sorted((d["regions"], d["status"], d["issues"]) for d in ds)
        self.assertEqual(strip(docs), strip(whole.value["documents"]))

    def test_no_cut_inside_a_reversed_letter(self):
        pages = dv.assign_windows(sc.pages(), 1)
        w = {p["position"]: p["window"] for p in pages}
        self.assertEqual(w[16], w[17])
        self.assertEqual(w[2], w[1])  # the terms page is not a safe cut

    def test_subject(self):
        self.assertEqual(dv.subject_of({"batch": "b"}), "b")
        self.assertEqual(dv.subject_of({"batch": "b", "window": "w0001"}), "b@w0001")
        self.assertEqual(dv.split_subject("b@w0001"), ("b", "w0001"))
        self.assertEqual(dv.split_subject("b"), ("b", ""))
