import io
import unittest
import zipfile
from pathlib import Path

from scripts import legacy_package_verifier

ROOT=Path(__file__).resolve().parents[1]
CENTER=ROOT/"owner-control-center"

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
        self.assertLess(script.index("throw 'Owner Control Center source is on safety hold"),script.index("Add-Type"))
        self.assertNotIn("Remove-Item",script)
        self.assertIn("Automatic staging cleanup is disabled",script)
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

    def test_synthetic_package_embeds_required_fixture_archives(self):
        # These are fabricated bytes, not the historical protected package.
        spec=legacy_package_verifier.SPECS['owner-control-center']
        payload={}
        for path in spec['sources']:
            name=Path(path).name
            if name.endswith('.zip'):
                nested=io.BytesIO()
                with zipfile.ZipFile(nested,'w') as archive:
                    archive.writestr('SYNTHETIC.txt','fabricated fixture only')
                payload[name]=nested.getvalue()
            else:
                payload[name]=('synthetic fixture '+name).encode()
        result=legacy_package_verifier.build(spec,payload)
        self.assertEqual(result,legacy_package_verifier.build(spec,payload))
        with zipfile.ZipFile(io.BytesIO(result[0])) as archive:
            names=archive.namelist()
            for name in names:
                if name.endswith('.zip'):
                    with zipfile.ZipFile(io.BytesIO(archive.read(name))) as nested:
                        self.assertEqual(nested.namelist(),['SYNTHETIC.txt'])
        self.assertEqual(len(names),6)
        self.assertTrue(any(name.endswith("UnfortunatelyHuman-ReadOnly-Verifier-v9.zip") for name in names))
        self.assertTrue(any(name.endswith("Owner-Secure-Vault-v2.zip") for name in names))
        self.assertTrue(any(name.endswith("Owner-Guardian-v4.zip") for name in names))
        self.assertFalse(any("credential" in name.lower() or "token" in name.lower() for name in names))

if __name__=="__main__":unittest.main()
