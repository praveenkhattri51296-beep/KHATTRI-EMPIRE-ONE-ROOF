import hashlib
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
CENTER=ROOT/"owner-control-center"
BUILD=CENTER/"build_package.py"
OUT=CENTER/"Owner-Secure-Control-Center-v1.9.zip"

class OwnerControlCenterTests(unittest.TestCase):
    def test_launcher_is_isolated_fail_closed_and_honest(self):
        script=(CENTER/"control-center.ps1").read_text(encoding="utf-8")
        guide=(CENTER/"README.md").read_text(encoding="utf-8")
        self.assertIn("INSTALL V9 + SECURITY GUARDIAN",script)
        self.assertIn("UnfortunatelyHumanReadOnlyVerifierV9",script)
        self.assertIn("OwnerSecurityGuardianV4",script)
        self.assertIn("OwnerSecureVaultV2Backup",script)
        self.assertIn("OwnerSecureControlCenterV19-",script)
        self.assertIn("[Guid]::NewGuid()",script)
        self.assertIn("@($env:LOCALAPPDATA,$env:TEMP)",script)
        self.assertIn("Remove-Staging $p",script)
        self.assertIn("Existing Vault V2 was not changed",script)
        self.assertIn("Google consent is the only unavoidable owner action",guide)
        self.assertIn("Never fail",guide)
        self.assertIn("current-user",guide)
        self.assertNotIn("permanent fix",(script+guide).lower())
        self.assertNotIn("client_secret",script.lower())
        self.assertNotIn("refresh_token",script.lower())

    def test_primary_flow_runs_v9_then_guardian_not_vault(self):
        script=(CENTER/"control-center.ps1").read_text(encoding="utf-8")
        flow=script[script.index("$runAll.Add_Click"):]
        self.assertIn("Join-Path $p.UH 'START-HERE.cmd'",flow)
        self.assertIn("Join-Path $p.Guardian 'START-HERE.cmd'",flow)
        self.assertNotIn("Join-Path $p.Vault 'START-HERE.cmd'",flow)

    def test_deterministic_package_embeds_required_archives(self):
        first=subprocess.run([sys.executable,str(BUILD)],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(first.returncode,0,first.stderr)
        digest=hashlib.sha256(OUT.read_bytes()).hexdigest()
        second=subprocess.run([sys.executable,str(BUILD)],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(second.returncode,0,second.stderr)
        self.assertEqual(hashlib.sha256(OUT.read_bytes()).hexdigest(),digest)
        self.assertEqual((CENTER/"PACKAGE-SHA256.txt").read_text().split()[0],digest)
        with zipfile.ZipFile(OUT) as archive:names=archive.namelist()
        self.assertEqual(len(names),6)
        self.assertTrue(any(name.endswith("UnfortunatelyHuman-ReadOnly-Verifier-v9.zip") for name in names))
        self.assertTrue(any(name.endswith("Owner-Secure-Vault-v2.zip") for name in names))
        self.assertTrue(any(name.endswith("Owner-Guardian-v4.zip") for name in names))
        self.assertFalse(any("credential" in name.lower() or "token" in name.lower() for name in names))

if __name__=="__main__":unittest.main()
