"""The workboard must agree with the status file it is built from."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "config" / "ultimate-master-workboard.json"
STATUS = ROOT / "reports" / "ultimate-status.json"


class ConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "scripts/build_ultimate_workboard.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        cls.code = done.returncode
        cls.report = json.loads(done.stdout)
        cls.board = json.loads(BOARD.read_text())
        cls.status = json.loads(STATUS.read_text())

    def test_it_runs(self):
        self.assertEqual(self.code, 0)

    def test_overall_matches_the_status_file(self):
        scores = {row["name"]: row["earned"] for row in self.board["score_lines"]}
        self.assertEqual(scores["Overall mission completion"],
                         self.status["mission_completion_score"])

    def test_backend_matches_the_status_file(self):
        scores = {row["name"]: row["earned"] for row in self.board["score_lines"]}
        self.assertEqual(scores["Backend integrity"],
                         self.status["system_integrity_score"])

    def test_no_score_exceeds_its_possible(self):
        for row in self.board["score_lines"]:
            with self.subTest(row=row["name"]):
                self.assertLessEqual(row["earned"], row["possible"])

    def test_every_line_carries_its_possible(self):
        for row in self.board["score_lines"]:
            with self.subTest(row=row["name"]):
                self.assertIsInstance(row["possible"], int)
                self.assertGreater(row["possible"], 0)

    def test_the_kit_mirror_is_identical(self):
        mirror = ROOT / "kit-source-v11.23" / "app" / "config" / "ultimate-master-workboard.json"
        self.assertEqual(BOARD.read_bytes(), mirror.read_bytes(),
                         "the packaged board drifted from the master")

    def test_the_report_is_self_consistent(self):
        self.assertEqual(self.report["mission_score"],
                         self.status["mission_completion_score"])


if __name__ == "__main__":
    unittest.main()
