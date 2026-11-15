import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_cli_never_prints_secret_and_preserves_inputs(self):
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        os.chmod(pass_file, 0o600)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "init", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        secret_file = self.base / "oauth.json"
        literal = "do-not-print-this-token"
        secret_file.write_text(json.dumps({"refresh_token": literal}))
        os.chmod(secret_file, 0o600)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "put", "--vault", str(self.vault),
             "--passphrase-file", str(pass_file), "--secret-file", str(secret_file),
             "--name", "youtube.ch1.oauth"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn(literal, run.stdout + run.stderr)
        self.assertTrue(secret_file.exists())
        self.assertTrue(pass_file.exists())

    def test_consume_inputs_is_blocked_before_any_changes(self):
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        pass_file.chmod(0o600)
        alias = self.base / "hardlink.txt"
        os.link(pass_file, alias)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "init", "--vault", str(self.vault),
             "--passphrase-file", str(alias), "--consume-inputs"],
            cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertIn("automatic input destruction is disabled", run.stderr)
        self.assertNotIn(self.passphrase.decode(), run.stdout + run.stderr)
        self.assertEqual(pass_file.read_bytes(), self.passphrase)
        self.assertEqual(alias.read_bytes(), self.passphrase)
        self.assertFalse(self.vault.exists())
        with self.assertRaises(VaultError):
            shred_input(alias)
        self.assertEqual(pass_file.read_bytes(), self.passphrase)
        self.assertEqual(alias.read_bytes(), self.passphrase)

    def test_cli_does_not_resolve_away_symlink_before_check(self):
        pass_file = self.base / "pass.txt"
        pass_file.write_bytes(self.passphrase)
        pass_file.chmod(0o600)
        link = self.base / "pass-link.txt"
        link.symlink_to(pass_file)
        run = subprocess.run(
            [sys.executable, "scripts/vault_control.py", "init", "--vault", str(self.vault),
             "--passphrase-file", str(link)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertFalse(self.vault.exists())
        self.assertEqual(pass_file.read_bytes(), self.passphrase)
        self.assertNotIn(self.passphrase.decode(), run.stdout + run.stderr)

    def test_private_read_detects_change_during_read(self):
        source = self.base / "secret.txt"
        source.write_bytes(b"synthetic-only")
        source.chmod(0o600)
        actual_read = os.read
        changed = False
        def change_after_read(fd, size):
            nonlocal changed
            chunk = actual_read(fd, size)
            if chunk and not changed:
                changed = True
                before = source.stat()
                source.write_bytes(b"synthetic-new!")
                os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
            return chunk
        with patch("autopilot.secret_vault.os.read", side_effect=change_after_read):
            with self.assertRaises(VaultError):
                read_private_file(source)
        self.assertTrue(changed)

    def test_private_read_rejects_oversized_file_before_reading(self):
        source = self.base / "secret.txt"
        source.write_bytes(b"synthetic-only")
        source.chmod(0o600)
        with patch("autopilot.secret_vault.os.read") as reader:
            with self.assertRaises(VaultError):
                read_private_file(source, max_bytes=3)
            reader.assert_not_called()

    def test_private_read_rejects_hardlinks_and_symlinked_parent(self):
        source = self.base / "secret.txt"
        source.write_bytes(b"synthetic-only")
        source.chmod(0o600)
        hardlink = self.base / "hardlink.txt"
        os.link(source, hardlink)
        with self.assertRaises(VaultError):
            read_private_file(hardlink)
        hardlink.unlink()
        directory_link = self.base / "linked-directory"
        directory_link.symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(VaultError):
            read_private_file(directory_link / source.name)
        self.assertEqual(source.read_bytes(), b"synthetic-only")


if __name__ == "__main__":
    unittest.main()
