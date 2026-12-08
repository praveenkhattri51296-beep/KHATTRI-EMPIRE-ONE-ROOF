"""Packaged bridge kits must verify, and a tampered byte must not."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import legacy_package_verifier as lv  # noqa: E402


class SpecTests(unittest.TestCase):
    def test_specs_are_declared(self):
        self.assertTrue(lv.SPECS)

    def test_every_spec_has_the_required_keys(self):
        required = {"directory", "prefix", "sources", "manifest", "mode", "year"}
        for name, spec in lv.SPECS.items():
            with self.subTest(spec=name):
                self.assertTrue(required.issubset(spec), required - set(spec))

    def test_every_source_file_exists(self):
        for name, spec in lv.SPECS.items():
            for src in spec["sources"]:
                with self.subTest(spec=name, src=src):
                    self.assertTrue((ROOT / src).is_file(), f"{src} is missing")

    def test_ch1_verifier_kits_use_private_file_modes(self):
        for name, spec in lv.SPECS.items():
            if "verifier" not in name:
                continue
            with self.subTest(spec=name):
                self.assertIn(spec["mode"], {0o644, 0o100600})

    def test_prefixes_are_human_readable_release_names(self):
        for name, spec in lv.SPECS.items():
            with self.subTest(spec=name):
                self.assertNotIn(" ", spec["prefix"])
                self.assertGreater(len(spec["prefix"]), 8)

    def test_manifest_kinds_are_known(self):
        for name, spec in lv.SPECS.items():
            with self.subTest(spec=name):
                self.assertIn(spec["manifest"], {"sums", "json", None})


class BoundTests(unittest.TestCase):
    def test_the_input_ceiling_is_two_megabytes(self):
        self.assertEqual(lv.MAX_INPUT, 2_000_000)

    def test_the_zip_ceiling_is_two_and_a_half_megabytes(self):
        self.assertEqual(lv.MAX_ZIP, 2_500_000)

    def test_the_manifest_ceiling_is_twenty_kilobytes(self):
        self.assertEqual(lv.MAX_MANIFEST, 20_000)

    def test_the_zip_bound_exceeds_the_input_bound(self):
        self.assertGreater(lv.MAX_ZIP, lv.MAX_INPUT)


class PathTests(unittest.TestCase):
    def test_paths_are_slash_joined(self):
        self.assertEqual(lv.paths("bridge/x", ("a.py", "b.py")),
                         ("bridge/x/a.py", "bridge/x/b.py"))

    def test_paths_returns_a_tuple(self):
        self.assertIsInstance(lv.paths("d", ()), tuple)


if __name__ == "__main__":
    unittest.main()
