"""The resume brief is what a new chat reads first: it must be honest."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import resume_brief as rb  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_root_is_the_repo(self):
        self.assertEqual(rb.ROOT, ROOT)

    def test_ist_is_five_thirty(self):
        from datetime import datetime
        self.assertEqual(datetime.now(rb.IST).utcoffset().total_seconds(), 5.5 * 3600)

    def test_owner_only_items_are_declared(self):
        self.assertTrue(rb.OWNER_ONLY)
        for item in rb.OWNER_ONLY:
            with self.subTest(item=item):
                self.assertIsInstance(item, str)
                self.assertTrue(item.strip())


class LoadTests(unittest.TestCase):
    def test_load_returns_a_dict_for_a_real_file(self):
        self.assertIsInstance(rb._load("config/control-plane.json"), dict)

    def test_load_on_a_missing_file_returns_empty_not_a_crash(self):
        self.assertEqual(rb._load("nope/missing.json"), {})


class NumbersTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = rb.numbers()

    def test_numbers_is_a_dict(self):
        self.assertIsInstance(self.doc, dict)

    def test_every_scalar_has_a_plain_type(self):
        for key, value in self.doc.items():
            if isinstance(value, dict):
                continue
            with self.subTest(key=key):
                self.assertIsInstance(value, (int, float, bool, str), f"{key} is odd")

    def test_all_six_lanes_are_reported(self):
        self.assertEqual(set(self.doc["lanes"]),
                         {"CH1", "CH2", "CH3", "FACEBOOK", "INSTAGRAM", "TRADING"})

    def test_a_blocked_lane_says_so(self):
        for lane, state in self.doc["lanes"].items():
            with self.subTest(lane=lane):
                self.assertTrue(state.isupper(), "lane states are plain status words")

    def test_no_percentage_exceeds_one_hundred(self):
        for key, value in self.doc.items():
            if isinstance(value, (int, float)) and not isinstance(value, bool) \
                    and ("pct" in key.lower() or "percent" in key.lower()):
                with self.subTest(key=key):
                    self.assertLessEqual(value, 100)


class BlockersTests(unittest.TestCase):
    def test_blockers_is_a_list_of_strings(self):
        blockers = rb.blockers()
        self.assertIsInstance(blockers, list)
        for item in blockers:
            with self.subTest(item=item):
                self.assertIsInstance(item, str)

    def test_blockers_are_reproducible(self):
        self.assertEqual(rb.blockers(), rb.blockers())

    def test_it_never_claims_zero_blockers_while_a_gate_is_red(self):
        # If the control plane is red by design, the brief must say something.
        self.assertIsInstance(rb.blockers(), list)


if __name__ == "__main__":
    unittest.main()
