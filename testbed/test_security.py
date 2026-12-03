"""Unit tests for domain 2 (security): resolver and pure compute functions."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "security"))

import derive as sd  # noqa: E402
import resolve  # noqa: E402


def obs(i, payload, lineage="pypi", at="2025-01-01T00:00:00+00:00"):
    return {"id": i, "lineage_key": lineage, "observed_at": at, "payload": payload}


def adv(i, lineage, affected, severity=None, aliases=()):
    rec = {"id": i, "aliases": list(aliases), "severity": severity, "affected": affected}
    return obs(i, {"record": rec, "group": sd.group_of(rec)}, lineage)


def rng(*events):
    return [{"type": "ECOSYSTEM", "events": [dict([e]) for e in events]}]


class Resolver(unittest.TestCase):
    def test_markers_and_extras(self):
        reqs = resolve.applicable_requirements([
            "idna<4,>=2.5", 'PySocks>=1.5.6; extra == "socks"', 'tomli; python_version < "3.11"',
            'colorama; sys_platform == "win32"', 'a>=1; python_version >= "3.8"', "a<3", "x @ https://e.org/x.whl",
            "not a requirement ((("])
        self.assertEqual(reqs, {"idna": "<4,>=2.5", "a": ">=1,<3"})

    def test_select_final_python_prerelease(self):
        avail = {"1.0": None, "2.0": ">=3.13", "2.1rc1": None}
        self.assertEqual(resolve.select("", avail), "1.0")  # 2.0 excludes 3.12, rc only if nothing final
        self.assertEqual(resolve.select(">=1.5", avail), "2.1rc1")
        self.assertIsNone(resolve.select(">=3", avail))

    def test_possible_selections(self):
        rel = {"1.0": {"uploaded": "2023-01-01", "requires_python": None},
               "2.0": {"uploaded": "2025-01-01", "requires_python": None},
               "2.1": {"uploaded": "2025-03-01", "requires_python": ">=3.13"},
               "2.2": {"uploaded": "2025-04-01", "requires_python": None}}
        self.assertEqual(resolve.possible_selections("", rel), {"1.0", "2.0", "2.2"})
        self.assertEqual(resolve.possible_selections("<2", rel), {"1.0"})
        self.assertEqual(sorted(resolve.window_baseline_versions(rel)), ["1.0", "2.0", "2.2"])


class Ranges(unittest.TestCase):
    def test_osv_ranges(self):
        r = rng(("introduced", "0"), ("fixed", "2.32.0"))
        self.assertTrue(sd.in_ranges("2.31.0", r))
        self.assertFalse(sd.in_ranges("2.32.0", r))
        r = rng(("introduced", "1.0"), ("last_affected", "1.4"), ("introduced", "2.0"), ("fixed", "2.1"))
        self.assertEqual([sd.in_ranges(v, r) for v in ["0.9", "1.4", "1.5", "2.0.5", "2.1"]],
                         [False, True, False, True, False])

    def test_group(self):
        self.assertEqual(sd.group_of({"id": "PYSEC-1", "aliases": ["GHSA-b", "CVE-2024-2", "CVE-2024-1"]}),
                         "CVE-2024-1")
        self.assertEqual(sd.group_of({"id": "PYSEC-1", "aliases": ["GHSA-b"]}), "GHSA-b")
        self.assertEqual(sd.group_of({"id": "PYSEC-1", "aliases": []}), "PYSEC-1")

    def test_alias_closure(self):
        # GHSA lists no alias, PyPA links it to the CVE: one group, not two
        g = adv("GHSA-p", "osv:ghsa", [])
        p = adv("PYSEC-2", "osv:pypa", [], aliases=["CVE-2025-9", "GHSA-p"])
        o = adv("PYSEC-3", "osv:pypa", [])
        self.assertEqual(sd.alias_groups([g, p, o]), {"GHSA-p": "CVE-2025-9", "PYSEC-2": "CVE-2025-9",
                                                     "PYSEC-3": "PYSEC-3"})
        self.assertEqual(sd.alias_groups([g, o]), {"GHSA-p": "GHSA-p", "PYSEC-3": "PYSEC-3"})


class Affected(unittest.TestCase):
    rel = obs("r", {"entity": "req@2.0"})

    def test_two_lineages_agree(self):
        a = adv("GHSA-x", "osv:ghsa", [{"package": "req", "ranges": rng(("introduced", "0"), ("fixed", "3"))}],
                "HIGH", ["CVE-1"])
        b = adv("PYSEC-1", "osv:pypa", [{"package": "req", "ranges": [], "versions": ["2.0"]}], None, ["CVE-1"])
        r = sd.compute_affected(sd.target("pkg.affected", "req@2.0", {"vuln": "CVE-1"}), self.rel, [a, b])
        self.assertEqual(r.value, {"affected": True, "severity": "HIGH", "advisories": ["GHSA-x", "PYSEC-1"]})
        self.assertEqual([(i["id"], i["role"]) for i in r.inputs],
                         [("r", "derived_from"), ("GHSA-x", "derived_from"), ("PYSEC-1", "supports")])

    def test_other_lineage_disagrees_contested(self):
        a = adv("PYSEC-1", "osv:pypa", [{"package": "req", "ranges": rng(("introduced", "0"), ("fixed", "3"))}])
        b = adv("GHSA-x", "osv:ghsa", [{"package": "req", "ranges": rng(("introduced", "0"), ("fixed", "2"))}],
                "LOW")
        r = sd.compute_affected(sd.target("pkg.affected", "req@2.0", {"vuln": "x"}), self.rel, [a, b])
        self.assertEqual(r.value["severity"], "LOW")
        self.assertIn(("GHSA-x", "contradicts"), [(i["id"], i["role"]) for i in r.inputs])

    def test_not_affected_or_not_covered(self):
        a = adv("GHSA-x", "osv:ghsa", [{"package": "req", "ranges": rng(("introduced", "0"), ("fixed", "2"))}])
        c = adv("GHSA-y", "osv:ghsa", [{"package": "other", "ranges": rng(("introduced", "0"))}])
        t = sd.target("pkg.affected", "req@2.0", {"vuln": "x"})
        self.assertIsNone(sd.compute_affected(t, self.rel, [a, c]))
        self.assertIsNone(sd.compute_affected(t, None, [a]))


class Resolved(unittest.TestCase):
    def test_resolved_and_missing_metadata(self):
        rel = obs("r", {"requires_dist": ["urllib3<3,>=1.21", 'pysocks; extra == "socks"']})
        avail = {"urllib3": {"1.26.20": {"id": "u1", "requires_python": None},
                             "2.2.3": {"id": "u2", "requires_python": ">=3.8"},
                             "3.0.0": {"id": "u3", "requires_python": None}}}
        r = sd.compute_resolved(sd.target("pkg.resolved", "requests@2.32.3"), rel, avail)
        self.assertEqual(r.value, {"deps": {"urllib3": {"spec": "<3,>=1.21", "version": "2.2.3"}}})
        self.assertEqual([i["id"] for i in r.inputs], ["r", "u2"])
        r = sd.compute_resolved(sd.target("pkg.resolved", "x@1"), obs("r", {"requires_dist": None}), {})
        self.assertEqual(r.value, {"deps": {}})


class Vulnerable(unittest.TestCase):
    def test_scc(self):
        e = {"a": ["b"], "b": ["c", "a"], "c": ["d"], "d": []}
        self.assertEqual(sd.strongly_connected_with("a", e), {"a", "b"})
        self.assertEqual(sd.strongly_connected_with("c", e), {"c"})

    def test_paths_through_cycle_and_frontier(self):
        data = {"resolved": {"a@1": {"id": "ra", "deps": ["b@1", "u@2"]},
                             "b@1": {"id": "rb", "deps": ["a@1", "c@1"]}},
                "affected": {"b@1": [{"id": "fb", "vuln": "CVE-B", "severity": "LOW"}]},
                "frontier": {"u@2": {"id": "vu", "vulns": {"CVE-U": {"severity": "HIGH", "path": ["u@2", "x@9"]}}}}}
        r = sd.compute_vulnerable(sd.target("pkg.vulnerable", "a@1"), data)
        self.assertEqual(r.value, {"vulns": {"CVE-B": {"severity": "LOW", "path": ["a@1", "b@1"]},
                                             "CVE-U": {"severity": "HIGH", "path": ["a@1", "u@2", "x@9"]}}})
        self.assertEqual([i["id"] for i in r.inputs], ["ra", "rb", "fb", "vu"])
        self.assertIsNone(sd.compute_vulnerable(sd.target("pkg.vulnerable", "z@1"),
                                                {"resolved": {}, "affected": {}, "frontier": {}}))


class SafeUpgrade(unittest.TestCase):
    def claim(self, ver, *sev):
        return {"id": ver, "subject": f"p@{ver}",
                "value": {"vulns": {f"V{i}": {"severity": s, "path": []} for i, s in enumerate(sev)}}}

    def test_safe_version(self):
        t = sd.target("pkg.safe_upgrade", "p")
        r = sd.compute_safe_upgrade(t, [self.claim("1.0", "HIGH"), self.claim("1.1", "LOW"),
                                        self.claim("1.2", "UNKNOWN"), self.claim("1.10"), self.claim("2.0rc1")])
        self.assertEqual(r.value, {"upgrade_needed": True, "safe_version": "1.10", "bad_versions": 2,
                                   "known_versions": 5})
        r = sd.compute_safe_upgrade(t, [self.claim("1.0", "LOW")])
        self.assertEqual(r.value["upgrade_needed"], False)
        r = sd.compute_safe_upgrade(t, [self.claim("1.0", "CRITICAL")])
        self.assertIsNone(r.value["safe_version"])


if __name__ == "__main__":
    unittest.main()
