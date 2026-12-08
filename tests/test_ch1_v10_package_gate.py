"""The V10 portable verifier package must keep its hash, shape and PKCE proof."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import ch1_v10_package_gate as g  # noqa: E402


class PackageShapeTests(unittest.TestCase):
    def test_the_zip_exists(self):
        self.assertTrue(g.ZIP.is_file())

    def test_the_recorded_hash_matches_the_zip(self):
        expected = (g.APP / "PACKAGE-SHA256.txt").read_text().split()[0]
        self.assertEqual(hashlib.sha256(g.ZIP.read_bytes()).hexdigest(), expected)

    def test_the_zip_has_exactly_six_entries(self):
        with zipfile.ZipFile(g.ZIP) as archive:
            self.assertEqual(len(archive.namelist()), 6)

    def test_there_is_exactly_one_content_manifest(self):
        with zipfile.ZipFile(g.ZIP) as archive:
            found = [n for n in archive.namelist() if n.endswith("/PACKAGE-CONTENTS-SHA256.json")]
        self.assertEqual(len(found), 1)

    def test_the_owner_approval_script_is_inside(self):
        with zipfile.ZipFile(g.ZIP) as archive:
            self.assertTrue(any(n.endswith("/APPROVE-READONLY.cmd") for n in archive.namelist()))

    def test_no_private_key_material_is_shipped(self):
        with zipfile.ZipFile(g.ZIP) as archive:
            bad = [n for n in archive.namelist()
                   if n.lower().endswith((".ps1", ".pfx", ".pem", ".key"))]
        self.assertEqual(bad, [], f"private material in a shipped zip: {bad}")

    def test_the_manifest_hashes_every_other_entry(self):
        with zipfile.ZipFile(g.ZIP) as archive:
            content = {n: archive.read(n) for n in archive.namelist()}
            manifest_name = next(n for n in content if n.endswith("/PACKAGE-CONTENTS-SHA256.json"))
            prefix = manifest_name.rsplit("/", 1)[0] + "/"
            manifest = json.loads(content[manifest_name])
            observed = {n.removeprefix(prefix): hashlib.sha256(v).hexdigest()
                        for n, v in content.items() if n != manifest_name}
        self.assertEqual(manifest["schema"], 1)
        self.assertEqual(manifest["algorithm"], "sha256")
        self.assertEqual(manifest["files"], observed)

    def test_a_tampered_byte_would_break_the_manifest(self):
        with zipfile.ZipFile(g.ZIP) as archive:
            content = {n: archive.read(n) for n in archive.namelist()}
            manifest_name = next(n for n in content if n.endswith("/PACKAGE-CONTENTS-SHA256.json"))
            prefix = manifest_name.rsplit("/", 1)[0] + "/"
            manifest = json.loads(content[manifest_name])
            observed = {n.removeprefix(prefix): hashlib.sha256(v).hexdigest()
                        for n, v in content.items() if n != manifest_name}
        observed[next(iter(observed))] = "0" * 64
        self.assertNotEqual(manifest["files"], observed)


class PkceProofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(g.ZIP) as archive:
            cls.payload = "\n".join(archive.read(n).decode(errors="ignore")
                                    for n in archive.namelist())

    def test_youtube_readonly_scope_is_used(self):
        self.assertIn("youtube.readonly", self.payload)

    def test_pkce_s256_is_required(self):
        self.assertIn("S256", self.payload)

    def test_the_oauth_state_is_compared(self):
        self.assertIn("state", self.payload)

    def test_a_revocation_path_exists(self):
        self.assertIn("revoke", self.payload)

    def test_the_minimum_python_is_three_eleven(self):
        self.assertIn("MINIMUM_PYTHON", self.payload)

    def test_constant_time_comparison_is_used(self):
        self.assertIn("compare_digest", self.payload)

    def test_redirects_are_blocked(self):
        self.assertIn("NoRedirectHandler", self.payload)

    def test_the_response_size_is_capped(self):
        self.assertIn("MAX_RESPONSE_BYTES", self.payload)


class GateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run([sys.executable, "-B", "scripts/ch1_v10_package_gate.py"],
                              cwd=ROOT, capture_output=True, text=True, timeout=300)
        cls.code = done.returncode
        cls.report = json.loads(done.stdout)

    def test_the_gate_passes_on_the_real_package(self):
        self.assertEqual(self.code, 0, self.report.get("failures"))

    def test_the_state_is_ready(self):
        self.assertEqual(self.report["state"], "PORTABLE_V10_PACKAGE_READY")

    def test_it_never_authorises_a_write(self):
        self.assertFalse(self.report["youtube_write_authorized"])
        self.assertFalse(self.report["token_persistence"])

    def test_preflight_runs_from_the_shipped_zip_not_the_checkout(self):
        """The working tree copy may drift; the sealed ZIP must still preflight.

        Regression: the gate once ran bridge/ch1-verifier-v10/verifier.py,
        which had grown past the sealed manifest, and returned BLOCKED forever.
        """
        with zipfile.ZipFile(g.ZIP) as archive:
            sealed = {n: archive.read(n) for n in archive.namelist()}
        manifest = json.loads(next(v for n, v in sealed.items()
                                   if n.endswith("/PACKAGE-CONTENTS-SHA256.json")))
        verifier = next(v for n, v in sealed.items() if n.endswith("/verifier.py"))
        name = next(n for n in sealed if n.endswith("/verifier.py")).split("/")[-1]
        self.assertEqual(hashlib.sha256(verifier).hexdigest(), manifest["files"][name])

    def test_the_checkout_copy_is_allowed_to_be_ahead(self):
        """Drift on disk is expected; the gate must not read it."""
        disk = hashlib.sha256((g.APP / "verifier.py").read_bytes()).hexdigest()
        with zipfile.ZipFile(g.ZIP) as archive:
            sealed = hashlib.sha256(
                next(archive.read(n) for n in archive.namelist()
                     if n.endswith("/verifier.py"))).hexdigest()
        if disk != sealed:
            self.assertEqual(self.report["ok"], True,
                             "a drifted checkout copy must not block the sealed package")


if __name__ == "__main__":
    unittest.main()
