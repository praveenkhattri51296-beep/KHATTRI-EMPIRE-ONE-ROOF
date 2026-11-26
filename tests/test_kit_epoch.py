"""Worker epoch is a read-only observation; only the owner manages roles."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from deployment.ch1_ch2_worker import worker as W

REPO_ROOT = Path(__file__).resolve().parents[1]


class WorkerEpochTests(unittest.TestCase):
    def test_old_epoch_and_cooldowns_are_preserved_not_used_as_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp)
            runtime = kit / "runtime"
            runtime.mkdir()
            scripts = kit / "app/scripts"
            scripts.mkdir(parents=True)
            (scripts / "kit_version.py").touch()
            ledger = runtime / "khattri_v11_ledger.jsonl"
            old_files = {
                runtime / "SIDECAR-EPOCH.json": b'{"state":"refreshed","version":"old"}',
                runtime / ".supervisor-state.json": b'{"pid":1337,"title":"old"}',
            }
            for path, data in old_files.items():
                path.write_bytes(data)
            for version in ("11.9000.0", "11.9001.0", "11.9001.0"):
                (kit / "VERSION.json").write_text(json.dumps({"version": version}))
                with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
                    report = W.ensure_sidecar_epoch(ledger)
                self.assertEqual(report["state"], "observed")
                self.assertEqual(report["version"], version)
                self.assertFalse(report["written"])
                run.assert_not_called()
                popen.assert_not_called()
            self.assertEqual({path: path.read_bytes() for path in old_files}, old_files)
            self.assertFalse(ledger.exists())

    def test_outside_kit_preserves_missing_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / "runtime" / "ledger.jsonl"
            self.assertEqual(W.ensure_sidecar_epoch(ledger)["state"], "skipped_not_a_kit_layout")
            self.assertFalse(ledger.parent.exists())

    def test_main_once_stays_a_non_kit_observation(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(REPO_ROOT / "deployment/ch1_ch2_worker/worker.py"),
             "--root", str(REPO_ROOT), "--once", "--summary-only"],
            capture_output=True, text=True, timeout=60, cwd=REPO_ROOT)
        self.assertIn("CH1_CH2_WORKER_SIDECAR_EPOCH state=skipped_not_a_kit_layout", proc.stdout)


if __name__ == "__main__":
    unittest.main()
