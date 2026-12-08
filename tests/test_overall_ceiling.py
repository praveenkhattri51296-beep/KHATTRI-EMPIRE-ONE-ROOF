"""The ceiling script must be arithmetic on its own grid, not an opinion."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CeilingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "scripts/overall_ceiling.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        cls.doc = json.loads(done.stdout)
        cls.report = json.loads((ROOT / "reports" / "overall-ceiling.json").read_text())

    def test_it_runs(self):
        self.assertEqual(self.report["schema"], "KHATTRI_OVERALL_CEILING_V1")

    def test_the_ceiling_is_never_below_today(self):
        self.assertGreaterEqual(self.doc["ceiling_without_owner"]["overall"],
                                self.doc["today"]["overall"])

    def test_machine_can_flip_and_owner_cells_do_not_overlap(self):
        machine = set(self.doc["machine_can_flip"])
        owner = set(self.doc["to_100_requires_owner_for"])
        self.assertEqual(machine & owner, set())

    def test_no_cell_appears_in_two_buckets(self):
        buckets = [set(self.doc["machine_can_flip"]),
                   set(self.doc["to_100_requires_owner_for"]),
                   set(self.doc["structurally_blocked"])]
        for i in range(len(buckets)):
            for j in range(i + 1, len(buckets)):
                self.assertEqual(buckets[i] & buckets[j], set())

    def test_trading_is_structurally_blocked_everywhere(self):
        blocked = self.doc["structurally_blocked"]
        self.assertTrue(any(cell.startswith("Trading.") for cell in blocked))

    def test_audience_is_structurally_blocked(self):
        blocked = self.doc["structurally_blocked"]
        self.assertTrue(any(cell.endswith(".measured_audience") for cell in blocked))


if __name__ == "__main__":
    unittest.main()
