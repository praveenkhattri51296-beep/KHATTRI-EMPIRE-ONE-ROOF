"""Backtest honesty: waiting for data is a valid answer, fake certainty is not."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.backtest import backtest  # noqa: E402


class BacktestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = backtest(ROOT)

    def test_it_returns_a_dict(self):
        self.assertIsInstance(self.result, dict)

    def test_the_status_is_an_expected_value(self):
        self.assertIn(self.result["status"], {"waiting-data", "calibrated"})

    def test_it_is_reproducible(self):
        self.assertEqual(self.result, backtest(ROOT))

    def test_waiting_data_is_not_dressed_up_as_calibration(self):
        if self.result["status"] == "waiting-data":
            blob = json.dumps(self.result).lower()
            self.assertNotIn('"confidence": 1', blob)

    def test_the_cli_exits_zero_on_a_valid_state(self):
        done = subprocess.run([sys.executable, "-B", "scripts/toonbaazi_backtest.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(json.loads(done.stdout)["status"], {"waiting-data", "calibrated"})


if __name__ == "__main__":
    unittest.main()
