import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "personal-vault" / "vault.js"
BUILD = ROOT / "personal-vault" / "build_package.py"


class PersonalVaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        check = subprocess.run(["node", "--check", str(TOOL)], capture_output=True, text=True)
        if check.returncode:
            raise RuntimeError(check.stderr)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.source = self.base / "Personal Source"
        (self.source / "IDs").mkdir(parents=True)
        (self.source / "notes.txt").write_text("private test notes\n", encoding="utf-8")
        (self.source / "IDs" / "नाम.txt").write_bytes(b"test identity bytes\x00\xff")
        (self.source / "empty.bin").write_bytes(b"")
        self.passphrase = self.base / "passphrase.txt"
        self.passphrase.write_text("new offline test passphrase 2026", encoding="utf-8")
        os.chmod(self.passphrase, 0o600)
        self.vault = self.base / "backup.pvault"

    def tearDown(self):
        self.temp.cleanup()

    def run_tool(self, *args):
        return subprocess.run(
            ["node", str(TOOL), *map(str, args), "--passphrase-file", str(self.passphrase)],
            cwd=ROOT, capture_output=True, text=True, timeout=120,
        )

    def create(self):
        result = self.run_tool("create", "--source", self.source, "--output", self.vault)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_round_trip_verify_and_no_plaintext_metadata(self):
        created = self.create()
        self.assertTrue(self.vault.is_file())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.vault.stat().st_mode), 0o600)
        raw = self.vault.read_bytes()
        self.assertNotIn(b"private test notes", raw)
        self.assertNotIn(b"notes.txt", raw)
        self.assertNotIn("नाम.txt".encode(), raw)
        self.assertFalse("notes.txt" in created.stdout)

        verified = self.run_tool("verify", "--vault", self.vault)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        report = json.loads(verified.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["files"], 3)
        self.assertFalse(report["secret_values_exposed"])

        restored = self.base / "restored"
        result = self.run_tool("extract", "--vault", self.vault, "--destination", restored)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((restored / "notes.txt").read_text(), "private test notes\n")
        self.assertEqual((restored / "IDs" / "नाम.txt").read_bytes(), b"test identity bytes\x00\xff")
        self.assertEqual((restored / "empty.bin").read_bytes(), b"")

    def test_wrong_passphrase_and_tamper_fail_closed(self):
        self.create()
        wrong = self.base / "wrong.txt"
        wrong.write_text("different offline passphrase 2026")
        os.chmod(wrong, 0o600)
        result = subprocess.run(
            ["node", str(TOOL), "verify", "--vault", str(self.vault), "--passphrase-file", str(wrong)],
            cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("notes.txt", result.stdout + result.stderr)
        self.assertIn("secret_values_exposed", result.stderr)

        data = bytearray(self.vault.read_bytes())
        data[60] ^= 0x01
        self.vault.write_bytes(data)
        os.chmod(self.vault, 0o600)
        destination = self.base / "must-not-exist"
        result = self.run_tool("extract", "--vault", self.vault, "--destination", destination)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(destination.exists())

    def test_refuses_symlink_overwrite_and_output_inside_source(self):
        link = self.source / "escape-link"
        try:
            link.symlink_to(self.base / "elsewhere")
        except OSError:
            self.skipTest("symlinks unavailable")
        result = self.run_tool("create", "--source", self.source, "--output", self.vault)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.vault.exists())
        link.unlink()

        result = self.run_tool("create", "--source", self.source,
                               "--output", self.source / "unsafe.pvault")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.source / "unsafe.pvault").exists())

        self.create()
        before = hashlib.sha256(self.vault.read_bytes()).hexdigest()
        result = self.run_tool("create", "--source", self.source, "--output", self.vault)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(hashlib.sha256(self.vault.read_bytes()).hexdigest(), before)

    def test_inspect_does_not_unlock_or_reveal_names(self):
        self.create()
        result = subprocess.run(["node", str(TOOL), "inspect", "--vault", str(self.vault)],
                                cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('"filenames_locked": true', result.stdout)
        self.assertNotIn("notes.txt", result.stdout + result.stderr)

    def test_private_stdin_protocol_supports_gui_without_command_line_secret(self):
        vault = self.base / "stdin-created.pvault"
        payload = json.dumps({
            "passphrase": "new offline stdin passphrase 2026",
            "confirmation": "new offline stdin passphrase 2026",
        })
        command = [
            "node", str(TOOL), "create", "--source", str(self.source),
            "--output", str(vault), "--passphrase-stdin",
        ]
        created = subprocess.run(command, cwd=ROOT, input=payload, capture_output=True, text=True, timeout=120)
        self.assertEqual(created.returncode, 0, created.stderr)
        self.assertNotIn("stdin passphrase", created.stdout + created.stderr)
        verified = subprocess.run(
            ["node", str(TOOL), "verify", "--vault", str(vault), "--passphrase-stdin"],
            cwd=ROOT, input=payload, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertNotIn("stdin passphrase", verified.stdout + verified.stderr)

    def test_windows_gui_automation_and_secret_free_deterministic_package(self):
        launcher = (ROOT / "personal-vault" / "START-HERE.cmd").read_text(encoding="utf-8")
        gui = (ROOT / "personal-vault" / "vault-gui.ps1").read_text(encoding="utf-8")
        auto = (ROOT / "personal-vault" / "auto-backup.ps1").read_text(encoding="utf-8")
        self.assertIn("where node.exe", launcher)
        self.assertIn("DisableDelayedExpansion", launcher)
        self.assertIn("CREATE + VERIFY + TEST RESTORE", gui)
        self.assertIn("UseSystemPasswordChar=$true", gui)
        self.assertIn("DataProtectionScope]::CurrentUser", gui)
        self.assertIn("OwnerSecureVaultV2Backup", gui)
        self.assertIn("-RunLevel Limited", gui)
        self.assertIn("RedirectStandardInput=$true", gui)
        self.assertIn("Remove-Item -LiteralPath $testDestination", gui)
        self.assertIn("secret_values_exposed=$false", auto)
        self.assertNotIn("Write-Host $Passphrase", gui + auto)
        self.assertIn("Passphrase (hidden)", TOOL.read_text(encoding="utf-8"))
        first = subprocess.run([sys.executable, str(BUILD)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        package = ROOT / "personal-vault" / "Owner-Secure-Vault-v2.zip"
        digest1 = hashlib.sha256(package.read_bytes()).hexdigest()
        second = subprocess.run([sys.executable, str(BUILD)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(hashlib.sha256(package.read_bytes()).hexdigest(), digest1)
        self.assertNotIn(b"new offline test passphrase", package.read_bytes())


if __name__ == "__main__":
    unittest.main()
