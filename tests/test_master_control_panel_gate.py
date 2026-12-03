from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.master_control_panel_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_FILES = (
    "config/master-control-panel.json",
    "config/pillar-brand-signature-contract.json",
    "config/one-roof-extension-hooks.json",
    "config/supreme-v1-architecture-map.json",
    "config/channel-kit-registry.json",
    "config/pillar-security-contract.json",
    "config/ch1-control-contract.json",
    "config/toonbaazi-channel-lock.json",
    "config/facebook-content-strategy.json",
    "config/instagram-persona-strategy.json",
    "config/ch3-content-direction.json",
    "config/canon-continuity-registry.json",
    "channel-kits/ch2/kit.json",
    "channel-kits/facebook/kit.json",
    "channel-kits/instagram/kit.json",
    "channel-kits/ch3/kit.json",
    "scripts/ch1_workflow_status.py",
    "scripts/channel_kit_operations_gate.py",
    "scripts/pillar_control_plane_report.py",
    "scripts/pillar_owner_approval.py",
    ".github/workflows/non-ch1-channel-kit-operations.yml",
)


class MasterControlPanelGateTests(unittest.TestCase):
    def _fixture(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        for relative in FIXTURE_FILES:
            source = ROOT / relative
            destination = root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        return temp, root

    def test_repository_panel_is_structurally_valid_but_not_deployed(self):
        panel = json.loads((ROOT / "config/master-control-panel.json").read_text(encoding="utf-8"))
        facebook = next(row for row in panel["units"] if row["id"] == "FACEBOOK")
        self.assertEqual(facebook["lane"], "FACEBOOK_OWNED_PRODUCTION_TEAM_CH2_RELEASE_GATED_PREPARATION_ONLY")
        report = evaluate(ROOT)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["state"], "CONTRACTS_VALID_NOT_DEPLOYED")
        self.assertEqual(report["unit_ids"], ["CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING"])
        self.assertEqual(report["vault_state"], "REFERENCE_NAMES_ONLY_MANAGED_VAULTS_NOT_PROVISIONED")
        self.assertEqual(report["signature_state"], "PER_UNIT_RULES_PRESENT_ASSETS_NOT_SELECTED")
        self.assertEqual(report["extension_state"], "DECLARATIVE_HOOKS_ONLY_NO_PLUGINS_ENABLED")
        self.assertFalse(report["publishing_enabled"])
        self.assertFalse(report["trading_unlocked"])
        self.assertFalse(report["live_24_7_verified"])
        self.assertFalse(report["secrets_read_or_written"])
        self.assertEqual(report["external_network_calls"], 0)

    def test_source_mixing_is_rejected(self):
        temp, root = self._fixture()
        with temp:
            panel_path = root / "config/master-control-panel.json"
            panel = json.loads(panel_path.read_text(encoding="utf-8"))
            facebook = next(row for row in panel["units"] if row["id"] == "FACEBOOK")
            facebook["source_allowlist"] = ["CH3"]
            panel_path.write_text(json.dumps(panel), encoding="utf-8")
            report = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("FACEBOOK source allowlist" in item for item in report["failures"]))

    def test_signature_assets_cannot_be_fabricated_or_shared(self):
        temp, root = self._fixture()
        with temp:
            path = root / "config/pillar-brand-signature-contract.json"
            contract = json.loads(path.read_text(encoding="utf-8"))
            facebook = next(row for row in contract["profiles"] if row["id"] == "FACEBOOK")
            facebook["watermark_asset_ref"] = "channel-kits/ch2/logo.png"
            path.write_text(json.dumps(contract), encoding="utf-8")
            report = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("FACEBOOK visual-signature profile" in item for item in report["failures"]))
        self.assertNotIn("channel-kits/ch2/logo.png", json.dumps(report))

    def test_shared_secrets_or_plugin_activation_fail_closed(self):
        temp, root = self._fixture()
        with temp:
            path = root / "config/pillar-security-contract.json"
            security = json.loads(path.read_text(encoding="utf-8"))
            security["pillar_vaults"]["pillars"]["INSTAGRAM"]["secret_reference_names"][0] = "CH2_YOUTUBE_REFRESH_TOKEN_REF"
            path.write_text(json.dumps(security), encoding="utf-8")
            report = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("INSTAGRAM vault references" in item or "must not share credential" in item for item in report["failures"]))
        self.assertNotIn("CH2_YOUTUBE_REFRESH_TOKEN_REF", json.dumps(report))

        temp, root = self._fixture()
        with temp:
            path = root / "config/one-roof-extension-hooks.json"
            contract = json.loads(path.read_text(encoding="utf-8"))
            contract["registration"]["dynamic_imports_enabled"] = True
            path.write_text(json.dumps(contract), encoding="utf-8")
            report = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("extension registration" in item for item in report["failures"]))

    def test_missing_or_symlinked_panel_contract_is_unknown_not_ready(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        try:
            self.assertFalse(evaluate(root)["ok"])
            source = ROOT / "config/master-control-panel.json"
            target = root / "outside.json"
            shutil.copyfile(source, target)
            panel = root / "config/master-control-panel.json"
            panel.parent.mkdir(parents=True)
            panel.symlink_to(target)
            report = evaluate(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["state"], "MASTER_CONTROL_PANEL_INVALID")
        finally:
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
