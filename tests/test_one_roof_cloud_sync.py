"""Cloud sync must never claim an upload it did not perform."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import one_roof_cloud_sync as cs  # noqa: E402


class CloudSyncTests(unittest.TestCase):
    def run_sync(self, args, env=None):
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("DROPBOX_TOKEN", "GOOGLE_DRIVE_SA_JSON",
                              "GOOGLE_DRIVE_FOLDER_ID")}
        clean.update(env or {})
        return subprocess.run([sys.executable, "-B", "scripts/one_roof_cloud_sync.py", *args],
                              cwd=ROOT, capture_output=True, text=True,
                              timeout=180, env=clean)

    def test_missing_file_refuses(self):
        done = self.run_sync(["--file", "nope.mp4"])
        self.assertEqual(done.returncode, 2)
        self.assertFalse(json.loads(done.stdout)["ok"])

    def test_absent_credentials_report_not_configured_and_never_upload(self):
        done = self.run_sync(["--file", "toonbaazi/output/tb-s01e01/"
                              "tb-s01e01-sample-20s-RELEASE.mp4"])
        report = json.loads(done.stdout)
        providers = {r["provider"]: r for r in report["results"]}
        self.assertEqual(providers["dropbox"]["state"], "NOT_CONFIGURED")
        self.assertEqual(providers["google_drive"]["state"], "NOT_CONFIGURED")
        self.assertNotIn("rev", providers["dropbox"])
        self.assertNotIn("id", providers["google_drive"])

    def test_dropbox_rejects_a_bad_token_without_lying(self):
        with mock.patch.object(cs, "_post", return_value=(401, b'{"error":"invalid_access_token"}')):
            result = cs.dropbox_sync(ROOT / "render.yaml", "fake")
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], 401)

    def test_dropbox_success_requires_matching_size(self):
        payload = json.dumps({"size": 999, "path_display": "/x", "rev": "r"}).encode()
        with mock.patch.object(cs, "_post", return_value=(200, payload)):
            result = cs.dropbox_sync(ROOT / "render.yaml", "fake")
        self.assertFalse(result["ok"], "size mismatch must not be success")

    def test_upload_targets_the_owner_folder(self):
        self.assertEqual(cs.DROPBOX_ROOT, "/KHATTRI-EMPIRE-ONE-ROOF")

    def test_drive_requires_both_secret_and_folder(self):
        done = self.run_sync(["--file", "render.yaml", "--drive"],
                             env={"GOOGLE_DRIVE_SA_JSON": "{}"})
        report = json.loads(done.stdout)
        self.assertEqual(report["results"][0]["state"], "NOT_CONFIGURED")


if __name__ == "__main__":
    unittest.main()
