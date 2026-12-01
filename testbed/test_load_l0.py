"""Unittests für die Abbildung Strom → L0 (ohne Datenbank)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import load_l0  # noqa: E402


def row(sid, rev, change, amount="+10", refs=None, quals=None, ts="2020-01-01T00:00:00Z"):
    return {"entity": "Q1", "property": "P1082", "statement_id": sid, "rev_id": rev,
            "change": change, "timestamp": ts, "rank": "normal", "snaktype": "value",
            "value": {"type": "quantity", "value": {"amount": amount, "unit": "1"}},
            "qualifiers": quals or {}, "references": refs or []}


def ref(prop, value):
    return [{"snaks": {prop: [{"datavalue": {"value": value}}]}}]


class LineageTest(unittest.TestCase):
    def test_unreferenced(self):
        self.assertEqual(load_l0.lineage_key([]), "wikidata:unreferenced")

    def test_stated_in_wins_over_url(self):
        refs = [{"snaks": {"P854": [{"datavalue": {"value": "https://www.stat.example/x"}}],
                           "P248": [{"datavalue": {"value": {"id": "Q123"}}}]}}]
        self.assertEqual(load_l0.lineage_key(refs), "wd:Q123")

    def test_url_reduced_to_host(self):
        self.assertEqual(load_l0.lineage_key(ref("P854", "https://WWW.Stat.example/a?b=1")),
                         "url:stat.example")

    def test_only_first_reference_counts(self):
        refs = ref("P143", {"id": "Q328"}) + ref("P248", {"id": "Q9"})
        self.assertEqual(load_l0.lineage_key(refs), "imported:Q328")

    def test_unknown_reference_property(self):
        self.assertEqual(load_l0.lineage_key(ref("P813", {"time": "x"})), "ref:P813")


class ConditionsTest(unittest.TestCase):
    def q(self, time, precision):
        return {"P585": [{"datavalue": {"value": {"time": time, "precision": precision}}}]}

    def test_precision(self):
        self.assertEqual(load_l0.point_in_time(self.q("+2011-00-00T00:00:00Z", 9)),
                         {"point_in_time": "2011"})
        self.assertEqual(load_l0.point_in_time(self.q("+2011-03-01T00:00:00Z", 11)),
                         {"point_in_time": "2011-03-01"})

    def test_without_qualifier(self):
        self.assertIsNone(load_l0.point_in_time({}))


class StreamTest(unittest.TestCase):
    def test_chain_added_changed_removed_readded(self):
        rows = [row("s1", 1, "added"), row("s1", 2, "changed", "+12"),
                row("s1", 3, "removed"), row("s1", 4, "added", "+13")]
        obs = [o for _, o in load_l0.map_stream(rows)]
        self.assertEqual([o["kind"] for o in obs], ["source", "source", "retraction", "source"])
        self.assertIsNone(obs[0]["supersedes_observation_id"])
        self.assertEqual(obs[1]["supersedes_observation_id"], obs[0]["id"])
        self.assertEqual(obs[2]["supersedes_observation_id"], obs[1]["id"])
        self.assertIsNone(obs[3]["supersedes_observation_id"], "Wiederanlage überholt nichts")

    def test_ids_deterministic(self):
        a = [o["id"] for _, o in load_l0.map_stream([row("s1", 1, "added")])]
        b = [o["id"] for _, o in load_l0.map_stream([row("s1", 1, "added")])]
        self.assertEqual(a, b)

    def test_removed_without_source_fails(self):
        with self.assertRaises(ValueError):
            list(load_l0.map_stream([row("s1", 1, "removed")]))

    def test_term_and_payload(self):
        _, o = next(load_l0.map_stream([row("s1", 7, "added")]))
        self.assertEqual(o["term_id"], "place.population")
        self.assertEqual(o["payload"]["rev_id"], 7)
        self.assertNotIn("references", o["payload"])


if __name__ == "__main__":
    unittest.main()
