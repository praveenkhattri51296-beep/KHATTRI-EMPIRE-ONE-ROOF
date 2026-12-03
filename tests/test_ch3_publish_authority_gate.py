from __future__ import annotations

import unittest
from pathlib import Path

from scripts.ch3_publish_authority_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]


class CH3PublishAuthorityGateTests(unittest.TestCase):
    def test_ch3_publish_authority_stays_disabled_without_adapter_or_owner_binding(self):
        report = evaluate(ROOT)

        self.assertTrue(report["ok"], report)
        self.assertEqual(report["state"], "BLOCKED_PUBLISHER_OR_OWNER_BINDING_NOT_IMPLEMENTED")
        self.assertFalse(report["publisher_available"])
        self.assertFalse(report["owner_authorization_verified"])
        self.assertFalse(report["publishing_performed"])
        self.assertEqual(report["external_network_calls"], 0)


if __name__ == "__main__":
    unittest.main()
