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
