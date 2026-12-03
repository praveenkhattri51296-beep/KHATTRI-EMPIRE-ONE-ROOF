from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.ch2_publish_authority_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]


class CH2PublishAuthorityGateTests(unittest.TestCase):
    def test_blocked_upstream_control_is_reported_without_publish_authority(self):
        control = {
            "version": 1,
            "overall": "BLOCKED",
            "boundaries": {
                "youtube_write_authorized": False,
                "flips_external_publish_authorized": False,
                "credentials_or_tokens_included": False,
            },
        }
        with patch(
            "scripts.ch2_publish_authority_gate.evaluate_control",
            return_value=(control, ["synthetic local hold"]),
        ):
            report = evaluate(ROOT)

        self.assertFalse(report["ok"])
        self.assertEqual(report["state"], "CONTRACT_INVALID")
        self.assertEqual(report["failures"], ["synthetic local hold"])
        self.assertFalse(report["publisher_configured"])
        self.assertFalse(report["publish_authorized"])
        self.assertFalse(report["publish_attempted"])
        self.assertFalse(report["publishing_performed"])
        self.assertFalse(report["platform_publish_receipt_read"])
        self.assertEqual(report["external_network_calls"], 0)
        self.assertFalse(report["owner_credentials_read"])

    def test_current_gate_never_claims_a_platform_publish_receipt(self):
        report = evaluate(ROOT)

        self.assertIn(report["state"], {"PUBLISH_DISABLED_NO_ADAPTER", "CONTRACT_INVALID"})
        self.assertFalse(report["publisher_configured"])
        self.assertFalse(report["publish_authorized"])
        self.assertFalse(report["publish_attempted"])
        self.assertFalse(report["publishing_performed"])
        self.assertEqual(report["platform_publish_receipt_state"], "NOT_OBSERVED")
        self.assertFalse(report["platform_publish_receipt_read"])
        self.assertFalse(report["preflight_success_is_platform_receipt"])
        self.assertEqual(report["external_network_calls"], 0)
        self.assertFalse(report["owner_credentials_read"])


if __name__ == "__main__":
    unittest.main()
