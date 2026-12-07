"""Unit tests for domain 3 (science): parsing and pure compute functions."""

import importlib.util
import sys
import unittest
from pathlib import Path

SCI = Path(__file__).resolve().parent / "science"
sys.path.insert(0, str(SCI))


def _load(name, file):
    # own module names: domain 2 also has a module called derive
    spec = importlib.util.spec_from_file_location(name, SCI / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ex = _load("science_extract", "extract.py")
sd = _load("science_derive", "derive.py")
oa = _load("science_openalex", "openalex.py")


def paper(i, work, role, lineage, authors=()):
    return {"id": i, "work": work, "role": role, "lineage": lineage, "authors": list(authors)}


class Parsing(unittest.TestCase):
    def test_parse_normalises(self):
        e = ex.parse('Sure: {"finding": "x", "study_type": "Experimental", "system": "rat",'
                     ' "targets": [{"symbol": "nrf2 ", "role": "Protective"}, {"symbol": "bad symbol!", "role": "harmful"},'
                     ' {"symbol": "TNF", "role": "maybe"}]}')
        self.assertEqual(e["study_type"], "experimental")
        self.assertEqual(e["system"], "none")
        self.assertEqual(e["targets"], [{"symbol": "NRF2", "role": "protective"}])
        self.assertIsNone(ex.parse("no json"))

    def test_abstract_from_inverted_index(self):
        self.assertEqual(oa.abstract({"b": [1], "a": [0, 2]}), "a b a")
        self.assertIsNone(oa.abstract(None))

    def test_pseudonym_is_keyed_and_stable(self):
        a = oa.pseudonym("https://openalex.org/A1", b"k1")
        self.assertEqual(a, oa.pseudonym("A1", b"k1"))
        self.assertNotEqual(a, oa.pseudonym("A1", b"k2"))
        self.assertNotIn("A1", a)

    def test_rw_date(self):
        self.assertEqual(oa.rw_date("6/2/2026 0:00"), "2026-06-02")
        self.assertIsNone(oa.rw_date(""))


class Compute(unittest.TestCase):
    def test_expand_targets(self):
        out = sd.expand_targets([{"symbol": "PIK3CA/AKT1", "role": "protective"},
                                 {"symbol": "AKT1", "role": "harmful"}])
        self.assertEqual(out, [{"symbol": "AKT1", "role": "unclear"}, {"symbol": "PIK3CA", "role": "protective"}])

    def test_author_groups(self):
        ps = [paper("1", "W1", "protective", "lab:a", ["x"]), paper("2", "W2", "protective", "lab:b", ["y"]),
              paper("3", "W3", "protective", "lab:c", ["x", "z"])]
        self.assertEqual(sd.author_groups(ps), 2)

    def test_finding_majority_by_lineages_and_contradiction(self):
        t = sd.target("finding.target", "SIRT1")
        r = sd.compute_finding(t, [paper("c1", "W1", "protective", "lab:a"), paper("c2", "W2", "protective", "lab:a"),
                                   paper("c3", "W3", "harmful", "lab:b"), paper("c4", "W4", "harmful", "lab:c"),
                                   paper("c5", "W5", "harmful", "lab:a")])
        self.assertEqual((r.value["role"], r.value["lineages"], r.value["papers"]), ("harmful", 3, 3))
        roles = {i["id"]: i["role"] for i in r.inputs}
        # protective papers of lab:a are not contradictions: lab:a also supports
        self.assertEqual(roles, {"c3": "derived_from", "c4": "supports", "c5": "supports"})

    def test_finding_unclear_only(self):
        t = sd.target("finding.target", "X")
        self.assertIsNone(sd.compute_finding(t, [paper("c1", "W1", "unclear", "lab:a")]))

    def test_cites_and_basis(self):
        t = sd.target("paper.cites", "W9")
        w = {"id": "o9", "payload": {}}
        r = sd.compute_cites(t, w, {"W1": {"id": "o1", "kind": "source"}, "W2": {"id": "r2", "kind": "retraction"}})
        self.assertEqual(r.value, {"cites": ["W1"], "retracted": ["W2"]})
        self.assertIsNone(sd.compute_cites(t, w, {}))
        b = sd.compute_basis(sd.target("paper.basis", "W9"), {"id": "cv", "value": r.value}, {"W1": ["A", "B"]},
                             {"A": {"id": "fa", "value": {"lineages": 2}}, "B": {"id": "fb", "value": {"lineages": 1}}})
        self.assertEqual(b.value, {"cited": 1, "cited_retracted": 1, "findings": 2, "findings_supported": 1})


if __name__ == "__main__":
    unittest.main()
