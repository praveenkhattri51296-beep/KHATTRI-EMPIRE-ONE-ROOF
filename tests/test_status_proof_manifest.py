import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import status_proof_manifest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/status_proof_manifest.py"


class StatusProofManifestTests(unittest.TestCase):
    def test_verify_hashes_every_bounded_status_file(self):
        result = subprocess.run(["python3", str(SCRIPT), "--verify"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["algorithm"], "sha256")
        # A fresh checkout has no generated reports; require every currently
        # bounded input, rather than assuming another test generated >10 files.
        self.assertEqual({row['path'] for row in report['files']},
                         {path.relative_to(ROOT).as_posix() for path in status_proof_manifest.candidates()})
        self.assertGreaterEqual(len(report['files']), len(status_proof_manifest.FIXED))
        self.assertEqual({row['path'] for row in report['continuity_input_digests']}, {'state/agent-resume-ledger.json', 'config/canon-continuity-registry.json', 'config/ch1-subline-canon.json', 'state/tracked-archive-provenance-2026-11-13.json'})
        for row in report['continuity_input_digests']:
            data = (ROOT / row['path']).read_bytes()
            self.assertEqual(row['sha256'], hashlib.sha256(data).hexdigest())
        for row in report["files"]:
            data = (ROOT / row["path"]).read_bytes()
            self.assertEqual(row["bytes"], len(data))
            self.assertEqual(row["sha256"], hashlib.sha256(data).hexdigest())

    def test_output_is_written_outside_tracked_status_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "status-proof-manifest.json"
            result = subprocess.run(["python3", str(SCRIPT), "--output", str(output)], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            saved = json.loads(output.read_text(encoding="utf-8"))
            self.assertTrue(saved["ok"])
            self.assertIn("Status Proof Manifest", saved["name"])
            self.assertEqual(saved["commit"], os.environ.get("OWNER_VALIDATION_HEAD") or os.environ.get("GITHUB_SHA") or None)

    def test_manifest_uses_the_authorized_pr_head_not_the_merge_ref(self):
        with patch.dict(os.environ, {"OWNER_VALIDATION_HEAD": "a" * 40, "GITHUB_SHA": "b" * 40}):
            self.assertEqual(status_proof_manifest.build()["commit"], "a" * 40)

    def test_unsafe_or_existing_output_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'existing.json'
            path.write_text('owner data')
            with self.assertRaises(FileExistsError):
                status_proof_manifest.write_output(path, b'new')
            self.assertEqual(path.read_text(), 'owner data')
            link = Path(directory) / 'link'
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                status_proof_manifest.write_output(link, b'new')
            with self.assertRaises(ValueError):
                status_proof_manifest.write_output(ROOT / 'reports/new.json', b'new')
            self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), ['existing.json', 'link'])

    def test_reservation_failure_leaves_no_output(self):
        path = ROOT / 'status-proof-test-output.json'
        with patch.object(status_proof_manifest.snapshot_budget_gate, 'evaluate', return_value=({}, ['over budget'])):
            with self.assertRaises(ValueError):
                status_proof_manifest.write_output(path, b'new')
        self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
