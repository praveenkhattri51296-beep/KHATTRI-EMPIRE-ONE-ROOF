import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.ch1_control_gate import evaluate

ROOT=Path(__file__).resolve().parents[1]


class Ch1ControlGateTests(unittest.TestCase):
    def test_current_package_and_branding_pass_but_owner_control_stays_unverified(self):
        report,failures=evaluate(ROOT)
        self.assertFalse(failures)
        self.assertEqual(report["checks"]["handle_config"]["state"],"PASS")
        self.assertEqual(report["checks"]["branding_integrity"]["state"],"PASS")
        self.assertEqual(report["checks"]["verifier_package_integrity"]["state"],"PASS")
        self.assertEqual(report["checks"]["policy_diagnostic_package"]["state"],"PASS")
        self.assertEqual(report["checks"]["policy_diagnostic_owner_result"]["state"],"PENDING")
        self.assertFalse(report["checks"]["policy_diagnostic_owner_result"]["proves_channel_control"])
        self.assertEqual(report["checks"]["portable_verifier_v10"]["state"],"PACKAGE_READY_OWNER_RUN_PENDING")
        self.assertFalse(report["checks"]["portable_verifier_v10"]["installation_required"])
        self.assertTrue(report["checks"]["portable_verifier_v10"]["superseded_v9_policy_block_preserved"])
        self.assertEqual(report["checks"]["owner_identity_receipt"]["state"],"PENDING")
        self.assertFalse(report["activation_ready"])
        self.assertFalse(any(report["boundaries"].values()))

    def test_policy_diagnostic_result_is_strict_and_never_proves_channel_control(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            shutil.copytree(ROOT/"config",root/"config")
            shutil.copytree(ROOT/"channel1-dark-v3",root/"channel1-dark-v3")
            shutil.copytree(ROOT/"bridge",root/"bridge")
            (root/"state").mkdir()
            shutil.copy2(ROOT/"state/laptop-installation-status.json",root/"state/laptop-installation-status.json")
            result={
                "schema":1,"observed_at":"2026-11-13T00:00:00Z","cmd_diagnostic_launched":True,
                "powershell_present":True,"machine_powershell_policy":"NOT_SET_OR_NOT_VISIBLE",
                "user_powershell_policy":"SET_AND_VISIBLE","applocker_service_query":"AVAILABLE",
                "wdac_policy_file":"NOT_OBSERVED",
                "owner_statement":"I ran Policy Diagnostic V1 once without Administrator mode or security changes.",
            }
            (root/"state/ch1-policy-diagnostic-result.json").write_text(json.dumps(result),encoding="utf-8")
            report,failures=evaluate(root)
            self.assertFalse(failures)
            self.assertEqual(report["checks"]["policy_diagnostic_owner_result"]["state"],"PASS")
            self.assertFalse(report["checks"]["policy_diagnostic_owner_result"]["proves_channel_control"])
            self.assertFalse(report["activation_ready"])
            result["username"]="private"
            (root/"state/ch1-policy-diagnostic-result.json").write_text(json.dumps(result),encoding="utf-8")
            report,failures=evaluate(root)
            self.assertTrue(failures)
            self.assertEqual(report["checks"]["policy_diagnostic_owner_result"]["state"],"BLOCKED")

    def test_private_or_incomplete_owner_receipt_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for relative in ("config/ch1-control-contract.json","channel1-dark-v3/branding/channel-branding.json",
                             "channel1-dark-v3/branding/SHA256SUMS.txt","bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip",
                             "bridge/ch1-verifier-v10/PACKAGE-SHA256.txt",
                             "bridge/ch1-policy-diagnostic/UnfortunatelyHuman-Policy-Diagnostic-v1.zip",
                             "bridge/ch1-policy-diagnostic/PACKAGE-SHA256.txt","state/laptop-installation-status.json"):
                target=root/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/relative,target)
            for name in ("unfortunately-human-profile-800.png","unfortunately-human-banner-youtube-2560x1440.png","unfortunately-human-branding-pack.zip"):
                shutil.copy2(ROOT/"channel1-dark-v3/branding"/name,root/"channel1-dark-v3/branding"/name)
            (root/"state/ch1-owner-control-receipt.json").write_text(json.dumps({
                "schema":1,"handle":"@unfortunatelyhuman_","exact_handle_verified":True,"token":"forbidden"
            }),encoding="utf-8")
            report,failures=evaluate(root)
        self.assertTrue(failures)
        self.assertEqual(report["overall"],"BLOCKED")
        self.assertFalse(report["activation_ready"])


if __name__=="__main__":unittest.main()
