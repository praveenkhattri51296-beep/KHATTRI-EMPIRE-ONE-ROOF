import json
import subprocess
import unittest
from pathlib import Path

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
