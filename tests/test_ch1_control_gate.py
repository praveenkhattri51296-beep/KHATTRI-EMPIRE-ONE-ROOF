import json
import shutil
import tempfile
import unittest
from datetime import datetime, timezone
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
        receipt_present=report["checks"]["owner_identity_receipt"]["present"]
        self.assertEqual(report["checks"]["portable_verifier_v10"]["state"],"OWNER_RUN_RECORDED_IN_RECEIPT" if receipt_present else "PACKAGE_READY_OWNER_RUN_PENDING")
        self.assertFalse(report["checks"]["portable_verifier_v10"]["installation_required"])
        self.assertTrue(report["checks"]["portable_verifier_v10"]["superseded_v9_policy_block_preserved"])
        from scripts.ch1_owner_receipt_gate import evaluate as evaluate_receipt
        receipt,receipt_failures=evaluate_receipt(ROOT)
        self.assertFalse(receipt_failures)
        verified=receipt["state"]=="VERIFIED_READ_ONLY_OWNER_CONTROL"
        self.assertEqual(report["checks"]["owner_identity_receipt"]["state"],"PASS" if verified else "PENDING")
        self.assertEqual(report["readonly_control_ready"],verified)
        self.assertFalse(report["activation_ready"])
        self.assertFalse(any(report["boundaries"].values()))

    def test_branding_manifest_drift_blocks_instead_of_passing_or_crashing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for directory in ("config", "channel1-dark-v3", "bridge"):
                shutil.copytree(ROOT/directory, root/directory)
            (root/"state").mkdir()
            shutil.copy2(ROOT/"state/laptop-installation-status.json", root/"state/laptop-installation-status.json")
            manifest=root/"channel1-dark-v3/branding/SHA256SUMS.txt"
            lines=manifest.read_text(encoding="utf-8").splitlines()
            variants={"empty":"", "missing":"\n".join(lines[:-1]),
                      "duplicate":"\n".join(lines+[lines[0]]),
                      "malformed":"\n".join(lines+["not-a-hash"]),
                      "unexpected_path":"\n".join(lines+["a"*64+"  ../../outside"])}
            for label,contents in variants.items():
                with self.subTest(label=label):
                    manifest.write_text(contents,encoding="utf-8")
                    report,failures=evaluate(root)
                    self.assertTrue(failures)
                    self.assertEqual(report["checks"]["branding_integrity"]["state"],"BLOCKED")
                    self.assertFalse(report["readonly_control_ready"])
                    self.assertFalse(report["activation_ready"])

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

    def test_valid_receipt_proves_only_readonly_control(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for directory in ("config", "channel1-dark-v3", "bridge"):
                shutil.copytree(ROOT/directory, root/directory)
            (root/"state").mkdir()
            shutil.copy2(ROOT/"state/laptop-installation-status.json", root/"state/laptop-installation-status.json")
            receipt={"schema":2,"observed_at":datetime.now(timezone.utc).isoformat(),
                     "handle":"@unfortunatelyhuman_","channel_id":"UCabcdefghijklmnopqrstuv",
                     "verified_scopes":["https://www.googleapis.com/auth/youtube.readonly"],
                     "exact_handle_verified":True,"exact_channel_id_pinned":True,
                     "youtube_readonly_scope_verified":True,"youtube_write_scope_absent":True,
                     "portable_verifier_v10_executed":True,"oauth_token_revoked":True,
                     "verifier_build_id":"ch1-portable-v10-stdlib-pkce-ephemeral-token",
                     "channel_identity_evidence_reference":"test-identity",
                     "execution_evidence_reference":"test-run"}
            (root/"state/ch1-owner-control-receipt.json").write_text(json.dumps(receipt))
            cp=root/"config/ch1-control-contract.json"; contract=json.loads(cp.read_text()); contract["expected_channel_id"]=receipt["channel_id"]; cp.write_text(json.dumps(contract))
            report,failures=evaluate(root)
        self.assertFalse(failures)
        self.assertEqual(report["overall"],"READ_ONLY_VERIFIED")
        self.assertTrue(report["readonly_control_ready"])
        self.assertTrue(report["checks"]["portable_verifier_v10"]["owner_run_verified"])
        self.assertFalse(report["activation_ready"])
        self.assertFalse(any(report["boundaries"].values()))

    def test_duplicate_contract_pin_blocks_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for directory in ("config", "channel1-dark-v3", "bridge"):
                shutil.copytree(ROOT/directory, root/directory)
            (root/"state").mkdir()
            shutil.copy2(ROOT/"state/laptop-installation-status.json", root/"state/laptop-installation-status.json")
            cp=root/"config/ch1-control-contract.json"
            text=cp.read_text(encoding="utf-8")
            cp.write_text(text.replace('"version": 1,','"version": 1, "expected_channel_id": "UCzyxwvutsrqponmlkjihgfe", "expected_channel_id": "UCabcdefghijklmnopqrstuv",'),encoding="utf-8")
            report,failures=evaluate(root)
        self.assertTrue(any("duplicate" in item for item in failures))
        self.assertEqual(report["overall"],"BLOCKED")
        self.assertFalse(report["readonly_control_ready"])
        self.assertFalse(report["activation_ready"])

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
