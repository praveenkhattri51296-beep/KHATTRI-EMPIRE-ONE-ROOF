from __future__ import annotations

import json
import os
import time
import unittest
from unittest.mock import patch

from scripts import empire_token_lifecycle as lifecycle


class _FakeResp:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return json.dumps(self._payload).encode("utf-8")


class EmpireTokenLifecycleTests(unittest.TestCase):
    def test_youtube_refresh_and_secret_redaction(self) -> None:
        creds = json.dumps({"installed": {"client_id": "cid_secret_123", "client_secret": "csec_secret_456"}})
        with patch.dict(os.environ, {"YT_CREDENTIALS": creds, "YT_TOKENS_MAIN": "rtok_secret_789"}, clear=True), \
             patch("urllib.request.urlopen", return_value=_FakeResp({"access_token": "ya29_live", "expires_in": 3599})):
            res = lifecycle.check_youtube_lane("CH1", "YT_CREDENTIALS", "YT_TOKENS_MAIN")

        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "ACTIVE_REFRESHED")
        dumped = json.dumps(res)
        for secret in ("cid_secret_123", "csec_secret_456", "rtok_secret_789", "ya29_live"):
            self.assertNotIn(secret, dumped)

    def test_meta_permanent_and_expiring_auto_refresh(self) -> None:
        def fake_meta(req, timeout=20):
            url = req.full_url
            if "debug_token" in url:
                return _FakeResp({"data": {"is_valid": True, "expires_at": 0}})
            return _FakeResp({"id": "17841400", "username": "veloce_desk"})

        with patch.dict(os.environ, {"IG_GRAPH_ACCESS_TOKEN": "tok_perm_xyz", "IG_BUSINESS_ACCOUNT_ID": "17841400"}, clear=True), \
             patch("urllib.request.urlopen", side_effect=fake_meta):
            res = lifecycle.check_meta_lane(
                "Instagram",
                token_env="IG_GRAPH_ACCESS_TOKEN",
                account_id_env="IG_BUSINESS_ACCOUNT_ID",
                profile_fields="id,username",
            )
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "PERMANENT_LIFETIME")

        soon_exp = int(time.time()) + 5 * 86400

        def fake_meta_expiring(req, timeout=20):
            url = req.full_url
            if "debug_token" in url:
                return _FakeResp({"data": {"is_valid": True, "expires_at": soon_exp}})
            if "refresh_access_token" in url:
                return _FakeResp({"access_token": "new_refreshed_tok"})
            return _FakeResp({"id": "17841400", "username": "veloce_desk"})

        with patch.dict(
            os.environ,
            {
                "IG_GRAPH_ACCESS_TOKEN": "tok_exp_xyz",
                "IG_BUSINESS_ACCOUNT_ID": "17841400",
                "GH_SECRETS_SYNC_TOKEN": "ghp_test_pat",
            },
            clear=True,
        ), patch("urllib.request.urlopen", side_effect=fake_meta_expiring), \
           patch("scripts.empire_token_lifecycle._sync_github_secret", return_value=True) as sync_mock:
            res2 = lifecycle.check_meta_lane(
                "Instagram",
                token_env="IG_GRAPH_ACCESS_TOKEN",
                account_id_env="IG_BUSINESS_ACCOUNT_ID",
                profile_fields="id,username",
            )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["mode"], "AUTO_RENEWED_AND_SYNCED")
        self.assertTrue(res2["auto_synced"])
        sync_mock.assert_called_once()
        self.assertNotIn("new_refreshed_tok", json.dumps(res2))

    def test_telegram_uses_getme_never_getupdates(self) -> None:
        seen_urls: list[str] = []

        def fake_tg(req, timeout=20):
            seen_urls.append(req.full_url)
            return _FakeResp({"ok": True, "result": {"id": 123}})

        with patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123456:ABCDEF_valid_bot_token_12345", "TELEGRAM_CHAT_ID": "999999"}, clear=True), \
             patch("urllib.request.urlopen", side_effect=fake_tg):
            res = lifecycle.check_telegram()
        self.assertTrue(res["ok"])
        self.assertEqual(res["mode"], "BOT_ALIVE")
        self.assertTrue(all("getMe" in u and "getUpdates" not in u for u in seen_urls))

    def test_youtube_iphone_paste_rescue_variants(self) -> None:
        base_json = '{"installed":{"client_id":"682758480637-test.apps.googleusercontent.com","project_id":"babloo-tube","client_secret":"GOCSPX-secret_val","redirect_uris":["http://localhost"]}}'
        variants = [
            base_json[:-1],  # clipped final brace on iPhone
            "\u200b\ufeff" + base_json.replace('"', "\u201c", 1).replace('"', "\u201d", 1).replace(" ", "\xa0"),
            base_json.replace('"', '\\"'),
            '```json\n' + base_json[:-2] + '\n```',
        ]
        for raw in variants:
            parsed, diag = lifecycle._parse_yt_creds(raw, "rtok_secret_xyz")
            self.assertIsNotNone(parsed, msg=f"failed variant diag={diag}")
            cid, csec, rtok = parsed
            self.assertEqual(cid, "682758480637-test.apps.googleusercontent.com")
            self.assertEqual(csec, "GOCSPX-secret_val")
            self.assertEqual(rtok, "rtok_secret_xyz")

    def test_write_redacted_state_contains_no_secrets(self) -> None:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            st_path = Path(tmp) / "token-lifecycle-status.json"
            sample = {
                "checked_at_utc": "2026-12-05T03:00:00+00:00",
                "ok": True,
                "configured_count": 6,
                "failed_count": 0,
                "expiring_count": 0,
                "lanes": [
                    {"lane": "CH1", "ok": True, "configured": True, "mode": "ACTIVE_REFRESHED"},
                    {"lane": "CH2", "ok": True, "configured": True, "mode": "ACTIVE_REFRESHED"},
                ],
            }
            lifecycle._write_redacted_state(st_path, sample)
            saved = json.loads(st_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["schema"], "EMPIRE_TOKEN_LIFECYCLE_STATE_V1")
            self.assertEqual(saved["healthy_count"], 2)
            self.assertTrue(saved["ok"])

    def test_failure_detail_is_kept_but_every_secret_is_stripped(self) -> None:
        """A bare HTTP_400 could be a revoked token, a wrong client, or a bad clock.

        The provider's own message is what tells them apart, so the redacted
        state must keep it -- and must never keep the credentials that caused it.
        """
        import tempfile
        from pathlib import Path

        detail = (
            '{"error":"invalid_grant","error_description":"Token has been expired or revoked.",'
            '"error_id":"4/e101_access_denied",'
            '"echoed_client_id":"cid_secret_123","echoed_secret":"rtok_secret_789"}'
        )
        with tempfile.TemporaryDirectory() as tmp:
            st_path = Path(tmp) / "token-lifecycle-status.json"
            sample = {
                "checked_at_utc": "2026-12-10T02:00:00+00:00",
                "ok": False,
                "configured_count": 2,
                "failed_count": 1,
                "expiring_count": 0,
                "lanes": [
                    {"lane": "CH1", "ok": False, "configured": True, "mode": "HTTP_400",
                     "detail": detail, "oauth_error_id": "4/e101_access_denied"},
                    {"lane": "CH2", "ok": True, "configured": True, "mode": "ACTIVE_REFRESHED"},
                ],
            }
            lifecycle._write_redacted_state(st_path, sample)
            saved = json.loads(st_path.read_text(encoding="utf-8"))

        ch1 = saved["lanes"]["CH1"]
        self.assertEqual(ch1["mode"], "HTTP_400")
        self.assertIn("invalid_grant", ch1["detail"])
        self.assertIn("revoked", ch1["detail"])
        self.assertEqual(ch1["oauth_error_id"], "4/e101_access_denied")
        self.assertNotIn("detail", saved["lanes"]["CH2"])
        self.assertNotIn("oauth_error_id", saved["lanes"]["CH2"])

    def test_a_revoked_token_surfaces_its_own_mode_not_a_generic_failure(self) -> None:
        import urllib.error

        creds = json.dumps({"installed": {"client_id": "cid_x", "client_secret": "csec_y"}})
        body = json.dumps({"error": "invalid_grant",
                           "error_description": "Token has been expired or revoked.",
                           "error_id": "4/e101_access_denied"}).encode()
        err = urllib.error.HTTPError(
            "https://oauth2.googleapis.com/token", 400, "Bad Request", {}, None
        )
        err.read = lambda: body

        with patch.dict(os.environ, {"YT_CREDENTIALS": creds, "YT_TOKENS_MAIN": "rtok_z"}, clear=True), \
             patch("urllib.request.urlopen", side_effect=err):
            res = lifecycle.check_youtube_lane("CH1", "YT_CREDENTIALS", "YT_TOKENS_MAIN")

        self.assertFalse(res["ok"])
        self.assertEqual(res["mode"], "HTTP_400")
        self.assertIn("invalid_grant", res["detail"])
        self.assertEqual(res["oauth_error_id"], "4/e101_access_denied")
        for secret in ("cid_x", "csec_y", "rtok_z"):
            self.assertNotIn(secret, json.dumps(res))

    def test_parsed_detail_maps_a_revoked_grant_to_its_precise_code(self) -> None:
        detail = lifecycle.oauth_error_detail(
            {"error": "invalid_grant",
             "error_description": "Token has been expired or revoked.",
             "error_id": "4/e101_access_denied"},
            http_status=400,
        )
        self.assertIsNotNone(detail)
        self.assertEqual(detail.code, "invalid_grant_token_revoked")
        self.assertEqual(detail.http_status, 400)
        self.assertEqual(detail.error_id, "4/e101_access_denied")

        wrong_client = lifecycle.oauth_error_detail(
            {"error": "invalid_grant",
             "error_description": "Client is unknown."}, http_status=400)
        self.assertEqual(wrong_client.code, "invalid_grant")

        self.assertIsNone(lifecycle.oauth_error_detail("not a dict"))
        self.assertIsNone(lifecycle.oauth_error_detail({}))


if __name__ == "__main__":
    unittest.main()
