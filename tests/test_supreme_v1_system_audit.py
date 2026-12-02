from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import supreme_v1_system_audit as audit  # noqa: E402


class SupremeV1SystemAuditTests(unittest.TestCase):
    def _copy_inputs(self, target: Path) -> None:
        config = target / "config"
        config.mkdir(parents=True)
        for relative in (audit.MAP_REL, audit.AGENTS_REL, audit.CANON_REL):
            shutil.copyfile(ROOT / relative, config / relative.name)

    @staticmethod
    def _blocked_non_ch1(_root: Path) -> dict:
        return {
            "contracts_valid": True,
            "state": "BLOCKED_OPERATIONAL",
            "operationally_ready_channels": [],
            "channels": [],
            "external_network_calls": 0,
            "owner_credentials_read": False,
            "publishing_performed": False,
        }

    def test_repository_map_reports_scope_without_claiming_readiness(self):
        report = audit.evaluate(ROOT)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["state"], "TARGET_NOT_OPERATIONAL")
        self.assertFalse(report["readiness_achieved"])
        self.assertEqual(report["vision"]["entertainment_pillar_count"], 5)
        self.assertEqual(report["vision"]["trading_pillar_count"], 1)
        self.assertEqual(report["vision"]["security_layer_target"], 26)
        self.assertEqual(report["vision"]["security_layer_inventory_count"], 26)
        self.assertEqual(report["vision"]["agent_inventory"]["configured_name_total"], 34)
        self.assertEqual(
            [row["id"] for row in report["pillars"]],
            ["CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING"],
        )
        self.assertFalse(report["ch1_channel_files_read"])
        self.assertFalse(report["ch1_channel_files_written"])
        self.assertFalse(report["ch1_write_attempted"])
        self.assertFalse(report["owner_credentials_read"])
        self.assertEqual(report["external_network_calls"], 0)
        self.assertFalse(report["publishing_performed"])
        self.assertFalse(report["trading_executed"])
        conflict_ids = {row["pillar"] for row in report["canon_conflicts"]}
        self.assertEqual(conflict_ids, {"INSTAGRAM", "TRADING"})

    def test_successful_audit_does_not_mean_channels_are_ready(self):
        report = audit.evaluate(ROOT, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertTrue(report["ok"])
        self.assertFalse(report["readiness_achieved"])
        self.assertEqual(report["state"], "TARGET_NOT_OPERATIONAL")

    def test_wrong_layer_count_is_a_contract_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["security_layers"].pop()
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("L01-L26" in item for item in report["failures"]))

    def test_ch1_cannot_be_activated_by_a_map_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["pillars"][0]["repository_scope"] = "WRITABLE"
            document["pillars"][0]["publisher_enabled_by_this_map"] = True
            document["safety_boundary"]["ch1_write_scope"] = "ALLOW"
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("CH1" in item for item in report["failures"]))


if __name__ == "__main__":
    unittest.main()
