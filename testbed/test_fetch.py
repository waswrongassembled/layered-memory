"""Unittests für Extraktion und Diff in fetch.py (ohne Netz).

Aufruf: ~/.venvs/layered-memory/bin/python -m unittest testbed/test_fetch.py
"""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("LM_OFFLINE", "1")

import fetch  # noqa: E402


def statement(sid, prop, amount, rank="normal", refs=None):
    return {
        "id": sid,
        "type": "statement",
        "rank": rank,
        "mainsnak": {
            "snaktype": "value",
            "property": prop,
            "datavalue": {"type": "quantity", "value": {"amount": amount, "unit": "1"}},
        },
        "qualifiers": {},
        "references": refs or [],
    }


def revision(revid, ts, statements):
    return {"revid": revid, "parentid": revid - 1, "timestamp": ts, "statements": statements}


class ExtractTest(unittest.TestCase):
    def test_keeps_only_relevant_properties(self):
        item = {"claims": {"P1082": [statement("s1", "P1082", "+10")],
                           "P31": [statement("s2", "P31", "+1")]}}
        out = fetch.extract_statements(json.dumps(item))
        self.assertEqual(list(out), ["P1082"])

    def test_empty_item_serialized_as_list(self):
        self.assertEqual(fetch.extract_statements(json.dumps({"claims": []})), {})

    def test_missing_or_broken_content(self):
        self.assertIsNone(fetch.extract_statements(None))
        self.assertIsNone(fetch.extract_statements("{kaputt"))

    def test_hidden_revision_marked_unavailable(self):
        data = {"query": {"pages": [{"revisions": [
            {"revid": 1, "timestamp": "t", "slots": {"main": {"texthidden": True}}}]}]}}
        rev = fetch.reduce_content_page(data)["query"]["pages"][0]["revisions"][0]
        self.assertIsNone(rev["statements"])
        self.assertTrue(rev["content_unavailable"])
        self.assertNotIn("slots", rev)


class DiffTest(unittest.TestCase):
    def run_diff(self, revisions):
        prev, rows = {}, []
        for rev in revisions:
            changes, prev = fetch.diff_revisions("Q1", prev, rev)
            rows.extend(changes)
        return rows

    def test_added_changed_removed(self):
        rows = self.run_diff([
            revision(10, "2020-01-01T00:00:00Z", {"P1082": [statement("s1", "P1082", "+10")]}),
            revision(11, "2021-01-01T00:00:00Z", {"P1082": [statement("s1", "P1082", "+12")]}),
            revision(12, "2022-01-01T00:00:00Z", {}),
        ])
        self.assertEqual([r["change"] for r in rows], ["added", "changed", "removed"])
        self.assertEqual(rows[1]["value"]["value"]["amount"], "+12")
        self.assertEqual(rows[2]["rev_id"], 12)

    def test_reference_change_counts_as_change(self):
        ref = [{"snaks": {"P248": []}}]
        rows = self.run_diff([
            revision(10, "t1", {"P1082": [statement("s1", "P1082", "+10")]}),
            revision(11, "t2", {"P1082": [statement("s1", "P1082", "+10", refs=ref)]}),
        ])
        self.assertEqual([r["change"] for r in rows], ["added", "changed"])

    def test_unchanged_revision_produces_nothing(self):
        st = {"P1082": [statement("s1", "P1082", "+10")]}
        rows = self.run_diff([revision(10, "t1", st), revision(11, "t2", st)])
        self.assertEqual(len(rows), 1)

    def test_unavailable_revision_keeps_state(self):
        st = {"P1082": [statement("s1", "P1082", "+10")]}
        hidden = {"revid": 11, "parentid": 10, "timestamp": "t2", "statements": None}
        rows = self.run_diff([revision(10, "t1", st), hidden, revision(12, "t3", st)])
        self.assertEqual(len(rows), 1, "versteckte Revision darf keine Entfernung erzeugen")

    def test_baseline_flag(self):
        base = revision(9, "t0", {"P17": [statement("s9", "P17", "+1")]})
        base["baseline"] = True
        rows = self.run_diff([base])
        self.assertTrue(rows[0]["baseline"])


if __name__ == "__main__":
    unittest.main()
