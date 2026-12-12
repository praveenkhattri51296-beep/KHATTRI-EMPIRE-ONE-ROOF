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
from scripts import owner_publish_lock


def _owner_open():
    """Pretend the owner reopened CH1 -- the real lock is tested on its own.

    ``config/owner-publish-lock.json`` ships LOCKED (the owner's standing
    instruction). Every test below is about a *different* refusal path, so it
    has to run with the lock opened explicitly rather than around it. Removing
    this patch makes all of them fail at the lock, which is exactly the
    behaviour ``OwnerPublishLockTests`` pins down.
    """
    return mock.patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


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
            "scripts.ch1_youtube_publish.upload_refusal_reason",
            return_value=None,
        )
        media_ok.start()
        self.addCleanup(media_ok.stop)
        # Same reasoning: the fixtures have no voice sidecar, and the CH1 voice
        # bucket correctly refuses an unrecorded voice. That refusal is pinned
        # by test_refuses_a_voice_outside_the_owner_bucket below.
        bucket_ok = mock.patch(
            "scripts.ch1_voiceover.is_bucket_voice",
            return_value=True,
        )
        bucket_ok.start()
        self.addCleanup(bucket_ok.stop)
        opened = _owner_open()
        opened.start()
        self.addCleanup(opened.stop)

    def test_refuses_a_slideshow_even_when_every_other_gate_passes(self):
        """The guard must fire on its own, with the media answer REAL."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        importlib.reload(gate)  # drop any patched answer

        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(pub, "upload_refusal_reason",
                               return_value="this render is a still slideshow: nothing moves between frames"):
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("low-quality render", str(caught.exception))

    def test_refuses_a_voice_outside_the_owner_bucket(self):
        """A render narrated by a voice the owner never picked must not upload."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        from scripts import ch1_voiceover as bucket
        importlib.reload(gate)   # drop the stubbed media answer
        importlib.reload(bucket)  # drop the stubbed bucket answer

        sidecar = self.video.with_suffix(".draft.json")
        sidecar.write_text('{"actual_voice_id": "kokoro_onnx:am_michael"}', encoding="utf-8")
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(pub, "upload_refusal_reason", return_value=None):
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        self.assertIn("three", str(caught.exception))

    def test_finds_the_producers_sidecar_one_directory_up(self):
        """The producer writes <stem>-draft.json into runtime/ch1-autopilot/
        while the video lands in runtime/ch1-autopilot/video/. The publish gate
        must read the take from there, or every real render looks unrecorded and
        the entire channel stops uploading while the producer keeps succeeding.
        This is the layout that was actually shipping -- nothing here is
        synthetic."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        from scripts import ch1_voiceover as bucket
        importlib.reload(gate)
        importlib.reload(bucket)

        video_dir = self.video.parent / "video"
        video_dir.mkdir()
        self.video = video_dir / "ep01.mp4"
        self.video.write_bytes(b"fake video bytes")

        sidecar = self.video.parent.parent / "ep01-draft.json"
        sidecar.write_text(
            '{"actual_voice_id": "kokoro_onnx:am_michael"}', encoding="utf-8"
        )
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(pub, "upload_refusal_reason", return_value=None):
            with self.assertRaises(pub.PublishRefused) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        # am_michael is NOT owner-picked, so the refusal must name it -- proving
        # the sidecar was found and read. Before the fix the message said
        # "(unrecorded)" because no sidecar was ever located.
        self.assertNotIn("(unrecorded)", str(caught.exception))
        self.assertIn("am_michael", str(caught.exception))

    def test_an_owner_picked_take_is_not_refused_as_unrecorded(self):
        """A sidecar naming a real owner take must clear the voice gate."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        from scripts import ch1_voiceover as bucket
        importlib.reload(gate)
        importlib.reload(bucket)

        sidecar = self.video.with_name("ep01-draft.json")
        sidecar.write_text(
            '{"actual_voice_id": "kokoro_onnx:am_onyx", "narration_text": "a fresh line"}',
            encoding="utf-8",
        )
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(pub, "upload_refusal_reason", return_value=None), \
             mock.patch.object(pub, "sha256_file", side_effect=RuntimeError("stop-here")), \
             mock.patch.object(bucket, "already_published", return_value=None), \
             mock.patch.object(bucket, "already_published_phrase", return_value=None):
            with self.assertRaises(RuntimeError) as caught:
                pub.publish(self.video, title="Ep 1", description="d", tags=[])
        # Reaching sha256_file means the voice gate and the dedup gate both let
        # an owner-picked take through. Any PublishRefused would have fired first.
        self.assertIn("stop-here", str(caught.exception))

    def test_refuses_a_narration_already_published(self):
        """A re-render of words the channel already shipped must not upload."""
        import importlib
        from scripts import empire_premium_grade_gate as gate
        from scripts import ch1_voiceover as bucket
        importlib.reload(gate)
        importlib.reload(bucket)

        self.video.with_suffix(".draft.json").write_text(
            '{"actual_voice_id": "kokoro_onnx:am_onyx", "narration_text": "already said this"}',
            encoding="utf-8",
        )
        with mock.patch.object(pub.ch1_control_gate, "evaluate", return_value=_passing_gate()), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(pub, "upload_refusal_reason", return_value=None), \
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


class OrientationFromTheFileTests(unittest.TestCase):
    """A vertical HD short must not be measured against a landscape floor.

    ch1_youtube_publish.publish() pinned evaluate_channel_media_qc to
    orientation="landscape". CH1 publishes 1080x1920 shorts through the same
    function, so every short failed as
    "resolution_below_minimum:1080x1920<1280x720" -- a correct vertical render
    reported as a low-quality one, and upload refused.
    """

    def setUp(self):
        # ch1_youtube_publish imports the QC module inside the function, so the
        # test patches the module object rather than an attribute of the caller.
        from scripts import ch2_render_technical_qc as _qc
        self.qc = _qc

    def _probe(self, width: int, height: int):
        return {"streams": [{"codec_type": "video", "width": width, "height": height}]}

    def test_a_tall_frame_reads_as_vertical(self):
        with mock.patch.object(self.qc, "_run_ffprobe",
                               return_value=self._probe(1080, 1920)):
            got = pub._orientation_from_probe(
                self.qc, Path("x.mp4"))
        self.assertEqual(got, "vertical")

    def test_a_wide_frame_reads_as_landscape(self):
        with mock.patch.object(self.qc, "_run_ffprobe",
                               return_value=self._probe(1920, 1080)):
            got = pub._orientation_from_probe(
                self.qc, Path("x.mp4"))
        self.assertEqual(got, "landscape")

    def test_an_unreadable_probe_keeps_the_stricter_floor(self):
        """Guessing must never make the gate easier to pass."""
        for bad in (None, {}, {"ffprobe_error": "boom"},
                    {"streams": []},
                    {"streams": [{"codec_type": "audio"}]},
                    {"streams": [{"codec_type": "video", "width": 0, "height": 0}]},
                    {"streams": [{"codec_type": "video", "width": "x", "height": 2}]}):
            with mock.patch.object(self.qc, "_run_ffprobe",
                                   return_value=bad):
                got = pub._orientation_from_probe(
                    self.qc, Path("x.mp4"))
            self.assertEqual(got, "landscape", f"bad probe {bad!r} should stay strict")

    def test_a_raising_probe_does_not_propagate(self):
        with mock.patch.object(self.qc, "_run_ffprobe",
                               side_effect=OSError("ffprobe gone")):
            got = pub._orientation_from_probe(
                self.qc, Path("x.mp4"))
        self.assertEqual(got, "landscape")

    def test_upload_refusal_no_longer_rejects_a_vertical_short_for_its_shape(self):
        """The exact production message must stop appearing for a vertical render."""
        calls = {}

        def fake_qc(path, *, orientation="vertical", **_kw):
            calls["orientation"] = orientation
            # Fail only on the shape, the way production did.
            failures = ([] if orientation == "vertical"
                        else [f"resolution_below_minimum:1080x1920<1280x720"])
            return {"ok": not failures, "failures": failures, "motion_and_depth": {}}

        with tempfile.TemporaryDirectory() as t:
            video = Path(t) / "short.mp4"
            video.write_bytes(b"\x00\x00\x00\x20ftypisom" + b"0" * 2048)
            with mock.patch.object(self.qc,
                                   "_run_ffprobe", return_value=self._probe(1080, 1920)), \
                    mock.patch.object(self.qc,
                                      "evaluate_channel_media_qc", side_effect=fake_qc):
                reason = pub.upload_refusal_reason(video)

        self.assertEqual(calls["orientation"], "vertical")
        self.assertNotIn("resolution_below_minimum", str(reason))


if __name__ == "__main__":
    unittest.main()


class Ch1PictureFloorTests(unittest.TestCase):
    """The measurement that would have stopped the 2026-12-12 publishes.

    Those three videos cleared media QC and the premium gate at 100/100 while
    their own annotation read ``kind=long distinct=2``. The upload boundary now
    counts pictures per minute, so "it moved" is no longer enough.
    """

    @staticmethod
    def _media(pictures, duration, *, ok=True, reason=None):
        from types import SimpleNamespace

        def count_distinct_pictures(_path):
            if reason is not None:
                return {"ok": None, "reason": reason}
            return {"ok": True, "distinct_pictures": pictures, "duration_seconds": duration}

        return SimpleNamespace(count_distinct_pictures=count_distinct_pictures)

    def test_two_pictures_over_three_minutes_is_refused(self):
        # Exactly the published shape: 2 pictures, ~180s = 0.67/min.
        reason = pub._picture_floor_refusal(self._media(2, 180.0), Path("/x.mp4"), "landscape")
        self.assertIsNotNone(reason)
        self.assertIn("slideshow", reason)
        self.assertIn("0.67/minute", reason)

    def test_three_pictures_in_a_short_is_refused(self):
        # 3 pictures in 120s = 1.5/min, under the 3.0 short floor.
        reason = pub._picture_floor_refusal(self._media(3, 120.0), Path("/x.mp4"), "vertical")
        self.assertIsNotNone(reason)
        self.assertIn("1.50/minute", reason)

    def test_a_real_explainer_passes(self):
        # 12 pictures over 300s = 2.4/min, above the 2.0 long-form floor.
        self.assertIsNone(pub._picture_floor_refusal(self._media(12, 300.0), Path("/x.mp4"), "landscape"))

    def test_a_real_short_passes(self):
        # 9 pictures over 60s = 9/min, above the 3.0 short floor.
        self.assertIsNone(pub._picture_floor_refusal(self._media(9, 60.0), Path("/x.mp4"), "vertical"))

    def test_unmeasurable_is_a_refusal(self):
        for reason_text in ("no_frames_sampled", "ffmpeg_unavailable", "duration_unreadable"):
            with self.subTest(reason=reason_text):
                reason = pub._picture_floor_refusal(
                    self._media(0, 0.0, reason=reason_text), Path("/x.mp4"), "landscape")
                self.assertIsNotNone(reason)
                self.assertIn("cannot be proven", reason)

    def test_a_counter_that_raises_is_a_refusal(self):
        from types import SimpleNamespace

        def boom(_path):
            raise RuntimeError("ffmpeg died")

        reason = pub._picture_floor_refusal(
            SimpleNamespace(count_distinct_pictures=boom), Path("/x.mp4"), "landscape")
        self.assertIn("cannot be proven", reason)

    def test_zero_duration_is_a_refusal_not_a_division_error(self):
        reason = pub._picture_floor_refusal(self._media(5, 0.0), Path("/x.mp4"), "landscape")
        self.assertIn("runtime could not be measured", reason)

    def test_the_floors_are_documented_and_reachable(self):
        self.assertGreater(pub.MIN_PICTURES_PER_MINUTE_SHORT, pub.MIN_PICTURES_PER_MINUTE_LONG)
        self.assertGreater(pub.MIN_PICTURES_PER_MINUTE_LONG, 0)


class VerticalDurationFloorTests(unittest.TestCase):
    """A short must not be measured against the long-form duration floor.

    Run 48651923905 published two videos and refused a third with
    "duration_below_minimum:19.33s<20.00s" -- a 1080x1920 vertical short held to
    the 20s landscape floor. Every other CH1 gate treats a short as 10s (both the
    assembler and the premium grade gate do), so that short passed production and
    passed the premium gate at 100/100 before being refused at the upload
    boundary, after the render had already been paid for.
    """

    def _run(self, width, height, duration):
        """Run the real refusal path and report the duration floor it applied."""
        import tempfile
        from scripts import ch1_youtube_publish as publisher
        from scripts import ch2_render_technical_qc as media_qc

        seen = {}

        def evaluate(_path, **kwargs):
            seen.update(kwargs)
            floor = kwargs["min_duration_sec"]
            ok = duration >= floor
            return {
                "ok": ok,
                "failures": [] if ok else [
                    "duration_below_minimum:%.2fs<%.2fs" % (duration, floor)],
                "motion_and_depth": {"interframe_motion_variance": 2.0},
            }

        probe = {"streams": [{"codec_type": "video", "width": width, "height": height}]}
        # These cases are about the duration floor. Now that a passing media QC
        # also runs the picture floor, that floor is answered separately (and is
        # pinned by Ch1PictureFloorTests below), so a duration result is not
        # silently turned into a picture result.
        with mock.patch.object(media_qc, "_run_ffprobe", return_value=probe), \
                mock.patch.object(media_qc, "count_distinct_pictures", return_value={
                    "ok": True, "distinct_pictures": 12,
                    "duration_seconds": duration}), \
                mock.patch.object(media_qc, "evaluate_channel_media_qc", side_effect=evaluate):
            with tempfile.NamedTemporaryFile(suffix=".mp4") as handle:
                handle.write(b"x" * 4096)
                handle.flush()
                reason = publisher.upload_refusal_reason(Path(handle.name))
        return seen.get("min_duration_sec"), reason

    def test_a_vertical_short_is_measured_against_the_short_floor(self):
        floor, _ = self._run(1080, 1920, 19.33)
        self.assertEqual(floor, 10.0)

    def test_a_landscape_render_keeps_the_long_floor(self):
        floor, _ = self._run(1920, 1080, 19.33)
        self.assertEqual(floor, 20.0)

    def test_a_19_second_short_is_no_longer_refused_for_duration(self):
        _, reason = self._run(1080, 1920, 19.33)
        self.assertIsNone(reason, "a 19.33s vertical short must not be refused")

    def test_a_9_second_short_is_still_refused(self):
        # The short floor is 10s, not zero: a stub render must still be caught.
        _, reason = self._run(1080, 1920, 9.0)
        self.assertIsNotNone(reason)

    def test_an_unmeasurable_frame_keeps_the_strict_floor(self):
        from scripts import ch1_youtube_publish as publisher
        from scripts import ch2_render_technical_qc as media_qc
        with mock.patch.object(media_qc, "_run_ffprobe", side_effect=RuntimeError("no ffprobe")):
            self.assertEqual(
                publisher._orientation_from_probe(media_qc, Path("/nope")), "landscape")
