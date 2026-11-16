import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import legacy_package_verifier

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "personal-vault" / "vault.js"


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

    def run_extract_with_hook(self, destination, hook_source, **extra_env):
        hook = self.base / "synthetic-hook.cjs"
        hook.write_text(hook_source, encoding="utf-8")
        env = os.environ.copy()
        env.update({"NODE_OPTIONS": f"--require={hook}", **extra_env})
        return subprocess.run(
            ["node", str(TOOL), "extract", "--vault", str(self.vault), "--destination", str(destination),
             "--passphrase-file", str(self.passphrase)],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=120,
        )

    @unittest.skipUnless(sys.platform.startswith("linux"), "reproduces Linux directory-rename behavior")
    def test_destination_created_during_restore_is_not_replaced(self):
        self.create()
        destination = self.base / "raced-destination"
        inode_marker = self.base / "fixture-inode.txt"
        # Before the old final rename or the new mkdir, a cooperating fixture
        # creates an empty destination. Linux rename would replace that inode.
        hook = r"""
          const fs = require('fs'), p = require('path'), fsp = fs.promises;
          const dest = process.env.FIXTURE_DEST, marker = process.env.FIXTURE_MARKER;
          const mkdir = fsp.mkdir.bind(fsp), rename = fsp.rename.bind(fsp);
          let done = false;
          async function inject(target) {
            if (!done && p.resolve(String(target)) === p.resolve(dest)) {
              done = true;
              await mkdir(dest, {mode: 0o700});
              fs.writeFileSync(marker, String((await fsp.lstat(dest)).ino));
            }
          }
          fsp.mkdir = async (...args) => { await inject(args[0]); return mkdir(...args); };
          fsp.rename = async (...args) => { await inject(args[1]); return rename(...args); };
        """
        result = self.run_extract_with_hook(destination, hook, FIXTURE_DEST=str(destination),
                                            FIXTURE_MARKER=str(inode_marker))
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(inode_marker.exists())
        self.assertEqual(destination.stat().st_ino, int(inode_marker.read_text()))
        self.assertEqual(list(destination.iterdir()), [])
        self.assertIn("refusing merge or overwrite", result.stderr)
        self.assertTrue(self.vault.is_file())

    def test_existing_destination_is_never_merged_in_synthetic_fixture(self):
        self.create()
        destination = self.base / "occupied"
        destination.mkdir()
        (destination / "notes.txt").write_text("synthetic original", encoding="utf-8")
        result = self.run_tool("extract", "--vault", self.vault, "--destination", destination)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((destination / "notes.txt").read_text(), "synthetic original")
        self.assertEqual([p.name for p in destination.iterdir()], ["notes.txt"])

    def test_file_collision_during_publication_is_retained(self):
        self.create()
        destination = self.base / "partial-restore"
        victim = destination / "notes.txt"
        hook = r"""
          const fs = require('fs'), p = require('path'), fsp = fs.promises;
          const target = process.env.FIXTURE_TARGET, link = fsp.link.bind(fsp);
          let done = false;
          fsp.link = async (src, dst) => {
            if (!done && p.resolve(String(dst)) === p.resolve(target)) {
              done = true;
              fs.writeFileSync(dst, 'synthetic concurrent file', {flag:'wx'});
            }
            return link(src, dst);
          };
        """
        result = self.run_extract_with_hook(destination, hook, FIXTURE_TARGET=str(victim))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("destination and any remaining temporary files retained", result.stderr)
        self.assertEqual(victim.read_text(), "synthetic concurrent file")
        self.assertEqual((self.source / "notes.txt").read_text(), "private test notes\n")
        self.assertTrue(self.vault.is_file())

    def test_preexisting_temporary_name_is_not_deleted(self):
        self.create()
        destination = self.base / "temporary-name-collision"
        marker = self.base / "fixture-temp-path.txt"
        hook = r"""
          const fs = require('fs'), original = fs.createWriteStream.bind(fs);
          let done = false;
          fs.createWriteStream = (target, options) => {
            if (!done && String(target).includes('.partial-')) {
              done = true;
              fs.writeFileSync(target, 'synthetic preexisting temp', {flag:'wx'});
              fs.writeFileSync(process.env.FIXTURE_MARKER, String(target));
            }
            return original(target, options);
          };
        """
        result = self.run_extract_with_hook(destination, hook, FIXTURE_MARKER=str(marker))
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(marker.exists())
        preexisting = Path(marker.read_text())
        self.assertEqual(preexisting.read_text(), "synthetic preexisting temp")
        self.assertTrue(destination.is_dir())

    def test_unsupported_hardlink_does_not_fall_back_to_overwriting_rename(self):
        self.create()
        destination = self.base / "link-unsupported"
        hook = r"""
          const fsp = require('fs').promises;
          fsp.link = async () => { const error = new Error('fixture'); error.code = 'ENOTSUP'; throw error; };
        """
        result = self.run_extract_with_hook(destination, hook)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("destination and any remaining temporary files retained", result.stderr)
        self.assertTrue(destination.is_dir())
        self.assertFalse((destination / "notes.txt").exists())
        self.assertTrue(self.vault.is_file())

    @unittest.skipUnless(sys.platform.startswith("linux"), "concurrent local-filesystem fixture")
    def test_concurrent_restores_only_one_claims_destination(self):
        self.create()
        destination = self.base / "concurrent-restore"
        command = ["node", str(TOOL), "extract", "--vault", str(self.vault),
                   "--destination", str(destination), "--passphrase-file", str(self.passphrase)]
        processes = []
        results = []
        try:
            for _ in range(2):
                processes.append(subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                                                  stderr=subprocess.PIPE, text=True))
            for process in processes:
                stdout, stderr = process.communicate(timeout=120)
                results.append((process.returncode, stdout, stderr))
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        self.assertEqual(sum(code == 0 for code, _, _ in results), 1)
        self.assertEqual((destination / "notes.txt").read_text(), "private test notes\n")
        self.assertEqual((destination / "IDs" / "नाम.txt").read_bytes(), b"test identity bytes\x00\xff")
        self.assertTrue(self.vault.is_file())

    def test_windows_gui_source_and_synthetic_package(self):
        launcher = (ROOT / "personal-vault" / "START-HERE.cmd").read_text(encoding="utf-8")
        gui = (ROOT / "personal-vault" / "vault-gui.ps1").read_text(encoding="utf-8")
        auto = (ROOT / "personal-vault" / "auto-backup.ps1").read_text(encoding="utf-8")
        removal = (ROOT / "personal-vault" / "Remove-Automation.cmd").read_text(encoding="utf-8")
        self.assertIn("DisableDelayedExpansion", launcher)
        self.assertIn("safety hold", launcher.lower())
        self.assertIn("exit /b 2", launcher.lower())
        self.assertNotIn("powershell.exe", launcher.lower())
        self.assertLess(gui.index("exit 2"), gui.index("Add-Type"))
        self.assertLess(auto.index("exit 2"), auto.index("$stateRoot="))
        self.assertIn("safety hold", removal.lower())
        self.assertIn("exit /b 2", removal.lower())
        self.assertNotIn("Remove-Item", removal + gui + auto)
        # These legacy declarations are below the unconditional source hold.
        self.assertIn("CREATE + VERIFY + TEST RESTORE", gui)
        self.assertIn("UseSystemPasswordChar=$true", gui)
        self.assertIn("DataProtectionScope]::CurrentUser", gui)
        self.assertIn("OwnerSecureVaultV2Backup", gui)
        self.assertIn("-RunLevel Limited", gui)
        self.assertIn("RedirectStandardInput=$true", gui)
        self.assertIn("secret_values_exposed=$false", auto)
        self.assertNotIn("Write-Host $Passphrase", gui + auto)
        self.assertIn("Passphrase (hidden)", TOOL.read_text(encoding="utf-8"))
        # Reconstruct only fabricated inputs in memory. The historical vault
        # archive, its manifest, and any real secret remain on scope hold.
        spec = legacy_package_verifier.SPECS['owner-vault']
        payload = {Path(path).name: ('synthetic fixture ' + Path(path).name).encode() for path in spec['sources']}
        first = legacy_package_verifier.build(spec, payload)
        self.assertEqual(first, legacy_package_verifier.build(spec, payload))
        self.assertNotIn(b"new offline test passphrase", first[0])


if __name__ == "__main__":
    unittest.main()
