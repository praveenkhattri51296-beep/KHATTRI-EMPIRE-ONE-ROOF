import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import strict_line_progression_gate

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/strict_line_progression_gate.py"
CONTRACT = ROOT / "config/strict-line-progression.json"


class StrictLineProgressionGateTests(unittest.TestCase):
    def test_ch1_remains_active_and_laptop_precedes_ch2(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["active_line"], 1)
        self.assertEqual(report["active_name"], "CH1 Owner Control")
        self.assertIn(report["ch1_receipt_state"], ("PENDING_OWNER_RECEIPT", "PENDING_INDEPENDENT_CHANNEL_ID_PIN", "VERIFIED_READ_ONLY_OWNER_CONTROL"))
        self.assertFalse(report["line_2_active"])
        self.assertTrue(report["laptop_before_ch2"])

    def test_sequence_drift_reports_blocker_without_crashing(self):
        board = json.loads((ROOT / "config/ultimate-master-workboard.json").read_text(encoding="utf-8"))
        original = board["work_lines"]
        for variant in (original[:-2] + original[-1:], original[:-1], original[:-2] + original[-2:][::-1], original + [original[-2]]):
            with self.subTest(names=[row["name"] for row in variant]), tempfile.TemporaryDirectory() as temp:
                board_path = Path(temp) / "board.json"
                board_path.write_text(json.dumps({**board, "work_lines": variant}), encoding="utf-8")
                output = io.StringIO()
                with patch.object(strict_line_progression_gate, "BOARD", board_path), contextlib.redirect_stdout(output):
                    result = strict_line_progression_gate.main()
                report = json.loads(output.getvalue())
                self.assertEqual(result, 1)
                self.assertFalse(report["ok"])
                self.assertFalse(report["laptop_before_ch2"])
                self.assertIn("parent line sequence drift", report["failures"])
                self.assertIn("laptop line is missing, duplicated, or not before CH2", report["failures"])
                self.assertFalse(report["line_2_active"])

    def test_golu_and_future_instagram_are_preserved_not_activated(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertEqual(contract["ch2_preservation"]["golu_identity_voice_id"], "voice-05")
        self.assertFalse(contract["ch2_preservation"]["golu_exact_take_locked"])
        self.assertFalse(contract["ch2_preservation"]["automatic_voice_selection"])
        instagram = contract["future_intake"]["instagram"]
        self.assertEqual(instagram["state"], "RESERVED_PENDING_OWNER_CONCEPT")
        self.assertFalse(instagram["active_work_line"])
        self.assertFalse(instagram["automatic_action_allowed"])
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))


if __name__ == "__main__":
    unittest.main()
