import hashlib
import json
import subprocess
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "owner-safe-archive"
ARCHIVE = HERE / "Owner-Safe-Archive-v1.zip"


class OwnerSafeArchiveTests(unittest.TestCase):
    def test_archive_preserves_three_separate_packages_without_launcher(self):
        with zipfile.ZipFile(ARCHIVE) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), 5)
            self.assertTrue(any(name.endswith("/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip") for name in names))
            self.assertTrue(any(name.endswith("/Owner-Guardian-v4.zip") for name in names))
            self.assertTrue(any(name.endswith("/Owner-Secure-Vault-v2.zip") for name in names))
            self.assertFalse(any(name.lower().endswith((".cmd", ".ps1", ".exe", ".bat")) for name in names))
            manifest_name = next(name for name in names if name.endswith("/ARCHIVE-MANIFEST-SHA256.json"))
            manifest = json.loads(archive.read(manifest_name))
        self.assertEqual(manifest["archive_type"], "storage_only_no_launcher")
        self.assertTrue(manifest["packages_remain_separate"])
        self.assertFalse(manifest["contains_secrets"])

    def test_manifest_binds_exact_sources_and_build_is_deterministic(self):
        manifest = json.loads((HERE / "ARCHIVE-MANIFEST-SHA256.json").read_text(encoding="utf-8"))
        source_paths = {
            "UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip": ROOT / "bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip",
            "Owner-Guardian-v4.zip": ROOT / "owner-guardian/Owner-Guardian-v4.zip",
            "Owner-Secure-Vault-v2.zip": ROOT / "personal-vault/Owner-Secure-Vault-v2.zip",
            "README.md": HERE / "README.md",
        }
        for name, path in source_paths.items():
            data = path.read_bytes()
            self.assertEqual(manifest["files"][name]["bytes"], len(data))
            self.assertEqual(manifest["files"][name]["sha256"], hashlib.sha256(data).hexdigest())
        before = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
        result = subprocess.run(["python3", str(HERE / "build_archive.py")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(), before)
        self.assertEqual((HERE / "PACKAGE-SHA256.txt").read_text().split()[0], before)

    def test_owner_only_drive_receipt_matches_local_archive(self):
        receipt = json.loads((ROOT / "state/google-drive-owner-safe-archive-2026-11-13.json").read_text(encoding="utf-8"))
        digest = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
        self.assertEqual(receipt["file"]["sha256"], digest)
        self.assertEqual(receipt["file"]["size_bytes"], ARCHIVE.stat().st_size)
        self.assertTrue(receipt["security"]["owner_only"])
        self.assertEqual(receipt["security"]["permission_count"], 1)
        self.assertFalse(receipt["security"]["public_permission"])
        self.assertFalse(receipt["security"]["passphrase_included"])
        self.assertTrue(all(value is False for value in receipt["boundaries"].values()))

    def test_readme_rejects_stale_combined_installer_and_secret_storage(self):
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        self.assertIn("not an installer", readme)
        self.assertIn("V1.9 is intentionally excluded", readme)
        self.assertIn("must never be placed in this archive", readme)
        self.assertIn("must not be retried unchanged", readme)


if __name__ == "__main__":
    unittest.main()
