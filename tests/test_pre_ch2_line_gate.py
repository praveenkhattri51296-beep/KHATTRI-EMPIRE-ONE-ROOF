import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "config/ultimate-master-workboard.json"
GATE = ROOT / "scripts/pre_ch2_line_gate.py"


class PreCh2LineGateTests(unittest.TestCase):
    def test_pre_ch2_processes_are_100_and_ch2_is_last(self):
        subprocess.run(["python3", str(ROOT / "scripts/build_ultimate_workboard.py")], cwd=ROOT, check=True, capture_output=True)
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["pre_ch2_process_lines"], 6)
        self.assertEqual(report["pre_ch2_process_completion"], 100)
        self.assertTrue(report["ch2_last_pending"])

    def test_process_completion_does_not_inflate_evidence_scores(self):
        board = json.loads(BOARD.read_text(encoding="utf-8"))
        lines = {row["name"]: row for row in board["work_lines"]}
        self.assertEqual(lines["CH1 Owner Control"]["score"], 47)
        self.assertIsNone(lines["Rights and Security"]["score"])
        self.assertEqual(lines["Laptop Owner-Approved Bridge"]["score"], 0)
        self.assertFalse(board["execution_policy"]["repeated_owner_prompting"])
        self.assertTrue(board["execution_policy"]["stop_at_ch2_boundary"])


if __name__ == "__main__":
    unittest.main()
