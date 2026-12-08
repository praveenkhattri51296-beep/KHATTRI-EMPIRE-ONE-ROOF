"""The CH2 asset board must classify, prioritise and lane every asset."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import build_asset_board as b  # noqa: E402


class PathTests(unittest.TestCase):
    def test_the_board_lives_inside_ep01(self):
        self.assertIn("tb-s01e01", str(b.EPISODE))

    def test_inputs_and_output_are_siblings(self):
        self.assertEqual(b.PLAN_PATH.parent, b.EPISODE)
        self.assertEqual(b.OUTPUT.parent, b.EPISODE)

    def test_output_does_not_overwrite_an_input(self):
        self.assertNotIn(b.OUTPUT, (b.PLAN_PATH, b.MANIFEST_PATH))


class KindTests(unittest.TestCase):
    

    def test_an_unknown_id_still_gets_a_kind(self):
        self.assertIsInstance(b.asset_kind("something-weird"), str)

    def test_kind_is_stable(self):
        self.assertEqual(b.asset_kind("bg-alley"), b.asset_kind("bg-alley"))


class PriorityTests(unittest.TestCase):
    def test_an_early_frequent_asset_is_urgent(self):
        self.assertIn(b.priority(0, 20), {"P0", "P1", "urgent", "high"})

    def test_a_late_rare_asset_is_p2(self):
        # Only P0/P1/P2 exist: the board never invents a lower bucket.
        self.assertEqual(b.priority(900, 1), "P2")

    def test_three_uses_promotes_even_a_late_asset_to_p0(self):
        self.assertEqual(b.priority(900, 3), "P0")

    def test_a_mid_slot_asset_is_p1(self):
        self.assertEqual(b.priority(200, 1), "P1")

    def test_under_135_frames_is_p0(self):
        self.assertEqual(b.priority(134, 1), "P0")

    def test_135_frames_is_no_longer_p0_unless_reused(self):
        self.assertEqual(b.priority(135, 1), "P1")


class LaneTests(unittest.TestCase):
    def test_every_kind_gets_a_lane(self):
        for kind in ("char", "bg", "prop", "fx", "ui", "unknown"):
            with self.subTest(kind=kind):
                self.assertIsInstance(b.lane(kind), str)

    def test_lane_is_stable(self):
        self.assertEqual(b.lane("char"), b.lane("char"))


if __name__ == "__main__":
    unittest.main()
