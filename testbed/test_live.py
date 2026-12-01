"""Unittests der Live-Schicht (Schwachstelle 7): Regeln und Alternativen."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import live  # noqa: E402

T = "place.population"


def inp(oid, role, lineage, at, amount):
    return {"role": role, "observation_id": oid, "lineage": lineage, "observed_at": at,
            "payload": {"value": {"type": "quantity", "value": {"amount": str(amount), "unit": "1"}}}}


# Hauptwert 1000 (eine belegte Linie, alt), Gegenwert 1200 aus zwei Linien,
# davon eine unbelegt, jüngste Beobachtung
INPUTS = [
    inp("o1", "derived_from", "wd:Q1", "2020-01-01", 1000),
    inp("o2", "supports", "wd:Q1", "2019-01-01", 1004),
    inp("o3", "contradicts", "url:stat.example", "2021-01-01", 1200),
    inp("o4", "contradicts", live.UNREFERENCED, "2023-01-01", 1201),
]
CLAIM_VALUE = {"amount": 1000, "unit": "1", "rank": "normal"}


class Alternatives(unittest.TestCase):
    def test_grouping(self):
        alts = live.build_alternatives(T, CLAIM_VALUE, INPUTS)
        self.assertEqual(len(alts), 2)
        self.assertEqual(alts[0].value, {"amount": 1000, "unit": "1"})
        self.assertEqual(alts[0].lineages, ["wd:Q1"])
        self.assertEqual(alts[1].value, {"amount": 1200, "unit": "1"})
        self.assertEqual(alts[1].lineages, ["url:stat.example", live.UNREFERENCED])

    def test_claim_inputs_ignored(self):
        alts = live.build_alternatives(T, CLAIM_VALUE, [{"role": "derived_from", "observation_id": None,
                                                         "lineage": None, "observed_at": None,
                                                         "payload": None}])
        self.assertEqual(len(alts), 1)


class Rules(unittest.TestCase):
    def setUp(self):
        self.alts = live.build_alternatives(T, CLAIM_VALUE, INPUTS)

    def test_two_rules_differ(self):
        """Testfall Schwachstelle 7: gleiche Frage, zwei Regeln, verschiedene Antworten."""
        a = live.decide(self.alts, "deriver_primary@1")
        b = live.decide(self.alts, "latest_recorded@1")
        self.assertEqual(a["value"]["amount"], 1000)
        self.assertEqual(b["value"]["amount"], 1200)
        self.assertEqual((a["rule"], b["rule"]), ("deriver_primary@1", "latest_recorded@1"))
        self.assertEqual(len(a["alternatives"]), 2)

    def test_versions_differ(self):
        self.assertEqual(live.decide(self.alts, "most_lineages@1")["value"]["amount"], 1200)
        v2 = live.decide(self.alts, "most_lineages@2")
        self.assertFalse(v2["decided"])  # 1:1 ohne unbelegte Linie
        self.assertIsNone(v2["value"])

    def test_latest_version_by_name(self):
        self.assertEqual(live.decide(self.alts, "most_lineages")["rule"], "most_lineages@2")

    def test_default(self):
        self.assertEqual(live.decide(self.alts)["rule"], "deriver_primary@1")

    def test_note_when_not_primary(self):
        self.assertIn("note", live.decide(self.alts, "latest_recorded@1"))
        self.assertNotIn("note", live.decide(self.alts, "deriver_primary@1"))

    def test_strict(self):
        r = live.decide(self.alts, "latest_recorded", strict=True)
        self.assertFalse(r["decided"])
        self.assertEqual(len(r["alternatives"]), 2)
        single = live.decide(self.alts[:1], strict=True)
        self.assertTrue(single["decided"])

    def test_unknown_rule(self):
        with self.assertRaises(ValueError):
            live.decide(self.alts, "majority@1")
        with self.assertRaises(ValueError):
            live.decide(self.alts, "most_lineages@9")


if __name__ == "__main__":
    unittest.main()
