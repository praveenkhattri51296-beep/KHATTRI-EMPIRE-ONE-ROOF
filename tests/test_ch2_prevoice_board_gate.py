"""The pre-voice board gate exists to stop score inflation. Prove it does."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_prevoice_board_gate as gate  # noqa: E402

BOARD = ROOT / "toonbaazi/production/episodes/tb-s01e01/ch2-pre-voice-master-board.json"


class RealBoardTests(unittest.TestCase):
    def test_the_gate_runs_and_reports(self):
        done = subprocess.run([sys.executable, "-B",
                               "scripts/ch2_prevoice_board_gate.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=120)
        report = json.loads(done.stdout)
        self.assertIn("failures", report)
        self.assertIn("lines", report)
        self.assertEqual(report["lines"], len(json.loads(BOARD.read_text())["lines"]))

    def test_the_board_keeps_its_honest_split(self):
        board = json.loads(BOARD.read_text())
        self.assertEqual(board["green_100_process_lines"], 19)
        # Ten lines are deliberately below 100. A board where everything is 100
        # is the inflation this gate exists to catch.
        self.assertEqual(board["honest_non_100_quality_lines"], 10)

    def test_pending_last_items_have_no_score(self):
        board = json.loads(BOARD.read_text())
        for row in board["pending_last"]:
            with self.subTest(row=row.get("name")):
                self.assertIsNone(row.get("score"))

    def test_voice_selection_is_not_automatic(self):
        board = json.loads(BOARD.read_text())
        self.assertIs(board["voice_entry"]["auto_selection"], False)
        self.assertIsNone(board["voice_entry"]["final_voice_score"])

    def test_boundaries_are_all_false(self):
        board = json.loads(BOARD.read_text())
        for key, value in board["boundaries"].items():
            with self.subTest(key=key):
                self.assertIs(value, False)


class InflationTests(unittest.TestCase):
    """Feed the gate a doctored board and confirm it refuses."""

    def _run_with(self, mutate):
        original = BOARD.read_text()
        doc = json.loads(original)
        mutate(doc)
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "board.json"
            fake.write_text(json.dumps(doc))
            with mock.patch.object(gate, "P", fake):
                return gate.main()

    def test_a_faked_100_on_a_pending_line_fails(self):
        def mutate(doc):
            doc["pending_last"][0]["score"] = 100
        self.assertEqual(self._run_with(mutate), 1)

    def test_inflated_quality_scores_fail(self):
        def mutate(doc):
            doc["lines"][1]["quality_evidence_score"] = 100
        self.assertEqual(self._run_with(mutate), 1)

    def test_line_order_drift_fails(self):
        def mutate(doc):
            doc["lines"].reverse()
        self.assertEqual(self._run_with(mutate), 1)

    def test_revision_binding_drift_fails(self):
        def mutate(doc):
            doc["production_revision"] = 5
        self.assertEqual(self._run_with(mutate), 1)

    def test_opened_voice_gate_fails(self):
        def mutate(doc):
            doc["voice_entry"]["auto_selection"] = True
        self.assertEqual(self._run_with(mutate), 1)


if __name__ == "__main__":
    unittest.main()
