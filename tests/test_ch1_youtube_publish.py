"""Tests for the gated real uploader (scripts/ch1_youtube_publish.py).

All network calls are mocked -- no real request ever leaves this process.
The focus is proving every refusal path actually refuses before any
network call would happen.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import ch1_youtube_publish as pub
from scripts import ch1_telegram_publish_gate as approval_gate


def _passing_gate():
    return ({"readonly_control_ready": True}, [])


def _failing_gate():
    return ({"readonly_control_ready": False}, ["some check failed"])


class Ch1YoutubePublishRefusalTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self.video = Path(self._tmpdir.name) / "ep01.mp4"
        self.video.write_bytes(b"fake video bytes")
        voice_verify = mock.patch.object(
            pub.voice_theme_heal, "verify_voice_render", return_value=self.video
        )
        voice_verify.start()
        self.addCleanup(voice_verify.stop)
        # These fixtures are "fake video bytes", not renders. The real upload QC
        # correctly refuses that -- and that refusal is pinned by
        # test_refuses_a_slideshow_even_when_every_other_gate_passes below.
        # Every other test here is about a different refusal path, so the media
        # answer is stubbed as passing.
        media_ok = mock.patch(
            "scripts.empire_premium_grade_gate.upload_refusal_reason",
            return_value=None,
        )
        media_ok.start()
        self.addCleanup(media_ok.stop)
        # Same reasoning: the fixtures have no voice sidecar, and the CH1 voice
        # bucket correctly refuses an unrecorded voice. That refusal is pinned
        # by test_refuses_a_voice_outside_the_owner_bucket below.
        bucket_ok = mock.patch(
            "scripts.ch1_voice_bucket.is_bucket_voice",
            return_value=True,
        )
        bucket_ok.start()
        self.addCleanup(bucket_ok.stop)

    def test_refuses_a_slideshow_even_when_every_other_gate_passes(self):
        """The guard must fire on its own, with the media answer REAL."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        importlib.reload(gate)  # drop any patched answer

        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(gate, "upload_refusal_reason",
                               return_value="this render is a still slideshow: nothing moves between frames"):
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("low-quality render", str(caught.exception))

    def test_refuses_a_voice_outside_the_owner_bucket(self):
        """A render narrated by a voice the owner never picked must not upload."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        from scripts import ch1_voice_bucket as bucket
        importlib.reload(gate)   # drop the stubbed media answer
        importlib.reload(bucket)  # drop the stubbed bucket answer

        sidecar = self.video.with_suffix(".draft.json")
        sidecar.write_text('{"actual_voice_id": "kokoro_onnx:am_michael"}', encoding="utf-8")
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(gate, "upload_refusal_reason", return_value=None):
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("three", str(caught.exception))

    def test_refuses_a_narration_already_published(self):
        """A re-render of words the channel already shipped must not upload."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        from scripts import ch1_voice_bucket as bucket
        importlib.reload(gate)
        importlib.reload(bucket)

        self.video.with_suffix(".draft.json").write_text(
            '{"actual_voice_id": "kokoro_onnx:am_onyx", "narration_text": "already said this"}',
            encoding="utf-8",
        )
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(gate, "upload_refusal_reason", return_value=None), \
             mock.patch.object(bucket, "is_bucket_voice", return_value=True), \
             mock.patch.object(bucket, "already_published",
                               return_value={"video_id": "abc123", "published_at_utc": "2026-12-01T00:00:00Z"}):
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("already published", str(caught.exception))

    def test_refuses_when_control_gate_not_green(self):
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_failing_gate()):
            with self.assertRaises(pub.PublishRefused):
                pub.publish(self.video, title="Ep 1", description="d", tags=[])

    def test_refuses_without_telegram_approval_even_if_gate_is_green(self):
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=False):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("approval", str(ctx.exception))

    def test_refuses_exact_voice_mismatch_even_when_every_publish_gate_is_approved(self):
        error = pub.voice_theme_heal.VoiceThemeLockError(
            "RENDERED_VOICE_MISMATCH", "wrong provider"
        )
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(pub.voice_theme_heal, "verify_voice_render", side_effect=error), \
             mock.patch.object(pub, "_refresh_access_token") as refresh:
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("voice-lock", str(ctx.exception))
        refresh.assert_not_called()

    def test_refuses_without_oauth_env_vars_even_when_approved(self):
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("YT_CREDENTIALS", str(ctx.exception))

    def test_refuses_on_missing_file(self):
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()):
            with self.assertRaises(pub.PublishRefused):
                pub.publish(Path("/does/not/exist.mp4"), title="Ep 1", description="d", tags=[])

    def test_refuses_on_oversized_title(self):
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()):
            with self.assertRaises(pub.PublishRefused):
                pub.publish(self.video, title="x" * 200, description="d", tags=[])

    def test_refuses_on_invalid_privacy_status(self):
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()):
            with self.assertRaises(pub.PublishRefused):
                pub.publish(self.video, title="Ep 1", description="d", tags=[], privacy_status="draft")

    def test_full_happy_path_calls_network_exactly_for_refresh_start_upload_and_consumes_approval(self):
        env = {
            "YT_CREDENTIALS": '{"client_id": "id", "client_secret": "secret"}',
            "YT_TOKENS_MAIN": "refresh",
        }
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True) as is_approved, \
             mock.patch.object(approval_gate, "mark_consumed") as mark_consumed, \
             mock.patch.object(pub, "_refresh_access_token", return_value="access-token") as refresh, \
             mock.patch.object(pub, "_start_resumable_session", return_value="https://upload.example/session") as start, \
             mock.patch.object(pub, "_upload_bytes", return_value={"id": "abc123"}) as upload, \
             mock.patch.dict("os.environ", env, clear=True):
            result = pub.publish(self.video, title="Ep 1", description="d", tags=["t1"], privacy_status="private")

        self.assertTrue(result["ok"])
        self.assertEqual(result["video_id"], "abc123")
        refresh.assert_called_once_with("id", "secret", "refresh")
        start.assert_called_once()
        upload.assert_called_once()
        is_approved.assert_called_once_with(result["video_sha256"])
        mark_consumed.assert_called_once_with(result["video_sha256"])

    def test_full_happy_path_with_tokens_main_as_json_object(self):
        env = {
            "YT_CREDENTIALS": '{"client_id": "id", "client_secret": "secret"}',
            "YT_TOKENS_MAIN": '{"refresh_token": "refresh"}',
        }
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(approval_gate, "mark_consumed"), \
             mock.patch.object(pub, "_refresh_access_token", return_value="access-token") as refresh, \
             mock.patch.object(pub, "_start_resumable_session", return_value="https://upload.example/session"), \
             mock.patch.object(pub, "_upload_bytes", return_value={"id": "abc123"}), \
             mock.patch.dict("os.environ", env, clear=True):
            result = pub.publish(self.video, title="Ep 1", description="d", tags=["t1"])
        self.assertTrue(result["ok"])
        refresh.assert_called_once_with("id", "secret", "refresh")

    def test_refuses_when_uploaded_channel_does_not_match_expected(self):
        env = {
            "YT_CREDENTIALS": '{"client_id": "id", "client_secret": "secret"}',
            "YT_TOKENS_MAIN": "refresh",
            "EXPECTED_CHANNEL_ID": "UC_expected",
        }
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(approval_gate, "mark_consumed") as mark_consumed, \
             mock.patch.object(pub, "_refresh_access_token", return_value="access-token"), \
             mock.patch.object(pub, "_start_resumable_session", return_value="https://upload.example/session"), \
             mock.patch.object(pub, "_upload_bytes",
                                return_value={"id": "abc123", "snippet": {"channelId": "UC_other"}}), \
             mock.patch.dict("os.environ", env, clear=True):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub.publish(self.video, title="Ep 1", description="d", tags=["t1"])
        self.assertIn("UC_other", str(ctx.exception))
        mark_consumed.assert_not_called()

    def test_malformed_yt_credentials_json_is_refused(self):
        env = {"YT_CREDENTIALS": "not-json", "YT_TOKENS_MAIN": "refresh"}
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.dict("os.environ", env, clear=True):
            with self.assertRaises(pub.PublishRefused):
                pub.publish(self.video, title="Ep 1", description="d", tags=[])


class DeadRefreshTokenTests(unittest.TestCase):
    """A revoked CH1 refresh token must refuse with an actionable reason.

    This is the real, observed state: empire-token-lifecycle reports
    CH1 mode=HTTP_400 while CH2/CH3 refresh fine, so every CH1 publish would
    otherwise fail as a bare unexpected_error:HTTPError with no clue why.
    """

    def _http_error(self, code, body):
        import io
        import urllib.error

        return urllib.error.HTTPError(
            pub.TOKEN_ENDPOINT, code, "err", {}, io.BytesIO(body.encode("utf-8")))

    def test_invalid_grant_is_reported_by_name(self):
        body = '{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'
        with mock.patch.object(pub.urllib.request, "urlopen",
                               side_effect=self._http_error(400, body)):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub._refresh_access_token("cid", "csecret", "rtok-SECRET-VALUE")
        msg = str(ctx.exception)
        self.assertIn("HTTP 400", msg)
        self.assertIn("invalid_grant", msg)

    def test_refusal_never_echoes_the_secret(self):
        body = '{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}'
        with mock.patch.object(pub.urllib.request, "urlopen",
                               side_effect=self._http_error(400, body)):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub._refresh_access_token("cid", "csecret-SECRET", "rtok-SECRET-VALUE")
        msg = str(ctx.exception)
        for secret in ("csecret-SECRET", "rtok-SECRET-VALUE"):
            self.assertNotIn(secret, msg)

    def test_network_failure_is_wrapped_not_raised_raw(self):
        import urllib.error
        with mock.patch.object(pub.urllib.request, "urlopen",
                               side_effect=urllib.error.URLError("boom")):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub._refresh_access_token("cid", "csecret", "rtok")
        self.assertIn("token refresh unavailable", str(ctx.exception))

    def test_non_json_error_body_still_refuses_cleanly(self):
        with mock.patch.object(pub.urllib.request, "urlopen",
                               side_effect=self._http_error(401, "<html>nope</html>")):
            with self.assertRaises(pub.PublishRefused) as ctx:
                pub._refresh_access_token("cid", "csecret", "rtok")
        self.assertIn("HTTP 401", str(ctx.exception))

    def test_missing_access_token_still_refuses(self):
        resp = mock.MagicMock()
        resp.__enter__ = lambda self_: resp
        resp.__exit__ = lambda *a: False
        resp.read.return_value = b'{"scope": "x"}'
        with mock.patch.object(pub.urllib.request, "urlopen", return_value=resp):
            with self.assertRaises(pub.PublishRefused):
                pub._refresh_access_token("cid", "csecret", "rtok")


if __name__ == "__main__":
    unittest.main()
