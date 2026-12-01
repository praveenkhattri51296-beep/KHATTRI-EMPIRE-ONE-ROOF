"""Tests for scripts/ch1_secrets_dropbox_sync.py and config/ch1-secrets-dropbox.json."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_secrets_dropbox_sync as sync_mod


class MappingFileTests(unittest.TestCase):
    def test_mapping_file_loads_and_covers_expected_secrets(self):
        rows = sync_mod.load_mapping()
        secrets = {row["github_secret"] for row in rows}
        self.assertEqual(
            secrets,
            {"YT_CREDENTIALS", "YT_TOKENS_MAIN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "EXPECTED_CHANNEL_ID"},
        )

    def test_every_row_has_drive_filename_and_source(self):
        for row in sync_mod.load_mapping():
            self.assertTrue(row["drive_filename"])
            self.assertTrue(row.get("source"))


class SyncTests(unittest.TestCase):
    def _ok(self):
        r = mock.Mock(returncode=0, stderr="")
        return r

    def _fail(self, msg="403"):
        r = mock.Mock(returncode=1, stderr=msg)
        return r

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.local_dir = Path(self._tmp.name)
        self.mapping = [
            {"drive_filename": "a.txt", "github_secret": "SECRET_A"},
            {"drive_filename": "b.txt", "github_secret": "SECRET_B"},
        ]

    def test_refuses_without_gh_installed(self):
        result = sync_mod.sync(self.local_dir, gh_path=None, mapping=self.mapping)
        with mock.patch("shutil.which", return_value=None):
            result = sync_mod.sync(self.local_dir, mapping=self.mapping)
        self.assertFalse(result["ok"])
        self.assertIn("gh", result["reason"])

    def test_missing_files_are_reported_not_errors(self):
        with mock.patch("subprocess.run") as run:
            result = sync_mod.sync(self.local_dir, gh_path="gh", mapping=self.mapping)
        self.assertTrue(result["ok"])
        self.assertEqual(set(result["missing"]), {"a.txt", "b.txt"})
        run.assert_not_called()

    def test_present_files_are_pushed_with_their_content(self):
        (self.local_dir / "a.txt").write_text("secret-value-a", encoding="utf-8")
        with mock.patch("subprocess.run", return_value=self._ok()) as run:
            result = sync_mod.sync(self.local_dir, gh_path="gh", repo="owner/repo", mapping=self.mapping)
        self.assertEqual(result["pushed"], ["SECRET_A"])
        self.assertEqual(result["missing"], ["b.txt"])
        run.assert_called_once_with(
            ["gh", "secret", "set", "SECRET_A", "--repo", "owner/repo", "--body", "secret-value-a"],
            capture_output=True, text=True,
        )

    def test_gh_failure_is_reported_and_does_not_stop_other_files(self):
        (self.local_dir / "a.txt").write_text("va", encoding="utf-8")
        (self.local_dir / "b.txt").write_text("vb", encoding="utf-8")
        with mock.patch("subprocess.run", side_effect=[self._fail(), self._ok()]):
            result = sync_mod.sync(self.local_dir, gh_path="gh", mapping=self.mapping)
        self.assertFalse(result["ok"])
        self.assertEqual(result["pushed"], ["SECRET_B"])
        self.assertEqual(len(result["failed"]), 1)
        self.assertEqual(result["failed"][0]["secret"], "SECRET_A")

    def test_blank_file_content_is_treated_as_missing(self):
        (self.local_dir / "a.txt").write_text("   \n", encoding="utf-8")
        with mock.patch("subprocess.run") as run:
            result = sync_mod.sync(self.local_dir, gh_path="gh", mapping=self.mapping)
        self.assertIn("a.txt", result["missing"])
        run.assert_not_called()


class MainCliTests(unittest.TestCase):
    def test_end_to_end_with_mocked_gh(self):
        with tempfile.TemporaryDirectory() as td:
            local_dir = Path(td)
            (local_dir / "telegram_bot_token.txt").write_text("tok", encoding="utf-8")
            with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stderr="")):
                rc = sync_mod.main([str(local_dir)])
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
