"""Contract tests for the CH2 control gate.

The gate must never report itself ready while the owner-only publish flag is
off, and it must never flip that flag itself.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch2_control_gate as gate  # noqa: E402


class ControlGateContractTests(unittest.TestCase):
    def setUp(self):
        self.report, self.failures = gate.evaluate()

    def test_report_shape(self):
        self.assertIsInstance(self.report, dict)
        self.assertIsInstance(self.failures, list)
        for key in ("version", "channel", "overall", "readonly_control_ready", "checks"):
            self.assertIn(key, self.report)

    def test_checks_have_a_state(self):
        checks = self.report["checks"]
        self.assertTrue(checks)
        for name, row in checks.items():
            self.assertIn(row.get("state"), ("PASS", "BLOCKED", "PENDING"), name)

    def test_channel_identity_is_locked(self):
        self.assertEqual(self.report["checks"]["channel_identity"]["state"], "PASS")
        self.assertIs(self.report["checks"]["channel_identity"]["identity_locked"], True)

    def test_overall_matches_readonly_control_ready(self):
        ready = self.report["readonly_control_ready"]
        self.assertIs(ready, not self.failures)
        self.assertEqual(self.report["overall"], "BLOCKED" if self.failures else "READY")

    def test_owner_flag_is_never_written(self):
        before = (ROOT / "config" / "toonbaazi-channel-lock.json").read_bytes()
        gate.evaluate()
        after = (ROOT / "config" / "toonbaazi-channel-lock.json").read_bytes()
        self.assertEqual(before, after, "the gate must never mutate the owner flag")

    def test_owner_flag_stays_a_boolean(self):
        lock = json.loads((ROOT / "config" / "toonbaazi-channel-lock.json").read_text("utf-8"))
        self.assertIsInstance(lock.get("external_publish_authorized"), bool)


if __name__ == "__main__":
    unittest.main()
