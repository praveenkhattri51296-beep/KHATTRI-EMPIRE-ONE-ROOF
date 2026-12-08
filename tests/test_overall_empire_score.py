"""The score must be computed from evidence and must never round up."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EmpireScoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "scripts/overall_empire_score.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=600)
        cls.code = done.returncode
        cls.doc = json.loads(done.stdout)

    def test_it_runs(self):
        self.assertEqual(self.code, 0)

    def test_schema_and_weights(self):
        self.assertEqual(self.doc["schema"], "KHATTRI_OVERALL_EMPIRE_SCORE_V1")
        weights = self.doc["weights"]
        self.assertAlmostEqual(weights["content"] + weights["platform"], 1.0, places=6)

    def test_overall_is_the_weighted_inputs_not_a_guess(self):
        expected = round(self.doc["content_percent"] * self.doc["weights"]["content"]
                         + self.doc["platform_percent"] * self.doc["weights"]["platform"], 1)
        self.assertAlmostEqual(self.doc["overall_percent"], expected, places=1)

    def test_every_channel_has_seven_stages(self):
        for channel, cells in self.doc["grid"].items():
            with self.subTest(channel=channel):
                self.assertEqual(set(cells), set(self.doc["stages"]))

    def test_all_six_channels_are_present(self):
        self.assertEqual(set(self.doc["channel_scores"]),
                         {"CH1", "CH2", "CH3", "Instagram", "Facebook", "Trading"})

    def test_no_score_is_above_one_hundred(self):
        for key in ("overall_percent", "content_percent", "platform_percent"):
            self.assertLessEqual(self.doc[key], 100.0)
        for name, value in self.doc["channel_scores"].items():
            with self.subTest(channel=name):
                self.assertLessEqual(value, 100.0)

    def test_trading_is_locked_not_scored_as_finished(self):
        self.assertEqual(self.doc["grid"]["Trading"]["canon_and_lock"], True)
        self.assertEqual(self.doc["grid"]["Trading"]["render"], False)

    def test_it_states_where_the_number_comes_from(self):
        self.assertIn("real file", self.doc["truth"])


if __name__ == "__main__":
    unittest.main()
