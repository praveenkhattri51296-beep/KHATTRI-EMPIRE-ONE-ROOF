import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

class RepositoryHygieneTests(unittest.TestCase):
    def test_retired_workspaces_and_scripts_cannot_return(self):
        retired=[
            "babloo-auto","JARVIS-PATCH",".github/workflows/jarvis-offline.yml",
            ".github/workflows/bootstrap.yml",".github/workflows/full.yml",
            ".github/workflows/publish.yml",".github/workflows/run.yml",".github/workflows/watchdog.yml",
            "scripts/cloud_autopilot.py","scripts/ecosystem_lock.py",
            "scripts/panel_vault.py","scripts/yt_upload.py",
            "docs/LEFT-TO-AUTOMATE.md","docs/UPDATE-LOG.md",
        ]
        self.assertEqual([path for path in retired if (ROOT/path).exists()],[])

    def test_only_current_generated_packages_are_tracked(self):
        allowed={
            "bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip",
            "owner-control-center/Owner-Secure-Control-Center-v1.7.zip",
            "owner-guardian/Owner-Guardian-v2.zip",
            "personal-vault/Owner-Secure-Vault-v2.zip",
            "channel1-dark-v3/branding/unfortunately-human-branding-pack.zip",
        }
        found={str(path.relative_to(ROOT)).replace("\\","/") for path in ROOT.rglob("*.zip")}
        self.assertEqual(found,allowed)

    def test_active_config_has_no_retired_channel_credentials(self):
        retired="bab"+"loo"
        env=json.loads((ROOT/"state/env-status.json").read_text(encoding="utf-8"))
        self.assertFalse(any(retired in key.lower() for key in env))
        config=(ROOT/"config/control-plane.json").read_text(encoding="utf-8").lower()
        self.assertNotIn(retired,config)

    def test_latest_package_manifests_match(self):
        pairs=[
            (ROOT/"bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip",ROOT/"bridge/ch1-verifier/PACKAGE-SHA256.txt"),
            (ROOT/"owner-guardian/Owner-Guardian-v2.zip",ROOT/"owner-guardian/PACKAGE-SHA256.txt"),
            (ROOT/"personal-vault/Owner-Secure-Vault-v2.zip",ROOT/"personal-vault/PACKAGE-SHA256.txt"),
        ]
        for package,manifest in pairs:
            self.assertTrue(package.is_file(),package)
            self.assertEqual(hashlib.sha256(package.read_bytes()).hexdigest(),manifest.read_text().split()[0],package)

    def test_no_generated_secret_or_transient_files_are_tracked(self):
        forbidden_suffixes=(".tmp",".bak",".log",".dpapi",".enc")
        bad=[]
        for path in ROOT.rglob("*"):
            if ".git" in path.parts or not path.is_file():continue
            if path.name.endswith(forbidden_suffixes) or path.name in {"credentials.json","tokens-main.json"}:bad.append(str(path.relative_to(ROOT)))
        self.assertEqual(bad,[])

    def test_github_actions_are_commit_pinned(self):
        action_pattern=re.compile(r"uses:\s*[^\s@]+@([^\s#]+)")
        for workflow in (ROOT/".github/workflows").glob("*.yml"):
            for ref in action_pattern.findall(workflow.read_text(encoding="utf-8")):
                self.assertRegex(ref,r"^[a-f0-9]{40}$",workflow)

    def test_hygiene_policy_protects_finance_and_requires_inventory(self):
        policy=(ROOT/"docs/REPOSITORY-HYGIENE.md").read_text(encoding="utf-8")
        self.assertIn("Money, trading, finance",policy)
        self.assertIn("read-only inventory first",policy)
        self.assertIn("recoverable trash",policy)
        self.assertIn("checksum, completeness and restore proof",policy)

if __name__=="__main__":unittest.main()
