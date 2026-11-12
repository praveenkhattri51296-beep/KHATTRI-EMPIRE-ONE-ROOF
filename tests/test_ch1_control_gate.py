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
        self.assertEqual(report["checks"]["windows_installation"]["state"],"BLOCKED_BY_WINDOWS_POLICY")
        self.assertEqual(report["checks"]["owner_identity_receipt"]["state"],"PENDING")
        self.assertFalse(report["activation_ready"])
        self.assertFalse(any(report["boundaries"].values()))

    def test_private_or_incomplete_owner_receipt_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for relative in ("config/ch1-control-contract.json","channel1-dark-v3/branding/channel-branding.json",
                             "channel1-dark-v3/branding/SHA256SUMS.txt","bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip",
                             "bridge/ch1-verifier/PACKAGE-SHA256.txt","state/laptop-installation-status.json"):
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
