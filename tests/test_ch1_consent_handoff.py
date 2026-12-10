"""The phone handoff must be as narrow and as silent as the desktop script.

The whole point is that the owner can finish consent from a phone, where no
local web server can listen. That convenience is only acceptable if it does
not widen the permission, does not leak anything into a log, and does not
become a second, laxer path to a stored credential.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch1_youtube_consent_handoff as handoff  # noqa: E402

CREDS = json.dumps(
    {"installed": {"client_id": "cid-public-123.apps.googleusercontent.com",
                   "client_secret": "csec-secret-456"}}
)


class ConsentHandoffTests(unittest.TestCase):
    def test_scope_matches_the_desktop_script_exactly(self) -> None:
        from scripts import ch1_youtube_oauth_consent as desktop

        self.assertEqual(handoff.SCOPES, desktop.SCOPES)
        self.assertEqual(handoff.REDIRECT_URI, desktop.REDIRECT_URI)

    def test_no_delete_scope_is_ever_requested(self) -> None:
        flattened = " ".join(handoff.SCOPES)
        self.assertNotIn("delete", flattened)
        self.assertNotIn("youtubereporting", flattened)

    def test_consent_url_asks_for_offline_access_and_forces_fresh_consent(self) -> None:
        url = handoff.build_consent_url("cid-1")
        self.assertIn("access_type=offline", url)
        self.assertIn("prompt=consent", url)
        self.assertIn("youtube.upload", url)
        self.assertIn("youtube.force-ssl", url)

    def test_consent_url_carries_no_client_secret(self) -> None:
        url = handoff.build_consent_url("cid-1")
        self.assertNotIn("client_secret", url)
        self.assertNotIn("csec", url)

    def test_exchange_reports_http_failure_without_leaking_credentials(self) -> None:
        import urllib.error

        body = json.dumps({"error": "invalid_grant",
                           "error_description": "Bad Request"}).encode()
        err = urllib.error.HTTPError("https://oauth2.googleapis.com/token", 400, "Bad", {}, None)
        err.read = lambda: body

        with mock.patch.dict(os.environ, {"YT_CREDENTIALS": CREDS}, clear=True), \
             mock.patch("urllib.request.urlopen", side_effect=err):
            token, diag = handoff.exchange_code("some-code")

        self.assertIsNone(token)
        self.assertEqual(diag["mode"], "TOKEN_EXCHANGE_HTTP_400")
        dumped = json.dumps(diag)
        self.assertNotIn("csec-secret-456", dumped)
        self.assertNotIn("cid-public-123", dumped)

    def test_missing_refresh_token_explains_the_fix_instead_of_failing_blankly(self) -> None:
        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"access_token": "ya29"}).encode()

        with mock.patch.dict(os.environ, {"YT_CREDENTIALS": CREDS}, clear=True), \
             mock.patch("urllib.request.urlopen", return_value=_Resp()):
            token, diag = handoff.exchange_code("some-code")

        self.assertIsNone(token)
        self.assertEqual(diag["mode"], "NO_REFRESH_TOKEN")
        self.assertIn("myaccount.google.com/permissions", diag["detail"])

    def test_a_successful_exchange_returns_the_token_and_never_prints_it(self) -> None:
        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"refresh_token": "1//fresh-token"}).encode()

        with mock.patch.dict(os.environ, {"YT_CREDENTIALS": CREDS}, clear=True), \
             mock.patch("urllib.request.urlopen", return_value=_Resp()):
            token, diag = handoff.exchange_code("some-code")

        self.assertEqual(token, "1//fresh-token")
        self.assertEqual(diag["mode"], "OK")
        self.assertNotIn("fresh-token", json.dumps(diag))

    def test_store_refuses_without_a_sync_token_rather_than_pretending(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(handoff.store_refresh_token("1//tok"))

    def test_store_uses_the_existing_secret_writer_and_the_right_secret_name(self) -> None:
        with mock.patch.dict(os.environ, {"GH_SECRETS_SYNC_TOKEN": "pat",
                                          "GITHUB_REPOSITORY": "o/r"}, clear=True), \
             mock.patch("scripts.empire_token_lifecycle._sync_github_secret",
                        return_value=True) as writer:
            self.assertTrue(handoff.store_refresh_token("1//tok"))

        writer.assert_called_once_with("o/r", "pat", "YT_TOKENS_MAIN", "1//tok")


if __name__ == "__main__":
    unittest.main()
