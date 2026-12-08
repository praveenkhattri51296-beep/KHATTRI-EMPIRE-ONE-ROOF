"""The bridge contract gate must reject ambiguous or oversized contracts."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import laptop_bridge_contract_gate as g  # noqa: E402


class StrictJsonTests(unittest.TestCase):
    def test_duplicate_keys_are_ambiguous(self):
        with self.assertRaises(ValueError):
            g._unique_object([("a", 1), ("a", 2)])

    def test_unique_keys_pass(self):
        self.assertEqual(g._unique_object([("a", 1), ("b", 2)]), {"a": 1, "b": 2})

    def test_nan_is_rejected(self):
        for raw in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    g._reject_constant(raw)

    def test_non_finite_floats_are_rejected(self):
        with self.assertRaises(ValueError):
            g._finite_float("NaN")

    def test_real_floats_survive(self):
        self.assertEqual(g._finite_float("2.5"), 2.5)


class ContractTests(unittest.TestCase):
    def test_the_contract_path_is_repo_local(self):
        self.assertEqual(g.PATH.parent, g.ROOT / "config")

    def test_the_size_bound_is_tight(self):
        self.assertLessEqual(g.MAX_CONTRACT_BYTES, 512 * 1024)

    def test_the_real_contract_exists(self):
        self.assertTrue(g.PATH.is_file())


if __name__ == "__main__":
    unittest.main()
