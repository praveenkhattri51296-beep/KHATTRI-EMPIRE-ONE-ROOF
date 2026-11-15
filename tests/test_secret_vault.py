import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from autopilot.secret_vault import VaultError, get, initialize, list_entries, put, read_private_file, shred_input

ROOT = Path(__file__).resolve().parents[1]


class SecretVaultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.vault = self.base / ".secure" / "vault.enc"
        self.passphrase = b"correct horse battery staple 2026"

    def tearDown(self):
        self.temp.cleanup()

    def test_round_trip_permissions_and_no_plaintext(self):
        initialize(self.vault, self.passphrase)
        secret = b'{"refresh_token":"highly-sensitive-test-value"}'
        put(self.vault, self.passphrase, "youtube.ch1.oauth", secret)
        self.assertEqual(get(self.vault, self.passphrase, "youtube.ch1.oauth"), secret)
        self.assertEqual(list_entries(self.vault, self.passphrase), ["youtube.ch1.oauth"])
        self.assertEqual(stat.S_IMODE(self.vault.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.vault.parent.stat().st_mode), 0o700)
        self.assertNotIn(b"highly-sensitive-test-value", self.vault.read_bytes())

    def test_wrong_passphrase_and_tamper_fail_closed(self):
        initialize(self.vault, self.passphrase)
        with self.assertRaises(VaultError):
            list_entries(self.vault, b"wrong passphrase long enough")
        doc = json.loads(self.vault.read_text())
        doc["ciphertext"] = doc["ciphertext"][:-4] + "AAAA"
        self.vault.write_text(json.dumps(doc))
        os.chmod(self.vault, 0o600)
        with self.assertRaises(VaultError):
            list_entries(self.vault, self.passphrase)

    def test_rejects_public_or_symlinked_input(self):
        source = self.base / "pass.txt"
        source.write_text("long enough private passphrase")
        os.chmod(source, 0o644)
        with self.assertRaises(VaultError):
            read_private_file(source)
        os.chmod(source, 0o600)
        link = self.base / "link.txt"
        link.symlink_to(source)
        with self.assertRaises(VaultError):
            read_private_file(link)

    def test_github_workflows_do_not_publish_or_persist_production_secrets(self):
        workflows=list((ROOT / ".github/workflows").glob("*.yml"))
        self.assertTrue(workflows)
        for path in workflows:
            text=path.read_text()
            self.assertNotIn("Publish due approved items",text,path)
            self.assertNotIn("contents: write",text,path)
            self.assertNotIn("git push",text,path)
            self.assertIn("persist-credentials: false",text,path)
        envcheck=(ROOT / ".github/workflows/envcheck.yml").read_text()
        self.assertIn("YT_TOKENS_MAIN:",envcheck)
        self.assertIn("No value was written, committed, uploaded, or echoed.",envcheck)

    def test_cli_refuses_consumption_before_mutation_without_printing_secret(self):
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "init", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        vault_before = self.vault.read_bytes()
        secret_file = self.base / "oauth.json"
        literal = "do-not-print-this-token"
        secret_contents = json.dumps({"refresh_token": literal})
        secret_file.write_text(secret_contents)
        os.chmod(secret_file, 0o600)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "put", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file), "--secret-file", str(secret_file),
             "--name", "youtube.ch1.oauth", "--consume-inputs"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertNotIn(literal, run.stdout + run.stderr)
        self.assertEqual(secret_file.read_text(), secret_contents)
        self.assertEqual(pass_file.read_bytes(), self.passphrase)
        self.assertEqual(self.vault.read_bytes(), vault_before)

    def test_direct_shred_refuses_hardlink_without_touching_either_name(self):
        source = self.base / "source.txt"
        alias = self.base / "hardlink.txt"
        source.write_bytes(b"synthetic data")
        try:
            os.link(source, alias)
        except (OSError, NotImplementedError):
            self.skipTest("hardlinks unavailable")
        with self.assertRaises(VaultError):
            shred_input(alias)
        self.assertEqual(source.read_bytes(), b"synthetic data")
        self.assertEqual(alias.read_bytes(), b"synthetic data")

    def test_cli_rejects_symlinked_passphrase(self):
        source = self.base / "pass.txt"
        source.write_bytes(self.passphrase)
        os.chmod(source, 0o600)
        link = self.base / "pass-link.txt"
        try:
            link.symlink_to(source)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "status", "--vault", str(self.vault),
             "--passphrase-file", str(link)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assertIn("non-symlink", run.stderr)


if __name__ == "__main__":
    unittest.main()
