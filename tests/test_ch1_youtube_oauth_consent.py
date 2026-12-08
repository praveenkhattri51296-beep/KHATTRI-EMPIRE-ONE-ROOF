"""Tests for scripts/ch1_youtube_oauth_consent.py.

This script is an interactive, owner-run-by-hand, one-time tool (same
category as scripts/windows/*.cmd) -- it is never invoked by any
scheduled job or by another script. These tests only cover the one pure,
testable piece: pushing already-obtained values into GitHub secrets via
a mocked `gh` subprocess call. The interactive OAuth/browser flow itself
is intentionally left untested here, the same way the existing .cmd
helpers have no automated test.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_youtube_oauth_consent as consent


class PushToGithubTests(unittest.TestCase):
    def _ok_result(self):
        result = mock.Mock()
        result.returncode = 0
        result.stderr = ""
        return result

    def _fail_result(self, message="403 forbidden"):
        result = mock.Mock()
        result.returncode = 1
        result.stderr = message
        return result

    @mock.patch("subprocess.run")
    def test_pushes_all_three_secrets_when_channel_id_given(self, mock_run):
        mock_run.return_value = self._ok_result()
        ok = consent._push_to_github("gh", "owner/repo", '{"client_id": "x"}', "refresh-token", "UC123")
        self.assertTrue(ok)
        self.assertEqual(mock_run.call_count, 3)
        names_set = [call.args[0][3] for call in mock_run.call_args_list]
        self.assertEqual(set(names_set), {"YT_CREDENTIALS", "YT_TOKENS_MAIN", "EXPECTED_CHANNEL_ID"})

    @mock.patch("subprocess.run")
    def test_skips_channel_id_secret_when_not_given(self, mock_run):
        mock_run.return_value = self._ok_result()
        ok = consent._push_to_github("gh", "owner/repo", '{"client_id": "x"}', "refresh-token", "")
        self.assertTrue(ok)
        self.assertEqual(mock_run.call_count, 2)

    @mock.patch("subprocess.run")
    def test_stops_and_reports_failure_without_pushing_remaining_secrets(self, mock_run):
        mock_run.side_effect = [self._fail_result()]
        ok = consent._push_to_github("gh", "owner/repo", '{"client_id": "x"}', "refresh-token", "UC123")
        self.assertFalse(ok)
        self.assertEqual(mock_run.call_count, 1)

    @mock.patch("subprocess.run")
    def test_uses_given_repo_argument(self, mock_run):
        mock_run.return_value = self._ok_result()
        consent._push_to_github("gh", "someone/else", '{"client_id": "x"}', "refresh-token", "")
        for call in mock_run.call_args_list:
            self.assertIn("someone/else", call.args[0])


class ModuleShapeTests(unittest.TestCase):
    def test_default_repo_matches_this_repository(self):
        self.assertEqual(consent.DEFAULT_REPO, "praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF")

    def test_scopes_are_upload_plus_metadata_write_only(self):
        self.assertIn("youtube.upload", consent.SCOPE)
        self.assertIn("youtube.force-ssl", consent.SCOPE)
        self.assertEqual(consent.SCOPES[0].rsplit("/", 1)[-1], "youtube.upload")
        # Least privilege: no bare youtube, no partner scope, no delete scope.
        for forbidden in ("auth/youtube ", "youtubepartner", ".delete", "gmail", "drive"):
            self.assertNotIn(forbidden, consent.SCOPE)


if __name__ == "__main__":
    unittest.main()
