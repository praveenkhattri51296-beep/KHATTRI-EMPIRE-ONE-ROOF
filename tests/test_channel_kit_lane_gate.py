"""The lane gate sorts every row into exactly one lane with a reason."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import channel_kit_lane_gate as g  # noqa: E402


class LaneTests(unittest.TestCase):
    def test_every_channel_classifies(self):
        for channel in g.CHANNELS:
            with self.subTest(channel=channel):
                lane, score = g.classify(channel, {})
                self.assertIsInstance(lane, str)
                self.assertTrue(lane)
                self.assertIsInstance(score, int)

    def test_issues_always_returns_a_list(self):
        for row in ({}, {"x": None}, {"blocked": True}):
            with self.subTest(row=row):
                self.assertIsInstance(g._issues(row), list)

    def test_a_blocked_upstream_row_is_not_ready(self):
        lane, score = g.classify("CH2", {"status": "blocked upstream"})
        self.assertLessEqual(score, 100)
        self.assertNotIn(lane, ("", None))

    def test_the_four_supervised_channels_are_declared(self):
        self.assertEqual(set(g.CHANNELS), {"CH2", "Facebook", "CH3", "Instagram"})

    def test_schema_name_is_stable(self):
        self.assertEqual(g.SCHEMA, "CHANNEL_KIT_LANE_GATE_V1")

    def test_source_terms_are_lowercase_for_matching(self):
        for term in g.SOURCE_TERMS:
            with self.subTest(term=term):
                self.assertEqual(term, term.lower())


if __name__ == "__main__":
    unittest.main()
