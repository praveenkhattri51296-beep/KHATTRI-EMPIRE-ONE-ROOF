"""Drive canon import: unsafe names refused, tampered bytes refused, no clobber."""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import toonbaazi_sources as ts  # noqa: E402


def fake_manifest(entries):
    return {"sources": entries}


class HashTests(unittest.TestCase):
    def test_sha256_is_64_lowercase_hex(self):
        self.assertRegex(ts.sha256(ROOT / "README.md"), r"^[0-9a-f]{64}$")

    def test_sha256_is_stable(self):
        self.assertEqual(ts.sha256(ROOT / "README.md"), ts.sha256(ROOT / "README.md"))


class ManifestTests(unittest.TestCase):
    def test_the_real_manifest_exists_and_parses(self):
        doc = json.loads(ts.MANIFEST.read_text())
        self.assertIn("sources", doc)
        self.assertTrue(doc["sources"])

    def test_every_manifest_entry_declares_a_role_and_a_hash(self):
        for item in json.loads(ts.MANIFEST.read_text())["sources"]:
            with self.subTest(name=item["name"]):
                self.assertTrue(item["role"])
                self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")


class RefusalTests(unittest.TestCase):
    def _run(self, argv):
        err = io.StringIO()
        with redirect_stderr(err):
            code = ts.main(argv)
        return code, err.getvalue()

    def test_a_path_traversal_filename_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps(fake_manifest(
                [{"name": "../escape.bin", "role": "x", "sha256": "0" * 64}])))
            with mock.patch.object(ts, "MANIFEST", manifest):
                code, err = self._run([tmp])
        self.assertEqual(code, 2)
        self.assertIn("REFUSED unsafe manifest filename", err)

    def test_a_nested_filename_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps(fake_manifest(
                [{"name": "sub/file.bin", "role": "x", "sha256": "0" * 64}])))
            with mock.patch.object(ts, "MANIFEST", manifest):
                code, err = self._run([tmp])
        self.assertEqual(code, 2)
        self.assertIn("REFUSED", err)

    def test_a_tampered_file_is_not_verified(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.bin"
            src.write_bytes(b"tampered")
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps(fake_manifest(
                [{"name": "a.bin", "role": "x", "sha256": "0" * 64}])))
            with mock.patch.object(ts, "MANIFEST", manifest), \
                 mock.patch.object(ts, "DEST", Path(tmp) / "dest"):
                code, _ = self._run([tmp])
        self.assertEqual(code, 1, "an unverified source must not pass")

    def test_a_matching_file_verifies_and_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.bin"
            src.write_bytes(b"canon")
            digest = hashlib.sha256(b"canon").hexdigest()
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps(fake_manifest(
                [{"name": "a.bin", "role": "x", "sha256": digest}])))
            dest = Path(tmp) / "dest"
            with mock.patch.object(ts, "MANIFEST", manifest), \
                 mock.patch.object(ts, "DEST", dest):
                code, _ = self._run([tmp, "--import-verified"])
            self.assertEqual(code, 0)
            self.assertEqual((dest / "a.bin").read_bytes(), b"canon")

    def test_an_import_never_overwrites_a_changed_locked_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.bin"
            src.write_bytes(b"canon")
            digest = hashlib.sha256(b"canon").hexdigest()
            manifest = Path(tmp) / "m.json"
            manifest.write_text(json.dumps(fake_manifest(
                [{"name": "a.bin", "role": "x", "sha256": digest}])))
            dest = Path(tmp) / "dest"
            dest.mkdir()
            (dest / "a.bin").write_bytes(b"someone edited me")
            with mock.patch.object(ts, "MANIFEST", manifest), \
                 mock.patch.object(ts, "DEST", dest):
                code, err = self._run([tmp, "--import-verified"])
        self.assertEqual(code, 2)
        self.assertIn("REFUSED overwrite", err)


if __name__ == "__main__":
    unittest.main()
