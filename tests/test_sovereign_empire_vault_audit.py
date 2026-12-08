"""The vault audit must report what it actually read."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import sovereign_empire_vault_audit as v  # noqa: E402


class VaultAuditTests(unittest.TestCase):
    def test_audit_returns_a_dict(self):
        self.assertIsInstance(v.audit_all_vaults(ROOT), dict)

    def test_audit_is_reproducible(self):
        self.assertEqual(v.audit_all_vaults(ROOT), v.audit_all_vaults(ROOT))

    def test_it_reports_the_170_defence_layers(self):
        doc = v.audit_all_vaults(ROOT)
        self.assertEqual(doc["total_defense_layers"], 170)
        self.assertEqual(doc["pillar_count"], 6)
        self.assertTrue(doc["treasury_100_layers_ok"])

    def test_every_pillar_has_a_wired_enforcer(self):
        doc = v.audit_all_vaults(ROOT)
        self.assertTrue(doc["all_enforcers_wired"])
        for name, pillar in doc["pillars"].items():
            with self.subTest(pillar=name):
                self.assertTrue(pillar["enforcer"].endswith(".py"))

    def test_main_is_callable(self):
        self.assertTrue(callable(v.main))

    def test_root_is_the_repo(self):
        self.assertEqual(v.ROOT, ROOT)


if __name__ == "__main__":
    unittest.main()
