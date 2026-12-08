"""Unit tests for testbed/deps/versions.py (M11, ADR-0031). Expected values
were checked with the reference implementations (Composer 2.11 Semver,
PHP version_compare, node-semver from npm 10.9) – see version_check.py for
the full comparison on the OSV exports."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "deps"))

import versions as V  # noqa: E402


class ComposerTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(V.composer_normalize("v2.3-beta"), "2.3.0.0-beta")
        self.assertEqual(V.composer_normalize("1.0.0-RC1"), "1.0.0.0-RC1")
        self.assertEqual(V.composer_normalize("1.0.0-p1"), "1.0.0.0-patch1")
        self.assertEqual(V.composer_normalize("8.x-dev"), "8.9999999.9999999.9999999-dev")
        self.assertIsNone(V.composer_normalize("dev-main"))
        self.assertIsNone(V.composer_normalize("1.5.7c"))

    def test_order(self):
        chain = ["1.0.0-dev", "1.0.0-alpha1", "1.0.0-beta1", "1.0.0-RC1", "1.0.0", "1.0.0-patch1", "1.0.1"]
        for a, b in zip(chain, chain[1:]):
            self.assertEqual(V.compare("Packagist", a, b), -1, (a, b))
        self.assertEqual(V.compare("Packagist", "v2.3", "2.3.0.0"), 0)
        self.assertIsNone(V.compare("Packagist", "dev-main", "1.0"))

    def test_ranges_as_composer(self):
        r = [{"type": "ECOSYSTEM", "events": [{"introduced": "4.0"}, {"fixed": "4.0.2"}]}]
        self.assertTrue(V.in_ranges("Packagist", "4.0.0-beta", r))   # >=4.0 includes 4.0 pre-releases
        self.assertTrue(V.in_ranges("Packagist", "4.0.1", r))
        self.assertFalse(V.in_ranges("Packagist", "4.0.2-RC1", r))   # <4.0.2 excludes the fix's pre-releases
        self.assertFalse(V.in_ranges("Packagist", "4.0.2", r))
        stable = [{"type": "ECOSYSTEM", "events": [{"introduced": "2.5.0-stable"}, {"fixed": "2.5.1"}]}]
        self.assertFalse(V.in_ranges("Packagist", "2.5.0-RC1", stable))
        bad = [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "1.5.7c"}]}]
        self.assertIsNone(V.in_ranges("Packagist", "1.5.6", bad))     # bound without order
        self.assertIsNone(V.in_ranges("Packagist", "dev-main", r))


class NpmTest(unittest.TestCase):
    def test_semver_precedence(self):  # SemVer 2.0 spec, section 11
        chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2",
                 "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
        for a, b in zip(chain, chain[1:]):
            self.assertEqual(V.compare("npm", a, b), -1, (a, b))
        self.assertEqual(V.compare("npm", "1.0.0+build.1", "1.0.0"), 0)
        self.assertEqual(V.compare("npm", "v1.2.3", "1.2.3"), 0)
        self.assertIsNone(V.semver_parse("=1.2.3"))
        self.assertIsNone(V.semver_parse("1.2"))

    def test_ranges(self):
        r = [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "2.1.2"}]}]
        self.assertTrue(V.in_ranges("npm", "2.0.0-beta", r))  # OSV order (= satisfies with includePrerelease)
        self.assertTrue(V.in_ranges("npm", "2.1.1", r))
        self.assertFalse(V.in_ranges("npm", "2.1.2", r))
        la = [{"type": "SEMVER", "events": [{"introduced": "1.0.0"}, {"last_affected": "1.4.0"}]}]
        self.assertTrue(V.in_ranges("npm", "1.4.0", la))
        self.assertFalse(V.in_ranges("npm", "1.4.1", la))
        self.assertFalse(V.in_ranges("npm", "0.9.0", la))


if __name__ == "__main__":
    unittest.main()
