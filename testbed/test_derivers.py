"""Unittests der Ableiter (reine compute-Funktionen, ohne Datenbank)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import derivers as d  # noqa: E402

WD = d.WD


def obs(oid, amount, unit="1", rank="normal", lineage="wd:Q1", at="2020-01-01T00:00:00Z",
        snaktype="value", qualifiers=None, item=None):
    value = ({"type": "wikibase-entityid", "value": {"id": item}} if item else
             {"type": "quantity", "value": {"amount": amount, "unit": unit}})
    return {"id": oid, "lineage_key": lineage, "observed_at": at,
            "payload": {"rank": rank, "snaktype": snaktype, "value": value,
                        "qualifiers": qualifiers or {}}}


def roles(result):
    return {i["id"]: i["role"] for i in result.inputs}


POP = d.target("place.population", "Q1741", {"point_in_time": "2020"})


class CurrentValueTest(unittest.TestCase):
    def test_single_value(self):
        r = d.compute_current_value(POP, [obs("o1", "+1900000")])
        self.assertEqual(r.value, {"amount": 1900000, "unit": "1", "rank": "normal"})
        self.assertEqual(roles(r), {"o1": "derived_from"})

    def test_preferred_beats_normal(self):
        r = d.compute_current_value(POP, [obs("o1", "+1", rank="normal"),
                                          obs("o2", "+2", rank="preferred")])
        self.assertEqual(r.value["amount"], 2)
        self.assertNotIn("o1", roles(r), "niedrigerer Rang ist keine Eingabe")

    def test_deprecated_and_novalue_ignored(self):
        self.assertIsNone(d.compute_current_value(POP, [obs("o1", "+1", rank="deprecated"),
                                                        obs("o2", "+1", snaktype="novalue")]))

    def test_close_values_support(self):
        r = d.compute_current_value(POP, [obs("o1", "+1000", lineage="wd:Q1"),
                                          obs("o2", "+1005", lineage="url:x", at="2019-01-01T00:00:00Z")])
        self.assertEqual(roles(r), {"o1": "derived_from", "o2": "supports"})

    def test_deviation_other_lineage_contradicts(self):
        r = d.compute_current_value(POP, [obs("o1", "+1000", lineage="wd:Q1"),
                                          obs("o2", "+1050", lineage="url:x", at="2019-01-01T00:00:00Z")])
        self.assertEqual(roles(r)["o2"], "contradicts")

    def test_deviation_same_lineage_no_edge(self):
        r = d.compute_current_value(POP, [obs("o1", "+1000", at="2021-01-01T00:00:00Z"),
                                          obs("o2", "+1050", at="2019-01-01T00:00:00Z")])
        self.assertEqual(roles(r), {"o1": "derived_from"})

    def test_referenced_beats_unreferenced(self):
        r = d.compute_current_value(POP, [obs("o1", "+1", lineage="wikidata:unreferenced",
                                              at="2022-01-01T00:00:00Z"),
                                          obs("o2", "+2", lineage="wd:Q9")])
        self.assertEqual(r.value["amount"], 2)

    def test_partial_population_ignored(self):
        part = {"P518": [{"snaktype": "value"}]}
        r = d.compute_current_value(POP, [obs("o1", "+4419", qualifiers=part, at="2025-01-01T00:00:00Z"),
                                          obs("o2", "+146455", lineage="url:x")])
        self.assertEqual(r.value["amount"], 146455)
        self.assertNotIn("o1", roles(r))

    def test_area_units(self):
        area = d.target("place.area", "Q1741")
        r = d.compute_current_value(area, [obs("o1", "+414870000", unit=WD + "Q25343")])
        self.assertAlmostEqual(r.value["amount"], 414.87)
        self.assertEqual(r.value["unit"], "km2")

    def test_unknown_unit_dropped(self):
        self.assertIsNone(d.compute_current_value(POP, [obs("o1", "+5", unit=WD + "Q49628")]))
        area = d.target("place.area", "Q1")
        self.assertIsNone(d.compute_current_value(area, [obs("o1", "+5", unit="1")]))

    def test_item_prefers_open_ended(self):
        hog = d.target("place.head_of_government", "Q1741")
        ended = {"P582": [{"snaktype": "value", "datavalue": {"value": {"time": "+2018-05-24T00:00:00Z"}}}]}
        r = d.compute_current_value(hog, [obs("o1", None, item="Q100", qualifiers=ended),
                                          obs("o2", None, item="Q200", at="2018-05-25T00:00:00Z")])
        self.assertEqual(r.value["item"], "Q200")


def claim(cid, subject, amount, pit=None, **extra):
    return {"id": cid, "subject": subject, "conditions": {"point_in_time": pit} if pit else {},
            "value": {"amount": amount, **extra}}


class ClaimConditionsTest(unittest.TestCase):
    def test_truncated_to_year(self):
        self.assertEqual(d.claim_conditions({"point_in_time": "2016-01-01"}), {"point_in_time": "2016"})
        self.assertEqual(d.claim_conditions({"point_in_time": "2016"}), {"point_in_time": "2016"})

    def test_coarser_precision_kept(self):
        c = {"point_in_time": "1950-00-00T00:00:00Z", "precision": 8}
        self.assertEqual(d.claim_conditions(c), c)

    def test_empty(self):
        self.assertEqual(d.claim_conditions({}), {})


class AggregateTest(unittest.TestCase):
    def test_series_sorted_without_undated(self):
        t = d.target("place.population_series", "Q1")
        r = d.compute_population_series(t, [claim("c2", "Q1", 20, "2020"), claim("c1", "Q1", 10, "2010"),
                                            claim("c0", "Q1", 5)])
        self.assertEqual(r.value["points"], [["2010", 10], ["2020", 20]])
        self.assertEqual([i["id"] for i in r.inputs], ["c1", "c2"])

    def test_density_uses_latest(self):
        t = d.target("place.population_density", "Q1")
        r = d.compute_population_density(t, [claim("p1", "Q1", 100, "2010"), claim("p2", "Q1", 200, "2020")],
                                         [claim("a1", "Q1", 4.0)])
        self.assertEqual(r.value, {"per_km2": 50.0, "population_point_in_time": "2020"})
        self.assertEqual({i["id"] for i in r.inputs}, {"p2", "a1"})

    def test_density_missing_area(self):
        t = d.target("place.population_density", "Q1")
        self.assertIsNone(d.compute_population_density(t, [claim("p1", "Q1", 1, "2020")], []))

    def test_growth_ten_years(self):
        s = {"id": "s1", "value": {"points": [["2000", 100], ["2010", 100], ["2015", 110], ["2020", 121]]}}
        r = d.compute_growth_rate(d.target("place.population_growth", "Q1"), s)
        self.assertEqual((r.value["from"], r.value["to"]), ("2010", "2020"))
        self.assertAlmostEqual(r.value["cagr"], 1.21 ** 0.1 - 1, places=6)

    def test_growth_needs_two_years(self):
        s = {"id": "s1", "value": {"points": [["2020", 1], ["2020-06", 2]]}}
        self.assertIsNone(d.compute_growth_rate(d.target("place.population_growth", "Q1"), s))

    def test_ranking_prefers_precise_pit(self):
        t = d.target("place.population_ranking", d.RANKING_SUBJECT, {"year": 2020})
        r = d.compute_ranking(t, [claim("a", "QA", 10, "2020"), claim("a2", "QA", 30, "2020-12-31"),
                                  claim("b", "QB", 20, "2020"), claim("c", "QC", 99, "2021")])
        self.assertEqual(r.value["ranking"], [["QA", 30], ["QB", 20]])


class RegistryTest(unittest.TestCase):
    def test_only_current_value_reads_provenance(self):
        self.assertEqual([x.name for x in d.ALL if x.reads_provenance], ["current_value"])


if __name__ == "__main__":
    unittest.main()
