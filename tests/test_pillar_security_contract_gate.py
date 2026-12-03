from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.pillar_security_contract_gate import CONTRACT_REL, evaluate

ROOT = Path(__file__).resolve().parents[1]


class PillarSecurityContractGateTests(unittest.TestCase):
    def _fixture(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        path = root / CONTRACT_REL
        path.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / CONTRACT_REL, path)
        return temp, root, path

    def test_repository_contract_reports_setup_required_without_claiming_readiness(self):
        report = evaluate(ROOT)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["state"], "LOCAL_SECURITY_PRIMITIVES_TESTED_SETUP_REQUIRED")
        self.assertEqual(report["managed_pillars"], ["CH2", "FACEBOOK", "INSTAGRAM", "CH3"])
        self.assertFalse(report["trust_roots_provisioned"])
        self.assertFalse(report["managed_vaults_provisioned"])
        self.assertFalse(report["platform_credentials_provisioned"])
        self.assertFalse(report["readiness_achieved"])
        self.assertFalse(report["ch1_scope_changed"])
        self.assertFalse(report["trading_unlocked"])
        self.assertFalse(report["secrets_read_or_written"])
        self.assertFalse(report["publishing_performed"])
        contract = json.loads((ROOT / CONTRACT_REL).read_text(encoding="utf-8"))
        self.assertTrue(contract["pillar_vaults"]["secret_reference_names_only"])
        self.assertEqual(
            contract["pillar_vaults"]["pillars"]["CH2"]["secret_reference_names"],
            [
                "CH2_YOUTUBE_OAUTH_CLIENT_ID_REF",
                "CH2_YOUTUBE_OAUTH_CLIENT_SECRET_REF",
                "CH2_YOUTUBE_REFRESH_TOKEN_REF",
                "CH2_YOUTUBE_CHANNEL_ID_REF",
            ],
        )
        self.assertFalse(any("TOKEN_VALUE" in item for row in contract["pillar_vaults"]["pillars"].values() for item in row["secret_reference_names"]))

    def test_owner_key_or_vault_provisioning_claims_fail(self):
        temp, root, path = self._fixture()
        with temp:
            contract = json.loads(path.read_text(encoding="utf-8"))
            contract["owner_approval"]["verifier_trust_roots"]["trust_root_per_pillar"]["CH2"] = {
                "state": "PROVISIONED",
                "fingerprint_sha256": "a" * 64,
            }
            contract["pillar_vaults"]["pillars"]["FACEBOOK"]["managed_vault"] = "DEPLOYED"
            contract["pillar_vaults"]["secret_reference_names_only"] = False
            contract["pillar_vaults"]["pillars"]["CH3"]["secret_reference_names"][0] = "not-a-reference-name"
            path.write_text(json.dumps(contract), encoding="utf-8")
            report = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("CH2 trust root" in failure for failure in report["failures"]))
        self.assertTrue(any("FACEBOOK managed vault" in failure for failure in report["failures"]))
        self.assertTrue(any("reference names only" in failure for failure in report["failures"]))
        self.assertTrue(any("CH3 managed vault placeholders" in failure for failure in report["failures"]))
        self.assertNotIn("not-a-reference-name", json.dumps(report))

    def test_boundary_changes_and_unknown_secret_bearing_fields_fail(self):
        temp, root, path = self._fixture()
        with temp:
            contract = json.loads(path.read_text(encoding="utf-8"))
            contract["scope"]["preserved_pillar_boundaries"]["INSTAGRAM"] = "REUSE_CH2"
            contract["owner_approval"]["private_key"] = "must-not-be-here"
            contract["truth"] = "must-not-be-here"
            path.write_text(json.dumps(contract), encoding="utf-8")
            report = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("protected/source boundary" in failure for failure in report["failures"]))
        self.assertTrue(any("owner-approval contract fields" in failure for failure in report["failures"]))
        self.assertTrue(any("truth statement" in failure for failure in report["failures"]))
        self.assertNotIn("must-not-be-here", json.dumps(report))

    def test_missing_or_symlinked_contract_fails_without_reading_outside_root(self):
        temp = tempfile.TemporaryDirectory()
        root = Path(temp.name)
        try:
            self.assertFalse(evaluate(root)["ok"])
            outside = root / "outside.json"
            shutil.copyfile(ROOT / CONTRACT_REL, outside)
            contract_path = root / CONTRACT_REL
            contract_path.parent.mkdir(parents=True)
            contract_path.symlink_to(outside)
            report = evaluate(root)
            self.assertFalse(report["ok"])
            self.assertIn("pillar security contract is missing, unsafe, or invalid", report["failures"])
        finally:
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
