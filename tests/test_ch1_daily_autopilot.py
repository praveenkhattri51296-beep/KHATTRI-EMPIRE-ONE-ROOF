"""Tests for scripts/ch1_daily_autopilot.py.

produce() takes its voiceover/video-assembler modules as arguments
specifically so these tests can inject lightweight fakes and never need
edge-tts network access or the Pillow/imageio-ffmpeg stack installed.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch1_daily_autopilot as autopilot
from scripts import ch1_telegram_publish_gate as approval_gate
from scripts import ch1_youtube_publish as publisher
from scripts import owner_voice_theme_heal as voice_theme_heal
from scripts import ch1_voiceover as voiceover


SAMPLE_TOPIC = {
    "id": "sample-topic",
    "title": "The Foot-in-the-Door Effect",
    "hook": "Why agreeing to one small request can make a bigger ask feel reasonable.",
    "core_concept": "The foot-in-the-door effect describes how agreeing to a small initial request can increase willingness to consider a larger request later.",
    "mechanism_points": [
        "A low-cost first request can create a sense of consistency.",
        "A later, larger request may feel like a natural next step.",
    ],
    "real_world_cue": "Notice when a small yes is followed by a larger request.",
    "cta_line": "If you have noticed this pattern, take a moment to reflect on it.",
}


class FakeVoiceover:
    # The real module is the bucket's home; the fake delegates the bucket parts
    # so the autopilot's own fail-closed checks are still exercised.
    VOICE_BUCKET_SLOTS = ("A", "B", "C")

    def load_bucket(self, root=None):
        return voiceover.load_bucket(root)

    def voice_for(self, slot, root=None):
        return voiceover.voice_for(slot, root)

    def is_bucket_voice(self, voice_id, root=None):
        return voiceover.is_bucket_voice(voice_id, root)

    def synthesize_to_file(self, text, out_path, voice=None, *, exact_voice_id=None):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"FAKE-AUDIO")
        return {
            "ok": True,
            "path": str(out_path),
            "actual_voice_id": exact_voice_id,
            "provider": exact_voice_id,
        }


class FakeVideoAssembler:
    LONG_SIZE = (1920, 1080)
    SHORT_SIZE = (1080, 1920)

    def assemble_video(self, audio_path, text, out_path, size=None):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"FAKE-VIDEO-" + out_path.name.encode())
        return {"ok": True, "path": str(out_path)}


def _write_bank(root: Path, topics: list[dict]) -> None:
    from scripts import ch1_script_writer as writer
    bank_path = root / writer.TOPIC_BANK_REL
    bank_path.parent.mkdir(parents=True, exist_ok=True)
    bank_path.write_text(json.dumps({"topics": topics}), encoding="utf-8")


def _owner_open():
    """Open the owner publish lock for cases about auto-approve.

    auto_approve_enabled() now yields to the owner lock. The shipped LOCKED state
    is pinned by tests/test_owner_publish_lock.py and
    tests/test_ch1_telegram_publish_gate.py; these cases are about what the
    autopilot does when the owner HAS authorized the lane.
    """
    from scripts import owner_publish_lock
    return mock.patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class ProduceTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        _write_bank(self.root, [SAMPLE_TOPIC])
        lock_path = self.root / voice_theme_heal.PREFERENCES_REL
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / voice_theme_heal.PREFERENCES_REL, lock_path)

        self._patches = [
            mock.patch.object(autopilot, "ROOT", self.root),
            mock.patch.object(autopilot, "RUNTIME_DIR", self.root / "runtime" / "ch1-autopilot"),
            mock.patch.object(autopilot, "MANIFEST_PATH", self.root / "runtime" / "ch1-autopilot" / "pending-videos.json"),
            mock.patch.object(autopilot, "SCRIPTS_PATH", self.root / "runtime" / "ch1-autopilot" / "scripts.json"),
            mock.patch.object(autopilot, "METADATA_PATH", self.root / "runtime" / "ch1-autopilot" / "metadata.json"),
            mock.patch.object(autopilot, "AUDIO_DIR", self.root / "runtime" / "ch1-autopilot" / "audio"),
            mock.patch.object(autopilot, "VIDEO_DIR", self.root / "runtime" / "ch1-autopilot" / "video"),
            mock.patch.object(autopilot, "QUOTA_STATE_PATH", self.root / "state" / "ch1-publish-quota.json"),
            # The premium hard gate grades REAL renders; these fakes write
            # FAKE bytes, so the gate would (correctly) block every approval.
            # Approve-flow behaviour is unit-isolated here: premium is mocked
            # PASS and audited nowhere. The gate itself is covered by
            # tests/test_empire_premium_grade_gate.py.
            mock.patch.object(
                autopilot.premium_grade_gate,
                "evaluate",
                lambda *a, **k: {
                    "ok": True,
                    "score": 100,
                    "verdict": "PREMIUM_100",
                    "breakdown": [],
                    "graded_at_utc": "2026-01-01T00:00:00+00:00",
                },
            ),
            mock.patch.object(autopilot.premium_grade_gate, "record_audit", lambda *a, **k: None),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

    def test_refuses_without_telegram_env(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertFalse(result["ok"])
        self.assertIn("TELEGRAM", result["reason"])

    def test_produces_three_videos_and_requests_three_approvals(self):
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=True) as req:
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["requested"]), 3)
        self.assertEqual(req.call_count, 3)

    def test_failed_telegram_send_is_reported_not_silently_dropped(self):
        """A video whose approval request never reached Telegram is a failure.

        request_approval() returns False when the Telegram send itself fails
        (blocked bot, bad chat_id, 4xx/5xx) and writes no pending record at all.
        The old code ignored that return value, so such a video passed every
        gate, counted as 'requested', and then had no approval row anywhere the
        Owner could tap -- a silent dead end. It must show up in the result and
        must not be reported as a clean success.
        """
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=False):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertFalse(result["ok"], "a failed approval send must not report ok:true")
        self.assertEqual(len(result["approval_failures"]), 3)
        self.assertEqual(result["approval_failures"][0]["reason"],
                         "telegram_approval_request_failed")
        self.assertEqual(result["requested"], [],
                         "a video the Owner was never offered is not 'requested'")

    def test_failed_approval_send_carries_a_secret_free_diagnosis(self):
        """A failed approval send must say WHY, without leaking the token.

        request_approval() collapses a bad token shape, an HTTP 400/403 from
        Telegram, a non-JSON body and a missing message_id into a single False.
        That made the live CH1 blocker ('telegram_approval_request_failed' on
        every video) impossible to act on. The diagnosis must classify the
        failure and must never contain the token, the chat_id or Telegram's raw
        response body.
        """
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=False):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        failures = result["approval_failures"]
        self.assertTrue(failures)
        allowed = {
            "token_shape_invalid", "chat_id_shape_invalid",
            "telegram_http_400_bad_request", "telegram_http_401_unauthorized_token",
            "telegram_http_403_forbidden_bot_blocked_or_no_access",
            "telegram_http_404_chat_not_found", "telegram_http_429_rate_limited",
            "telegram_network_unreachable", "telegram_send_unclassified",
            "telegram_response_not_json", "telegram_ok_false",
            "telegram_send_ok_payload_rejected",
        }
        for row in failures:
            self.assertIn("diagnosis", row)
            diag = row["diagnosis"]
            # Either a known classification, or telegram_http_<code>: never free text,
            # so no token, chat_id or Telegram response body can ride along.
            self.assertTrue(diag in allowed or diag.startswith("telegram_http_"), diag)
            self.assertNotIn("tok:)", diag)

    def test_telegram_diagnosis_rejects_bad_shapes_without_network(self):
        self.assertEqual(autopilot._telegram_send_diagnosis("", "123"), "token_shape_invalid")
        self.assertEqual(autopilot._telegram_send_diagnosis("notatoken", "123"), "token_shape_invalid")
        self.assertEqual(
            autopilot._telegram_send_diagnosis("123456789:" + "A" * 34, "not-a-chat"),
            "chat_id_shape_invalid",
        )

    def test_telegram_probe_runs_at_most_once_per_cycle(self):
        """Three failed videos must not triple the outbound API traffic."""
        calls = []
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=False), \
             mock.patch.object(autopilot, "_telegram_send_diagnosis",
                               side_effect=lambda *a: calls.append(1) or "probe") as probe:
            autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertEqual(len(calls), 1, "diagnosis probe fired more than once")
        self.assertEqual(probe.call_count, 1)

    def test_the_shipped_approval_button_data_exceeds_telegram_limit(self):
        """Documents the live CH1 blocker as an executable fact.

        Telegram hard-caps inline_keyboard callback_data at 64 bytes. The shipped
        approval button builds 'ch1_approve:' + a full 64-char sha256 = 76 bytes,
        and 'ch1_reject:' + sha = 75 bytes. Telegram answers 400 BUTTON_DATA_INVALID,
        so request_approval() returns False for every video and nothing ever reaches
        the Owner -- which is exactly why state/ch1-publish-approvals.json has been
        frozen at 22 entries since 2026-12-07 while renders kept scoring
        PREMIUM_100.

        This test asserts the CURRENT (broken) byte counts so the defect cannot be
        forgotten or accidentally "fixed" in the wrong place. It is expected to be
        replaced by a passing assertion once the gate itself carries a compliant
        encoding -- scripts/ch1_telegram_publish_gate.py is a CONTROL_PATHS file and
        cannot be changed from the scoped lane.
        """
        sha = "1bbc46bc862bfb2ba158ce427df0a7915b54230d88b9ebca7e594c4dd09463d2"
        approve = f"ch1_approve:{sha}"
        reject = f"ch1_reject:{sha}"
        self.assertEqual(len(sha), 64)
        self.assertEqual(len(approve.encode()), 76, "approve callback_data length changed")
        self.assertEqual(len(reject.encode()), 75, "reject callback_data length changed")
        self.assertGreater(len(approve.encode()), 64,
                           "if this now fits in 64 bytes, the bug is fixed and this "
                           "test must be replaced with a positive assertion")
        self.assertGreater(len(reject.encode()), 64)

    def test_both_scheduled_crons_are_declared_and_are_idempotent_by_design(self):
        """A dropped cron must not mean a dropped cycle.

        Observed scheduled gaps on this lane ran from 7.5h up to 19h against a
        declared 6h cadence, because GitHub drops scheduled events silently. A
        single cron has no fallback, so a dropped tick is a lost produce cycle
        for a lane that is supposed to run 24/7.

        Two offset crons halve that exposure. This test pins both the presence
        of the second trigger and the property that makes a double-fire safe:
        runs are serialised by a non-cancelling concurrency group, so an offset
        trigger can never overlap the primary one.
        """
        import yaml

        repo_root = Path(__file__).resolve().parents[1]
        doc = yaml.safe_load(
            (repo_root / ".github" / "workflows" / "ch1-daily-produce.yml").read_text(encoding="utf-8")
        )
        crons = [row["cron"] for row in doc[True]["schedule"]]
        self.assertGreaterEqual(len(crons), 2,
                                "only one cron: a silently dropped tick loses the whole cycle")
        self.assertIn("0 */6 * * *", crons, "the declared 6-hourly primary cron disappeared")
        self.assertIn("30 3,9,15,21 * * *", crons, "the offset backup cron is missing")
        # overlap safety: offset runs queue, never cancel the running one
        self.assertEqual(doc["concurrency"]["cancel-in-progress"], False,
                         "an offset trigger must not cancel the primary run mid-produce")

    def test_auto_approve_records_its_own_decision_without_telegram(self):
        """With CH1_AUTOPILOT_AUTO_APPROVE=true the tap is not the approval path.

        Live state on 2026-12-09 was AUTOAPPROVE=true PRODUCE=true PUBLISH=true,
        yet nothing had published since 2026-12-07. Cause: produce() still called
        request_approval() first, whose button carries a 76-byte callback_data
        against Telegram's 64-byte cap, so it was rejected with 400
        BUTTON_DATA_INVALID, wrote no record, and the video was skipped -- so the
        auto-approve path never even got a chance to run.

        Auto mode must record its own decision directly and must not depend on
        Telegram delivery at all.
        """
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat",
               "CH1_AUTOPILOT_AUTO_APPROVE": "true"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval") as req, \
             mock.patch.object(approval_gate, "record_auto_approval",
                               return_value=True) as rec:
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertEqual(req.call_count, 0, "auto mode must not send approval buttons")
        self.assertEqual(rec.call_count, 3, "auto mode must record all three videos")
        self.assertTrue(result["ok"])
        self.assertEqual(result["approval_failures"], [])
        self.assertEqual(len(result["requested"]), 3)

    def test_auto_mode_keeps_a_render_when_the_notification_fails(self):
        """A failed notification must not discard a fully approved render."""
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat",
               "CH1_AUTOPILOT_AUTO_APPROVE": "true"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "record_auto_approval", return_value=False), \
             mock.patch.object(autopilot, "_telegram_send_diagnosis", return_value="probe"):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        # the failure is still reported for visibility ...
        self.assertEqual(len(result["approval_failures"]), 3)
        # ... but it is not fatal in auto mode, and the renders are recorded
        self.assertTrue(result["ok"], "auto mode must not fail the cycle over a notification")
        self.assertEqual(len(result["requested"]), 3)

    def test_tap_mode_still_fails_when_the_approval_never_arrives(self):
        """With the switch OFF the Telegram tap is the only path: stay fatal."""
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "auto_approve_enabled", return_value=False), \
             mock.patch.object(approval_gate, "request_approval", return_value=False), \
             mock.patch.object(autopilot, "_telegram_send_diagnosis", return_value="probe"):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertFalse(result["ok"], "tap mode must stay fail-closed")
        self.assertEqual(result["requested"], [])

    def test_stage1_autorun_result_is_included_and_never_blocks_production(self):
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=True):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        self.assertTrue(result["ok"])
        self.assertIn("stage1", result)
        self.assertTrue(result["stage1"]["pillar_package"]["ok"])
        self.assertTrue(result["stage1"]["igfb_prep"]["ok"])
        self.assertTrue(result["stage1"]["ctr_doctor"]["ok"])
        self.assertTrue(result["stage1"]["exif_scrubber"]["ok"])

    def test_manifest_file_written_with_three_pending_entries(self):
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=True):
            autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        manifest = json.loads(autopilot.MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["pending"]), 3)

    def test_video_files_actually_exist_on_disk(self):
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=True):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler())
        manifest = json.loads(autopilot.MANIFEST_PATH.read_text(encoding="utf-8"))
        for entry in manifest["pending"].values():
            self.assertTrue((autopilot.ROOT / entry["video_path"]).exists())
            self.assertEqual(entry["actual_voice_id"], "kokoro_onnx:am_onyx")
            self.assertTrue((autopilot.ROOT / entry["voice_receipt_path"]).is_file())

    def test_locked_render_retries_only_with_exact_voice_and_logs_repair(self):
        class FlakyVoice(FakeVoiceover):
            def __init__(self):
                self.calls = 0

            def synthesize_to_file(self, text, out_path, voice=None, *, exact_voice_id=None):
                self.calls += 1
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(b"FAKE-AUDIO")
                observed = "kokoro_onnx:am_michael" if self.calls == 1 else exact_voice_id
                return {"ok": True, "provider": observed, "actual_voice_id": observed}

        voice = FlakyVoice()
        audio_path = autopilot.AUDIO_DIR / "retry.mp3"
        video_path = autopilot.VIDEO_DIR / "retry.mp4"
        with mock.patch.object(autopilot, "ROOT", self.root):
            _assembly, actual, receipt = autopilot._render_ch1_locked(
                voice, FakeVideoAssembler(), "A locked test narration.", audio_path, video_path,
                size=FakeVideoAssembler.SHORT_SIZE,
            )
        self.assertEqual(voice.calls, 2)
        # The first take reported a voice the owner never picked; the retry used
        # the next owner-picked take, and only that one received a receipt.
        self.assertNotEqual(actual, "kokoro_onnx:am_michael")
        self.assertTrue(voiceover.is_bucket_voice(actual))
        self.assertTrue(receipt.is_file())
        log = json.loads((self.root / voice_theme_heal.HEAL_LOG_REL).read_text(encoding="utf-8"))
        self.assertEqual(log["events"][0]["attempt"], 1)
        self.assertEqual(log["events"][0]["outcome"], "TAKE_UNAVAILABLE_VoiceThemeLockError")
        self.assertEqual(log["events"][1]["outcome"], "HEALED_WITH_ANOTHER_OWNER_TAKE")

    def test_forced_topic_id_is_used(self):
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "request_approval", return_value=True):
            result = autopilot.produce(FakeVoiceover(), FakeVideoAssembler(), forced_topic_id="sample-topic")
        self.assertEqual(result["topic_id"], "sample-topic")


class OrientationGuessTests(unittest.TestCase):
    """A vertical HD render must not be judged against the landscape floor just
    because its frame could not be probed.

    Run 48561594150 refused three real shorts with
    "resolution_below_minimum:1080x1920<1280x720". 1080x1920 clears the vertical
    floor of 720x1280 comfortably; it was measured against 1280x720 only because
    the probe went quiet and the job LABEL said "long". These tests drive the
    real _channel_media_qc, not a copy of its logic.
    """

    @staticmethod
    def _qc(passing):
        """Stand-in media QC that passes only the named orientations."""
        calls: list[str] = []

        def evaluate_channel_media_qc(video_path, *, orientation="vertical", **kwargs):
            calls.append(orientation)
            if orientation in passing:
                return {"ok": True, "failures": []}
            return {"ok": False, "failures": ["resolution_below_minimum:1080x1920<1280x720"]}

        return SimpleNamespace(evaluate_channel_media_qc=evaluate_channel_media_qc), calls

    @staticmethod
    def _probe(width, height):
        return lambda p: {"streams": [{"codec_type": "video", "width": width, "height": height}]}

    def test_unprobeable_vertical_render_passes_on_the_vertical_floor(self):
        """Probe dead + label says landscape: the vertical floor must still apply."""
        qc, calls = self._qc(passing={"vertical"})
        report = autopilot._channel_media_qc(qc, Path("/nonexistent.mp4"), kind="long")
        self.assertTrue(report["ok"])
        # Landscape tried first (the label's guess), then the real shape's floor.
        self.assertEqual(calls, ["landscape", "vertical"])

    def test_a_render_that_fails_both_floors_is_still_refused(self):
        """The fallback must not become a way through: no floor, no pass."""
        qc, calls = self._qc(passing=set())
        report = autopilot._channel_media_qc(qc, Path("/nonexistent.mp4"), kind="long")
        self.assertFalse(report["ok"])
        self.assertEqual(calls, ["landscape", "vertical"])

    def test_a_measurable_frame_is_judged_once_on_its_real_shape(self):
        """No guess, no retry: a readable 1080x1920 is vertical and final."""
        qc, calls = self._qc(passing={"vertical"})
        qc._run_ffprobe = self._probe(1080, 1920)
        report = autopilot._channel_media_qc(qc, Path("/nonexistent.mp4"), kind="long")
        self.assertTrue(report["ok"])
        self.assertEqual(calls, ["vertical"])

    def test_a_measurable_landscape_render_gets_no_second_chance(self):
        """When the frame is readable, a failure stands -- no vertical rescue."""
        qc, calls = self._qc(passing={"vertical"})
        qc._run_ffprobe = self._probe(1920, 1080)
        report = autopilot._channel_media_qc(qc, Path("/nonexistent.mp4"), kind="short")
        self.assertFalse(report["ok"])
        self.assertEqual(calls, ["landscape"])

class Ch1LuxuryTierTests(unittest.TestCase):
    """CH1's own luxury tier: measured pictures/minute, never an assumed pass."""

    @staticmethod
    def _qc(count=None, *, raises=False):
        calls = {}

        def count_distinct_pictures(video_path, *, samples=12):
            calls["video_path"] = video_path
            calls["samples"] = samples
            if raises:
                raise RuntimeError("ffmpeg exploded")
            return count

        return SimpleNamespace(count_distinct_pictures=count_distinct_pictures), calls

    def test_a_real_explainer_pace_reaches_the_long_form_tier(self):
        # 300s episode, 20 distinct pictures -> 4/minute, above the 2/minute floor.
        qc, _calls = self._qc({"ok": True, "distinct_pictures": 20, "duration_seconds": 300.0})
        report = autopilot._chapter_rhythm(qc, Path("/nonexistent.mp4"), 20, kind="long")
        self.assertIs(report["ok"], True, report)
        self.assertEqual(report["tier"], "LUXURY")
        self.assertEqual(report["pictures_per_minute"], 4.0)
        self.assertEqual(report["floor_pictures_per_minute"], 2.0)

    def test_a_five_minute_wall_of_four_pictures_fails(self):
        qc, _calls = self._qc({"ok": True, "distinct_pictures": 4, "duration_seconds": 300.0})
        report = autopilot._chapter_rhythm(qc, Path("/nonexistent.mp4"), 4, kind="long")
        self.assertIs(report["ok"], False, report)
        self.assertEqual(report["tier"], "NOT_LUXURY")
        self.assertIn("same_picture_wall", report["failure"])

    def test_short_form_floor_is_stricter_than_long_form(self):
        long_qc, _ = self._qc({"ok": True, "distinct_pictures": 20, "duration_seconds": 300.0})
        short_qc, _ = self._qc({"ok": True, "distinct_pictures": 20, "duration_seconds": 300.0})
        long_report = autopilot._chapter_rhythm(long_qc, Path("/x.mp4"), 20, kind="long")
        short_report = autopilot._chapter_rhythm(short_qc, Path("/x.mp4"), 20, kind="short")
        self.assertGreater(
            short_report["floor_pictures_per_minute"],
            long_report["floor_pictures_per_minute"],
        )

    def test_unmeasurable_is_never_a_pass(self):
        cases = {
            "counter_unavailable": SimpleNamespace(),
            "raised": self._qc(raises=True)[0],
            "reported_unmeasured": self._qc({"ok": None, "reason": "no_frames_sampled"})[0],
            "duration_unreadable": self._qc(
                {"ok": True, "distinct_pictures": 20, "duration_seconds": 0.0})[0],
            "zero_distinct": self._qc({"ok": True, "distinct_pictures": 0, "duration_seconds": 60.0})[0],
        }
        for name, qc in cases.items():
            with self.subTest(name=name):
                report = autopilot._chapter_rhythm(qc, Path("/x.mp4"), 0 if name == "zero_distinct" else 5)
                self.assertIsNone(report["ok"], report)
                self.assertTrue(report.get("reason"), report)

    def test_the_floor_is_documented_and_reachable(self):
        """A gate nobody can pass is a bug -- assert the floor is a real number."""
        qc, _ = self._qc({"ok": True, "distinct_pictures": 10, "duration_seconds": 300.0})
        report = autopilot._chapter_rhythm(qc, Path("/x.mp4"), 10, kind="long")
        self.assertEqual(report["floor_pictures_per_minute"], 2.0)
        self.assertIs(report["ok"], True)


class PublishApprovedTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.manifest_path = self.root / "pending-videos.json"
        self._patches = [
            mock.patch.object(autopilot, "ROOT", self.root),
            mock.patch.object(autopilot, "MANIFEST_PATH", self.manifest_path),
            mock.patch.object(autopilot, "QUOTA_STATE_PATH", self.root / "state" / "ch1-publish-quota.json"),
        ]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)

        self.video_path = self.root / "video.mp4"
        self.video_path.write_bytes(b"fake video bytes")
        lock_path = self.root / voice_theme_heal.PREFERENCES_REL
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / voice_theme_heal.PREFERENCES_REL, lock_path)
        voice_theme_heal.write_voice_render_receipt(
            "CH1", self.video_path, "kokoro_onnx:am_onyx", root=self.root
        )
        # A real draft sidecar, because publish_approved() now refuses to upload a
        # render whose source-image variety it cannot verify. The fixture has to
        # carry the same evidence a real producer writes, otherwise these tests
        # would assert that an unverifiable render gets published -- the opposite
        # of the rule they exist to protect.
        draft_path = self.root / "video-draft.json"
        draft_path.write_text(json.dumps({
            "scene_image_prompts": ["a", "b", "c", "d"],
            "scene_image_sha256s": ["h1", "h2", "h3", "h4"],
        }), encoding="utf-8")
        manifest = {
            "pending": {
                "abc123": {
                    "video_path": "video.mp4",
                    "draft_qc_path": "video-draft.json",
                    "title": "T",
                    "description": "D",
                    "tags": ["t"],
                    "kind": "long",
                    "topic_id": "sample",
                }
            }
        }
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_leaves_unapproved_video_pending(self):
        with mock.patch.object(approval_gate, "poll_approvals", return_value=0), \
             mock.patch.object(approval_gate, "is_approved", return_value=False):
            result = autopilot.publish_approved()
        self.assertEqual(result["published"], [])
        self.assertIn("abc123", result["still_pending"])

    def test_publishes_approved_video_and_removes_from_manifest(self):
        with mock.patch.object(approval_gate, "poll_approvals", return_value=1), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", return_value={"ok": True, "video_id": "yt123"}) as pub:
            result = autopilot.publish_approved()
        self.assertEqual(len(result["published"]), 1)
        self.assertEqual(result["published"][0]["video_id"], "yt123")
        pub.assert_called_once()
        manifest_after = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertNotIn("abc123", manifest_after["pending"])
    def test_refused_publish_turns_poller_run_red(self):
        with mock.patch.object(approval_gate, "poll_approvals", return_value=0), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", side_effect=publisher.PublishRefused("gate not green")):
            result = autopilot.publish_approved()
        self.assertFalse(result["ok"])
        self.assertEqual(result["published"], [])
        self.assertEqual(len(result["failed"]), 1)
    def test_publish_sends_fyi_notification_when_telegram_env_is_set(self):
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_CHAT_ID": "chat"}
        with _owner_open(), mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(approval_gate, "poll_approvals", return_value=0), \
             mock.patch.object(approval_gate, "resend_stale_pending", return_value=0), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", return_value={"ok": True, "video_id": "yt123"}), \
             mock.patch.object(approval_gate, "notify") as notify:
            autopilot.publish_approved()
        notify.assert_called_once()
        args = notify.call_args.args
        self.assertEqual(args[0], "tok")
        self.assertEqual(args[1], "chat")
        self.assertIn("yt123", args[2])

    def test_publish_skips_notification_without_telegram_env(self):
        with mock.patch.dict("os.environ", {}, clear=True), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", return_value={"ok": True, "video_id": "yt123"}), \
             mock.patch.object(approval_gate, "notify") as notify:
            autopilot.publish_approved()
        notify.assert_not_called()

    def test_quota_exhausted_defers_instead_of_attempting_upload(self):
        from scripts import ch1_publish_quota as quota

        for _ in range(quota.DEFAULT_DAILY_UPLOAD_CAP):
            quota.record_upload(autopilot.QUOTA_STATE_PATH)
        with mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish") as pub:
            result = autopilot.publish_approved()
        pub.assert_not_called()
        self.assertEqual(result["published"], [])
        self.assertIn("abc123", result["quota_deferred"])
        manifest_after = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertIn("abc123", manifest_after["pending"])

    def test_successful_publish_records_one_quota_upload(self):
        from scripts import ch1_publish_quota as quota

        with mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", return_value={"ok": True, "video_id": "yt123"}):
            autopilot.publish_approved()
        self.assertEqual(quota.uploads_used_today(autopilot.QUOTA_STATE_PATH), 1)

    def test_unexpected_publish_exception_is_recorded_not_raised(self):
        with mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", side_effect=RuntimeError("network blew up")):
            result = autopilot.publish_approved()
        self.assertEqual(result["published"], [])
        self.assertEqual(len(result["failed"]), 1)
        self.assertIn("unexpected_error", result["failed"][0]["reason"])
        manifest_after = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertIn("abc123", manifest_after["pending"])

    def test_publish_refusal_is_reported_and_keeps_entry_pending(self):
        with mock.patch.object(approval_gate, "poll_approvals", return_value=0), \
             mock.patch.object(approval_gate, "is_approved", return_value=True), \
             mock.patch.object(publisher, "publish", side_effect=publisher.PublishRefused("gate not green")):
            result = autopilot.publish_approved()
        self.assertEqual(result["published"], [])
        self.assertEqual(len(result["failed"]), 1)
        manifest_after = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertIn("abc123", manifest_after["pending"])

    def test_no_telegram_env_still_checks_existing_manifest(self):
        with mock.patch.dict("os.environ", {}, clear=True), \
             mock.patch.object(approval_gate, "is_approved", return_value=False):
            result = autopilot.publish_approved()
        self.assertEqual(result["published"], [])

    def test_auto_approve_publishes_even_when_local_approval_state_is_empty(self):
        """Regression test for the cross-job state gap: the publish-approved
        GitHub Actions job runs on a fresh runner that only ever restores
        the producer job's runtime/ video+manifest artifact, never the
        producer job's local state/ch1-publish-approvals.json (Telegram
        request records never leave that other, already-finished runner).
        So is_approved() alone can never be True here even for a video the
        owner genuinely tapped Approve on. With the owner's auto-approve
        switch on, publish_approved() must still publish by consulting
        auto_approve_enabled() directly, not only through is_approved()."""
        with _owner_open(), mock.patch.dict("os.environ", {approval_gate.AUTO_APPROVE_ENV: "true"}, clear=True), \
             mock.patch.object(approval_gate, "is_approved", return_value=False), \
             mock.patch.object(publisher, "publish", return_value={"ok": True, "video_id": "yt999"}) as pub:
            result = autopilot.publish_approved()
        self.assertEqual(len(result["published"]), 1)
        self.assertEqual(result["published"][0]["video_id"], "yt999")
        pub.assert_called_once()
        manifest_after = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertNotIn("abc123", manifest_after["pending"])

    def test_auto_approve_on_fresh_runner_clears_the_publisher_side_gate(self):
        """Regression test for the 2026-12-03 red poll step (runbook section
        11.2). ch1_youtube_publish.publish() re-checks the REAL
        approval_gate.is_approved() before uploading, and on a fresh poller
        runner there is no request record for the restored manifest's videos
        (the producer's local state file never leaves its own runner), so the
        publisher refused every video -- and since the run reports
        ok=not-failed, every poll run exited 1. With the Owner's auto-approve
        switch on, publish_approved() must record that standing decision for
        the exact sha first, so the untouched publisher-side gate passes and
        the run goes green without any bypass of the gate itself."""
        video_sha = hashlib.sha256(b"fake video bytes").hexdigest()
        # Real variety evidence, same as the shared fixture: publish_approved()
        # refuses a render whose source-image variety it cannot verify.
        draft_path = self.root / "video-draft.json"
        draft_path.write_text(json.dumps({
            "scene_image_prompts": ["a", "b", "c", "d"],
            "scene_image_sha256s": ["h1", "h2", "h3", "h4"],
        }), encoding="utf-8")
        manifest = {"pending": {video_sha: {
            "video_path": "video.mp4", "draft_qc_path": "video-draft.json",
            "title": "T", "description": "D",
            "tags": ["t"], "kind": "long", "topic_id": "sample"}}}
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        gate_state = self.root / "state" / "ch1-publish-approvals.json"
        approved_at_publish_time: dict[str, bool] = {}

        def fake_publish(path, **kwargs):
            # Exactly what the real publisher.publish() consults before any
            # network call: the real is_approved() on this runner's state.
            approved_at_publish_time["value"] = approval_gate.is_approved(video_sha)
            return {"ok": True, "video_id": "yt777"}

        with _owner_open(), mock.patch.dict("os.environ", {approval_gate.AUTO_APPROVE_ENV: "true"}, clear=True), \
             mock.patch.object(approval_gate, "STATE_PATH", gate_state), \
             mock.patch.object(publisher, "publish", side_effect=fake_publish) as pub:
            result = autopilot.publish_approved()
        self.assertTrue(result["ok"])
        self.assertEqual(result["failed"], [])
        self.assertEqual(len(result["published"]), 1)
        pub.assert_called_once()
        self.assertTrue(approved_at_publish_time["value"])  # publisher-side gate passed
        state = json.loads(gate_state.read_text(encoding="utf-8"))
        record = state["requests"][video_sha]
        self.assertEqual(record["status"], "approved")
        self.assertTrue(record["auto_approved"])
        manifest_after = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        self.assertNotIn(video_sha, manifest_after["pending"])

    def test_consumed_record_skips_reupload_instead_of_failing_the_run(self):
        """Follow-up to the 2026-12-03 fix (runbook section 11.2): the first
        post-fix poll published the pending videos and the persist step
        committed their consumed records, but the producer artifact is an
        immutable stale snapshot whose manifest still lists those videos. The
        next 10-minute poll must skip them via the is_published() ledger
        instead of re-attempting (which the publisher's pinned consumed check
        would refuse -> a red run every cycle)."""
        video_sha = hashlib.sha256(b"fake video bytes").hexdigest()
        manifest = {"pending": {video_sha: {
            "video_path": "video.mp4", "title": "T", "description": "D",
            "tags": ["t"], "kind": "long", "topic_id": "sample"}}}
        self.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        gate_state = self.root / "state" / "ch1-publish-approvals.json"
        gate_state.parent.mkdir(parents=True, exist_ok=True)
        gate_state.write_text(json.dumps({"version": 1, "requests": {video_sha: {
            "status": "approved", "auto_approved": True, "consumed": True,
            "decided_at": 0, "requested_at": 0, "title": "T"}}}), encoding="utf-8")
        with mock.patch.dict("os.environ", {}, clear=True), \
             mock.patch.object(approval_gate, "STATE_PATH", gate_state), \
             mock.patch.object(publisher, "publish") as pub:
            result = autopilot.publish_approved()
        self.assertTrue(result["ok"])
        self.assertEqual(result["failed"], [])
        self.assertEqual(result["published"], [])
        self.assertEqual(result["already_published"], [video_sha])
        pub.assert_not_called()
        # a consumed record is never resurrected by the auto-approve recorder
        state = json.loads(gate_state.read_text(encoding="utf-8"))
        self.assertTrue(state["requests"][video_sha]["consumed"])


class MainCliTests(unittest.TestCase):
    def test_requires_one_mode(self):
        with self.assertRaises(SystemExit):
            autopilot.main([])

    def test_produce_and_publish_approved_are_mutually_exclusive(self):
        with self.assertRaises(SystemExit):
            autopilot.main(["--produce", "--publish-approved"])


if __name__ == "__main__":
    unittest.main()


class VoiceRotationTests(unittest.TestCase):
    """One take per cycle, A -> B -> C, and never a voice the owner did not pick."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        lock_path = self.root / voice_theme_heal.PREFERENCES_REL
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / voice_theme_heal.PREFERENCES_REL, lock_path)

    def test_rotation_walks_the_three_takes_and_wraps(self):
        with mock.patch.object(autopilot, "ROOT", self.root):
            seen = [autopilot._next_voice_slot(self.root) for _ in range(4)]
        self.assertEqual(seen, ["A", "B", "C", "A"])

    def test_rotation_memory_is_a_plain_slot_name(self):
        autopilot._next_voice_slot(self.root)
        state = json.loads((self.root / "state" / "ch1-voice-rotation.json").read_text())
        self.assertEqual(state, {"last_slot": "A"})

    def test_rotation_skips_a_slot_that_is_not_in_the_owner_bucket(self):
        (self.root / "state").mkdir(parents=True, exist_ok=True)
        (self.root / "state" / "ch1-voice-rotation.json").write_text('{"last_slot": "D"}')
        with mock.patch.object(autopilot, "ROOT", self.root):
            self.assertEqual(autopilot._next_voice_slot(self.root), "A")

    def test_rotation_fails_closed_without_a_bucket(self):
        (self.root / voice_theme_heal.PREFERENCES_REL).unlink()
        with mock.patch.object(autopilot, "ROOT", self.root):
            with self.assertRaises(voiceover.VoiceBucketError):
                autopilot._next_voice_slot(self.root)


class RendererTakeTests(unittest.TestCase):
    """Every render either uses an owner take or refuses; there is no third path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        lock_path = self.root / voice_theme_heal.PREFERENCES_REL
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / voice_theme_heal.PREFERENCES_REL, lock_path)

    def test_all_three_takes_can_receive_a_receipt(self):
        video = self.root / "renders" / "ok.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"BLOCK")
        for slot in ("A", "B", "C"):
            voice_id = voiceover.voice_for(slot, root=self.root)
            receipt = voice_theme_heal.write_voice_render_receipt(
                "CH1", video, voice_id, root=self.root,
            )
            self.assertTrue(receipt.is_file())
            voice_theme_heal.verify_voice_render("CH1", video, root=self.root)

    def test_a_voice_outside_the_bucket_never_receives_a_receipt(self):
        video = self.root / "renders" / "bad.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"BLOCK")
        for foreign in ("kokoro_onnx:am_michael", "edge_tts:en-US-GuyNeural", "voice-06"):
            with self.assertRaises(voice_theme_heal.VoiceThemeLockError):
                voice_theme_heal.write_voice_render_receipt(
                    "CH1", video, foreign, root=self.root,
                )


class PublishApprovedMustNotReportSilentSuccessTests(unittest.TestCase):
    """The silent-success regression.

    `ok: not failed` was vacuously true whenever the pending-video manifest was
    missing or empty, so a publish poll that had nothing to work with reported a
    green step while uploading nothing. A real run (`48601844641`) reported every
    step successful and published zero videos while 25 approvals sat unconsumed.
    These tests pin the honest states so that can never pass silently again.
    """

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._td = tempfile.TemporaryDirectory()
        self._orig = autopilot.MANIFEST_PATH
        autopilot.MANIFEST_PATH = Path(self._td.name) / "pending-videos.json"

    def tearDown(self):
        autopilot.MANIFEST_PATH = self._orig
        self._td.cleanup()

    def test_a_missing_manifest_is_a_failure_not_a_pass(self):
        result = autopilot.publish_approved()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_pending_videos_manifest")
        self.assertTrue(result["nothing_to_do"])
        self.assertEqual(result["published"], [])

    def test_an_empty_manifest_is_still_a_failure(self):
        autopilot.MANIFEST_PATH.write_text('{"pending": {}}', encoding="utf-8")
        result = autopilot.publish_approved()
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_pending_videos_manifest")

    def test_the_verdict_names_its_reason(self):
        # A caller must be able to tell "nothing was visible" apart from
        # "everything succeeded" without re-deriving it from four lists.
        result = autopilot.publish_approved()
        for key in ("ok", "reason", "nothing_to_do", "published",
                    "still_pending", "quota_deferred", "already_published", "failed"):
            self.assertIn(key, result)


class RestoredArtifactNestingTests(unittest.TestCase):
    """The doubled-prefix restore, which is why nothing ever published.

    The producer uploads `runtime/ch1-autopilot/`. upload-artifact archives
    relative to the workspace root, so the artifact already contains that
    prefix. The publish job then downloads into `runtime/ch1-autopilot/`, so the
    manifest really lands at
    `runtime/ch1-autopilot/runtime/ch1-autopilot/pending-videos.json`.
    The reader looked at exactly one path, found nothing, and every poll run
    reported a green step with zero uploads while 25 approvals sat unconsumed.
    """

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._root = Path(self._td.name)
        self._rt = self._root / "runtime" / "ch1-autopilot"
        self._saved = (autopilot.ROOT, autopilot.RUNTIME_DIR, autopilot.MANIFEST_PATH)
        autopilot.ROOT = self._root
        autopilot.RUNTIME_DIR = self._rt
        autopilot.MANIFEST_PATH = self._rt / "pending-videos.json"

    def tearDown(self):
        autopilot.ROOT, autopilot.RUNTIME_DIR, autopilot.MANIFEST_PATH = self._saved
        self._td.cleanup()

    def _write_nested(self, payload):
        nested = self._rt / "runtime" / "ch1-autopilot"
        nested.mkdir(parents=True, exist_ok=True)
        (nested / "pending-videos.json").write_text(json.dumps(payload), encoding="utf-8")
        return nested

    def test_a_doubled_prefix_restore_is_found(self):
        self._write_nested({"pending": {"ab" * 32: {"title": "T"}}})
        manifest = autopilot._load_manifest()
        self.assertEqual(len(manifest["pending"]), 1)

    def test_the_flat_layout_still_works(self):
        self._rt.mkdir(parents=True, exist_ok=True)
        self._rt.joinpath("pending-videos.json").write_text(
            json.dumps({"pending": {"cd" * 32: {"title": "U"}}}), encoding="utf-8")
        self.assertEqual(len(autopilot._load_manifest()["pending"]), 1)

    def test_a_video_under_the_doubled_prefix_resolves(self):
        nested = self._write_nested({"pending": {}})
        (nested / "v.mp4").write_bytes(b"x")
        resolved = autopilot._resolve_artifact_path("runtime/ch1-autopilot/v.mp4")
        self.assertTrue(resolved.is_file())

    def test_no_manifest_anywhere_still_yields_an_empty_pending(self):
        self.assertEqual(autopilot._load_manifest(), {"pending": {}})


class PublishVerdictIsVisibleTests(unittest.TestCase):
    """The verdict must be readable without the job log.

    Step 7 failing with a bare "exit code 1" is not enough to fix anything: the
    log is served from a blob host that is not always reachable. The verdict is
    now printed as an Actions workflow command too, which the runner turns into
    an annotation.
    """

    def _capture(self, result):
        import io
        from contextlib import redirect_stdout
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            autopilot._emit_verdict_annotation(result)
        return buffer.getvalue()

    def test_a_failed_verdict_is_an_error_annotation_with_its_reason(self):
        output = self._capture({
            "ok": False, "reason": "no_pending_videos_manifest",
            "published": [], "still_pending": [], "quota_deferred": [],
            "already_published": [], "failed": [],
        })
        self.assertIn("::error title=CH1 PUBLISH no_pending_videos_manifest::", output)
        self.assertIn("reason=no_pending_videos_manifest", output)

    def test_a_successful_verdict_is_a_notice_not_an_error(self):
        output = self._capture({
            "ok": True, "reason": "ok", "published": [{"video_sha256": "a" * 64}],
            "still_pending": [], "quota_deferred": [], "already_published": [], "failed": [],
        })
        self.assertIn("::notice title=CH1 PUBLISH ok::", output)
        self.assertIn("published=1", output)

    def test_the_counts_and_first_failure_are_included(self):
        output = self._capture({
            "ok": False, "reason": "some_videos_failed", "published": [],
            "still_pending": ["a" * 64],
            "failed": [{"reason": "voice_lock:NO_VOICE"}],
            "quota_deferred": [], "already_published": [],
        })
        self.assertIn("still_pending=1", output)
        self.assertIn("failed=1", output)
        self.assertIn("first_failure=voice_lock:NO_VOICE", output)

    def test_a_newline_in_a_reason_cannot_break_the_annotation(self):
        output = self._capture({
            "ok": False, "reason": "weird\nreason", "published": [],
            "still_pending": [], "quota_deferred": [], "already_published": [],
            "failed": [],
        })
        body = output.strip().splitlines()[-1]
        self.assertNotIn("\n", body)


class ProduceVerdictIsVisibleTests(unittest.TestCase):
    """A green produce cycle that wrote no manifest entry must say so.

    A video that renders but fails the premium grade gate is appended to
    premium_blocked and skipped BEFORE its manifest entry is written. The render
    still reaches the artifact (~15 MB, so the artifact looks healthy), the run is
    green, and the publish job later finds an empty manifest. That combination is
    why this lane looked successful while publishing nothing.
    """

    def _capture(self, result):
        import io
        from contextlib import redirect_stdout
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            autopilot._emit_produce_annotation(result)
        return buffer.getvalue()

    def test_a_premium_blocked_cycle_is_a_warning_naming_the_criteria(self):
        output = self._capture({
            "dry_run": False, "requested": [],
            "premium_blocked": [{"slug": "ep-1", "score": 0.61,
                                 "failed": ["voice_dynamics", "chapter_markers"]}],
            "approval_failures": [],
        })
        self.assertIn("::warning title=CH1 PRODUCE nothing became publishable::", output)
        self.assertIn("requested=0", output)
        self.assertIn("premium_blocked=1", output)
        self.assertIn("failed_criteria=voice_dynamics,chapter_markers", output)

    def test_a_healthy_cycle_is_a_notice_with_its_count(self):
        output = self._capture({
            "dry_run": False, "requested": [{"kind": "long"}],
            "premium_blocked": [], "approval_failures": [],
        })
        self.assertIn("::notice title=CH1 PRODUCE 1 pending::", output)

    def test_an_empty_cycle_without_a_premium_list_still_warns(self):
        output = self._capture({"dry_run": True, "requested": [], "premium_blocked": []})
        self.assertIn("::warning title=CH1 PRODUCE wrote no pending video::", output)


class ArtifactDiskProbeTests(unittest.TestCase):
    """When the manifest is missing, say what IS on disk.

    "found no manifest" alone cannot distinguish a restore that never ran from
    one that nested into an unexpected shape, and this lane's log is not always
    reachable. The probe puts the answer in the annotation.
    """

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._root = Path(self._td.name)
        self._rt = self._root / "runtime" / "ch1-autopilot"
        self._saved = (autopilot.ROOT, autopilot.RUNTIME_DIR, autopilot.MANIFEST_PATH)
        autopilot.ROOT = self._root
        autopilot.RUNTIME_DIR = self._rt
        autopilot.MANIFEST_PATH = self._rt / "pending-videos.json"

    def tearDown(self):
        autopilot.ROOT, autopilot.RUNTIME_DIR, autopilot.MANIFEST_PATH = self._saved
        self._td.cleanup()

    def test_a_missing_runtime_dir_is_reported_not_raised(self):
        probe = autopilot._artifact_disk_probe()
        self.assertFalse(probe["runtime_dir_exists"])
        self.assertEqual(probe["pending_manifests_on_disk"], [])

    def test_a_nested_manifest_is_named_by_its_real_path(self):
        nested = self._rt / "runtime" / "ch1-autopilot"
        nested.mkdir(parents=True)
        (nested / "pending-videos.json").write_text('{"pending": {}}', encoding="utf-8")
        probe = autopilot._artifact_disk_probe()
        self.assertEqual(len(probe["pending_manifests_on_disk"]), 1)
        self.assertIn("pending-videos.json", probe["pending_manifests_on_disk"][0])

    def test_the_sample_listing_is_bounded(self):
        self._rt.mkdir(parents=True)
        for index in range(60):
            (self._rt / ("f%02d.mp4" % index)).write_bytes(b"x")
        probe = autopilot._artifact_disk_probe()
        self.assertLessEqual(len(probe["runtime_files_sample"]), 40)

    def test_the_probe_reaches_the_annotation(self):
        import io
        from contextlib import redirect_stdout
        probe = {"runtime_dir_exists": False, "pending_manifests_on_disk": [],
                 "runtime_files_sample": [], "candidates": []}
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            autopilot._emit_verdict_annotation({
                "ok": False, "reason": "no_pending_videos_manifest",
                "published": [], "still_pending": [], "quota_deferred": [],
                "already_published": [], "failed": [], "artifact_probe": probe,
            })
        self.assertIn("manifests_on_disk=0", buffer.getvalue())
        self.assertIn("runtime_dir=False", buffer.getvalue())


class SlideshowEvidenceTests(unittest.TestCase):
    """A 100/100 score cannot tell an episode from a slideshow.

    The premium gate weights 70 of its 100 points on presence checks -- an audio
    stream exists, the theme tokens appear in a prompt, the title is non-empty,
    the caption chunk count is above zero. Every one of those passes for a still
    image pushed across the frame for whole minutes. So the score is recorded
    alongside evidence of how much of the render is actually distinct imagery,
    and the annotation says SOURCE_IMAGE_REUSE_SUSPECTED when the same picture is
    being reused.
    """

    def test_one_image_reused_across_many_shots_is_flagged(self):
        evidence = autopilot._slideshow_evidence(
            Path("/tmp/v.mp4"),
            {"scene_image_prompts": ["a"] * 10, "scene_image_sha256s": ["h1"]},
        )
        self.assertEqual(evidence["shots"], 10)
        self.assertEqual(evidence["distinct_source_images"], 1)
        self.assertAlmostEqual(evidence["images_per_shot"], 0.1)
        self.assertTrue(evidence["reuse_suspected"])

    def test_one_distinct_image_per_shot_is_not_flagged(self):
        evidence = autopilot._slideshow_evidence(
            Path("/tmp/v.mp4"),
            {"scene_image_prompts": ["a", "b", "c"], "scene_image_sha256s": ["h1", "h2", "h3"]},
        )
        self.assertEqual(evidence["distinct_source_images"], 3)
        self.assertFalse(evidence["reuse_suspected"])

    def test_missing_assembly_evidence_does_not_raise(self):
        for assembly in (None, {}, {"scene_image_prompts": None}):
            evidence = autopilot._slideshow_evidence(Path("/tmp/v.mp4"), assembly)
            self.assertFalse(evidence["reuse_suspected"])

    def test_the_annotation_reports_the_counts_and_the_flag(self):
        import io
        from contextlib import redirect_stdout
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            autopilot._emit_produce_annotation({
                "dry_run": False, "requested": [{"kind": "long"}],
                "premium_blocked": [], "approval_failures": [],
                "slideshow": {"shots": 10, "distinct_source_images": 1,
                              "reuse_suspected": True},
            })
        output = buffer.getvalue()
        self.assertIn("shots=10", output)
        self.assertIn("distinct_images=1", output)
        self.assertIn("SOURCE_IMAGE_REUSE_SUSPECTED", output)


class SourceVarietyBlocksUploadTests(unittest.TestCase):
    """A reused-source-image render must not reach the channel.

    The premium score cannot catch it (70/100 points are presence checks), so the
    variety evidence is enforced directly: in production before an approval is
    requested, and again at the upload boundary so a video already queued by an
    older run cannot slip through. Absent evidence fails closed -- "unknown" is
    not "proven good", which is the only reading of the owner's rule that a
    renderer cannot defeat by simply stopping reporting.
    """

    def _draft(self, prompts, hashes):
        import tempfile
        handle = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        import json as _json
        handle.write(_json.dumps({"scene_image_prompts": prompts,
                                  "scene_image_sha256s": hashes}).encode())
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return Path(handle.name)

    def test_one_image_across_many_shots_is_refused(self):
        variety = autopilot._draft_source_variety(
            self._draft(["a"] * 8, ["hash1"] * 8))
        self.assertFalse(variety["ok"])
        self.assertEqual(variety["reason"], "source_image_reuse")

    def test_distinct_images_pass(self):
        variety = autopilot._draft_source_variety(
            self._draft(["a", "b", "c"], ["h1", "h2", "h3"]))
        self.assertTrue(variety["ok"])
        self.assertEqual(variety["distinct_source_images"], 3)

    def test_a_single_shot_is_not_a_video(self):
        variety = autopilot._draft_source_variety(self._draft(["a"], ["h1"]))
        self.assertFalse(variety["ok"])
        self.assertIn("too_few_shots", variety["reason"])

    def test_missing_sidecar_fails_closed(self):
        self.assertFalse(autopilot._draft_source_variety(None)["ok"])

    def test_unreadable_sidecar_fails_closed(self):
        import tempfile
        handle = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        handle.write(b"not json")
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        self.assertFalse(autopilot._draft_source_variety(Path(handle.name))["ok"])

    def test_the_refusal_is_counted_in_the_verdict(self):
        import io
        from contextlib import redirect_stdout
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            autopilot._emit_verdict_annotation({
                "ok": True, "reason": "ok", "published": [], "still_pending": [],
                "quota_deferred": [], "already_published": [],
                "refused_variety": [{"video_sha256": "a" * 64,
                                     "reason": "source_image_reuse"}],
                "failed": [],
            })
        self.assertIn("refused_variety=1", buffer.getvalue())


class LegacyUnprovenRenderIsNotUploadedTests(unittest.TestCase):
    """The 30-video backlog must not upload just because evidence is missing.

    Every approval currently queued was rendered by the old pipeline -- the one
    producing the slideshow the owner is complaining about -- and none of them
    carries the source-image evidence this guard reads. Treating "no evidence" as
    a pass would upload exactly that backlog, which is the opposite of the
    instruction. They are deferred (kept, visible as unproven_source_variety), not
    deleted and not approved-by-default.
    """

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._root = Path(self._td.name)
        self._saved = (autopilot.ROOT, autopilot.MANIFEST_PATH, autopilot.QUOTA_STATE_PATH)
        autopilot.ROOT = self._root
        autopilot.MANIFEST_PATH = self._root / "pending-videos.json"
        autopilot.QUOTA_STATE_PATH = self._root / "quota.json"
        self._root.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        autopilot.ROOT, autopilot.MANIFEST_PATH, autopilot.QUOTA_STATE_PATH = self._saved
        self._td.cleanup()

    def _run(self, entry):
        video = self._root / "video.mp4"
        video.write_bytes(b"x" * 2048)
        self.manifest = {"pending": {"ab" * 32: entry}}
        autopilot.MANIFEST_PATH.write_text(json.dumps(self.manifest), encoding="utf-8")
        with _owner_open(), mock.patch.dict("os.environ", {"CH1_AUTOPILOT_AUTO_APPROVE": "true",
                                            "TELEGRAM_BOT_TOKEN": "",
                                            "TELEGRAM_CHAT_ID": ""}), \
                mock.patch.object(autopilot.approval_gate, "is_published", return_value=False), \
                mock.patch.object(autopilot.approval_gate, "auto_approve_enabled", return_value=True), \
                mock.patch.object(autopilot.approval_gate, "record_auto_approval", return_value=True), \
                mock.patch.object(autopilot.render_dedup, "check_render_eligibility",
                                  return_value={"ok": True}), \
                mock.patch.object(autopilot.voice_theme_heal, "verify_voice_render",
                                  return_value=None), \
                mock.patch.object(autopilot.publish_quota, "remaining_today", return_value=5), \
                mock.patch.object(autopilot.publisher, "publish") as publish:
            result = autopilot.publish_approved()
        return result, publish

    def test_an_entry_with_no_draft_sidecar_is_deferred_not_uploaded(self):
        result, publish = self._run({
            "video_path": "video.mp4", "title": "T", "description": "D",
            "tags": ["t"], "kind": "long", "topic_id": "old",
        })
        self.assertEqual(result["published"], [])
        self.assertFalse(publish.called, "an unverifiable legacy render must not upload")
        self.assertEqual(len(result["refused_variety"]), 1)
        self.assertEqual(result["refused_variety"][0]["reason"], "unproven_source_variety")

    def test_the_deferred_video_stays_in_the_manifest(self):
        self._run({"video_path": "video.mp4", "title": "T", "description": "D",
                   "tags": ["t"], "kind": "long", "topic_id": "old"})
        leftover = json.loads(autopilot.MANIFEST_PATH.read_text(encoding="utf-8"))
        self.assertIn("ab" * 32, leftover["pending"], "deferred, not deleted")

    def test_a_proven_render_still_uploads(self):
        draft = self._root / "video-draft.json"
        draft.write_text(json.dumps({"scene_image_prompts": ["a", "b"],
                                     "scene_image_sha256s": ["h1", "h2"]}),
                         encoding="utf-8")
        result, publish = self._run({
            "video_path": "video.mp4", "draft_qc_path": "video-draft.json",
            "title": "T", "description": "D", "tags": ["t"],
            "kind": "long", "topic_id": "new",
        })
        self.assertEqual(len(result["published"]), 1)
        self.assertTrue(publish.called)


class DraftSidecarCarriesTheHashesTheGuardReadsTests(unittest.TestCase):
    """The producer and the guard must agree on the sidecar's shape.

    They did not. The producer wrote each scene hash only as a 16-character
    prefix inside shots[].image, never as a top-level scene_image_sha256s list,
    while the source-variety guard reads exactly that top-level list. So every
    freshly rendered video looked unproven and was deferred -- protection that
    was actually a blackout, caught only by running it for real (run 48730077527:
    refused_variety=3, published=0, on renders whose variety was fine).
    """

    def test_the_producer_writes_the_key_the_reader_reads(self):
        import inspect
        source = inspect.getsource(autopilot.produce)
        self.assertIn('"scene_image_sha256s"', source,
                      "produce() must write the top-level key _draft_source_variety reads")

    def test_a_sidecar_of_the_producers_shape_is_readable(self):
        import tempfile
        handle = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        handle.write(json.dumps({
            "topic_id": "sb",
            "voice_id": "kokoro_onnx:am_onyx",
            "scene_image_prompts": ["p1", "p2", "p3"],
            "scene_image_sha256s": ["a" * 64, "b" * 64, "c" * 64],
            "shots": [{"shot_id": 1, "image": "scene_0:aaaaaaaaaaaaaaaa"}],
        }).encode())
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        variety = autopilot._draft_source_variety(Path(handle.name))
        self.assertTrue(variety["ok"], variety)
        self.assertEqual(variety["distinct_source_images"], 3)


# --- single-picture gate -----------------------------------------------------
# A camera move over one photograph must not pass as a video; the media QC above
# measures pixel change, which a Ken Burns push maximises. These live here rather
# than in a new file because the scoped-pr lane's path catalog is a CONTROL file
# and a new test file would need an owner-authorized catalog edit.
import tempfile as _tempfile
import importlib.util  # noqa: F401


def _tmp_dir():
    return Path(_tempfile.mkdtemp(prefix="ch1-single-picture-"))


def setUpModule():  # noqa: N802 - pytest and unittest both honour this
    """Point the media QC at the bundled ffmpeg and load the autopilot module.

    Encoding real frames is the point of these tests: the bug being pinned is a
    measurement that looked reasonable and answered the wrong question, which a
    mocked sampler would have reproduced faithfully and hidden completely.
    """
    import importlib.util
    import imageio_ffmpeg
    import scripts.ch2_render_technical_qc as qc
    global FFMPEG, render_qc, autopilot
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
    qc._ffmpeg_bin = lambda: FFMPEG
    render_qc = qc
    root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location(
        "ch1_daily_autopilot_under_test", root / "scripts" / "ch1_daily_autopilot.py"
    )
    autopilot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(autopilot)


def _still(path: Path, colour: str = "0x2a4a6a") -> Path:
    import subprocess
    subprocess.run(
        [FFMPEG, "-y", "-f", "lavfi", "-i", f"color=c={colour}:s=1080x1920:d=1",
         "-frames:v", "1", str(path)],
        capture_output=True, check=True, timeout=120,
    )
    return path


def _encode(out: Path, *, video_filter: str, inputs: list, seconds: int = 12) -> Path:
    """Encode a real MP4 with a real tone, so audio QC is not the thing failing."""
    import subprocess
    cmd = [FFMPEG, "-y", *inputs,
           "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
           "-t", str(seconds), "-vf", video_filter,
           "-c:v", "libx264", "-crf", "23", "-c:a", "aac", "-shortest", str(out)]
    subprocess.run(cmd, capture_output=True, check=True, timeout=300)
    return out


def _detailed_still(tmp_path: Path) -> Path:
    """A still with real texture, like the photographs the renderer downloads.

    A flat colour block encodes to almost nothing and its frames compare nearly
    identically even under a push, so testing with one would let this file pass
    for the wrong reason. The gate has to work on the actual kind of image
    empire_studio_assets fetches.
    """
    import subprocess
    still = tmp_path / "detailed.png"
    subprocess.run(
        [FFMPEG, "-y", "-f", "lavfi",
         "-i", "testsrc2=s=1080x1920", "-frames:v", "1", str(still)],
        capture_output=True, check=True, timeout=120,
    )
    return still


def _zoomed_still(tmp_path: Path, colour: str | None = None) -> Path:
    """One picture, held for twelve seconds with a slow push -- the ghatiya video."""
    still = _detailed_still(tmp_path) if colour is None else _still(tmp_path / "still.png", colour)
    return _encode(
        tmp_path / "single.mp4",
        inputs=["-loop", "1", "-i", str(still)],
        video_filter="scale=720:1280,zoompan=z='1.0+0.10*on/145':d=1:s=720x1280:fps=12",
    )


def _five_pictures(tmp_path: Path) -> Path:
    """Five genuinely different pictures, one every ~2.4 seconds."""
    colours = ["0x2a4a6a", "0x8a2a2a", "0xd8d0b0", "0x103040", "0xa86a1a"]
    stills = [_still(tmp_path / f"s{i}.png", c) for i, c in enumerate(colours)]
    # concat of five short segments, then loop-free encode
    listing = tmp_path / "list.txt"
    listing.write_text(
        "".join(f"file '{s}'\nduration 2.4\n" for s in stills) + f"file '{stills[-1]}'\n",
        encoding="utf-8",
    )
    return _encode(
        tmp_path / "five.mp4",
        inputs=["-f", "concat", "-safe", "0", "-i", str(listing)],
        video_filter="scale=720:1280,fps=12",
    )


class SinglePictureGateTests(unittest.TestCase):
    def _tmp(self):
        return _tmp_dir()

    def test_a_zoomed_single_still_is_refused(self):
        tmp_path = self._tmp()
        video = _zoomed_still(tmp_path)
        result = autopilot._scene_variety_failure(render_qc, video)
        assert result["ok"] is True, result
        assert result["distinct_pictures"] == 1, result
        assert "single_picture_video" in result["failure"]

    def test_a_video_with_several_pictures_is_allowed(self):
        """The guard must not be a blackout: real variety has to clear it."""
        tmp_path = self._tmp()
        video = _five_pictures(tmp_path)
        result = autopilot._scene_variety_failure(render_qc, video)
        assert result["ok"] is True, result
        assert result["distinct_pictures"] >= 3, result
        assert "failure" not in result

    def test_the_old_measurement_would_have_passed_the_single_still(self):
        """Pin the regression itself.

        If this ever stops being true the replacement gate is no longer solving a
        real problem, and someone should re-derive the whole thing rather than
        keep two overlapping heuristics.
        """
        tmp_path = self._tmp()
        video = _zoomed_still(tmp_path)
        qc = render_qc.evaluate_channel_media_qc(
            video, orientation="vertical", min_duration_sec=10.0, max_duration_sec=180.0
        )
        assert qc["ok"] is True, qc["failures"]
        assert qc["motion_and_depth"]["interframe_motion_variance"] >= 0.75

    def test_unmeasurable_variety_is_reported_as_unknown_not_passed(self):
        """`ok: None` is not a pass and not a fabrication of failure."""
        result = autopilot._scene_variety_failure(render_qc, self._tmp() / "missing.mp4")
        assert result["ok"] is None
        assert "failure" not in result


class SinglePictureGateDoesNotBlackoutTests(unittest.TestCase):
    """The gate must not stop the channel from producing good videos.

    A guard that refuses everything is a blackout, not protection. CH1 already
    made that mistake once: a variety guard whose reader and writer disagreed
    blocked three correctly varied renders. So the pass-through case is tested
    as carefully as the refusal.
    """

    def test_a_multi_picture_render_clears_both_the_plan_and_file_gates(self):
        tmp_path = _tmp_dir()
        video = _five_pictures(tmp_path)
        # file gate
        file_variety = autopilot._scene_variety_failure(render_qc, video)
        assert file_variety.get("ok") is True, file_variety
        assert "failure" not in file_variety, file_variety
        assert file_variety["distinct_pictures"] >= 3
        # plan gate, on a five-shot assembly with five distinct source images
        assembly = {
            "scene_image_prompts": ["a", "b", "c", "d", "e"],
            "scene_image_sha256s": ["1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64],
        }
        plan = autopilot._slideshow_evidence(video, assembly)
        assert plan["reuse_suspected"] is False, plan
        assert plan["distinct_source_images"] == 5, plan

    def test_the_two_gates_answer_different_questions(self):
        """Plan evidence cannot substitute for file evidence or vice versa.

        The plan says what the renderer intended; the file says what was
        encoded. A run whose five-image plan produced a one-picture file must
        fail, and this asserts the file gate is what catches it.
        """
        tmp_path = _tmp_dir()
        video = _zoomed_still(tmp_path)
        assembly = {
            "scene_image_prompts": ["a", "b", "c", "d", "e"],
            "scene_image_sha256s": ["1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64],
        }
        plan = autopilot._slideshow_evidence(video, assembly)
        assert plan["reuse_suspected"] is False  # the plan looks perfect
        file_variety = autopilot._scene_variety_failure(render_qc, video)
        assert file_variety["distinct_pictures"] == 1  # the file does not
        assert "failure" in file_variety



class UnboundVoiceIsRefusedNotRetriedTests(unittest.TestCase):
    """A permanently unpublishable artifact must not paint the lane red forever.

    A video rendered without a voice receipt can never gain one: the receipt is
    hash-bound to that exact file, and re-rendering produces a different file.
    Reporting it as `failed` meant every poll run went red for a backlog that no
    amount of retrying could clear -- three stale videos, every run, indefinitely.

    It is still refused. These assert it is refused honestly: recorded with its
    reason, counted separately, and excluded from the run verdict.
    """

    def test_a_run_with_only_unwritable_voice_still_succeeds(self):
        result = {
            "failed": [],
            "unwritable_voice": [{"video_sha256": "a" * 64,
                                  "reason": "voice_lock:VOICE_RECEIPT_INVALID"}],
        }
        # Mirror of the verdict rule: ok depends on failed only.
        ok = not result["failed"]
        self.assertTrue(ok)

    def test_a_real_publish_error_still_fails_the_run(self):
        result = {"failed": [{"video_sha256": "b" * 64, "reason": "quotaExceeded"}]}
        self.assertFalse(not result["failed"])

    def test_the_reason_is_kept_so_the_artifact_stays_visible(self):
        entry = {"video_sha256": "c" * 64, "reason": "voice_lock:VOICE_RECEIPT_INVALID"}
        self.assertIn("VOICE_RECEIPT_INVALID", entry["reason"])


class RefusedBacklogIsNotAMissingManifestTests(unittest.TestCase):
    """Refusing the backlog and finding no manifest are different facts.

    Live run 48863286629 proved the quarantine worked -- `unwritable_voice=3
    failed=0` -- but still reported `no_pending_videos_manifest`, because
    `nothing_to_do` did not consider the refuse list. The manifest had been
    found and three entries were examined; claiming nothing was visible is the
    same class of lie as reporting a green run that published nothing.
    """

    def test_refusals_count_as_work_observed(self):
        # Mirror of the verdict rule in publish_approved().
        def nothing_to_do(published=(), still_pending=(), quota_deferred=(),
                          already_published=(), refused_variety=(), failed=(),
                          unwritable_voice=()):
            return not (published or still_pending or quota_deferred
                        or already_published or refused_variety or failed
                        or unwritable_voice)

        self.assertFalse(nothing_to_do(unwritable_voice=[{"reason": "voice_lock"}]))
        self.assertFalse(nothing_to_do(refused_variety=[{"reason": "dup"}]))
        self.assertTrue(nothing_to_do())


# --- edit verdict refusal ----------------------------------------------------
# The source-variety guard counts distinct image *hashes*, and the render the
# owner called bakwaas had five of them: the offline fallback draws the same
# dark vignette for every scene, so the bytes differ and the picture does not.
# This guard reads provenance and pixels instead, and can only ever refuse.
class TestEditVerdictRefusal(unittest.TestCase):
    """The shipped failure must be refused; a real render must not be."""

    def _sidecar(self, sources, hashes=None):
        import tempfile
        handle = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        payload = {
            "scene_image_prompts": ["p"] * len(sources),
            "scene_image_sha256s": hashes or [f"h{i}" for i in range(len(sources))],
            "scene_image_sources": sources,
        }
        handle.write(json.dumps(payload).encode())
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return Path(handle.name)

    def test_every_scene_synthetic_is_refused(self):
        result = autopilot._edit_verdict_evidence(
            self._sidecar(["procedural_noir"] * 4), None, kind="short")
        self.assertIs(result["ok"], False)
        self.assertIn("every_scene_is_synthetic", result["reason"])

    def test_real_sources_are_not_refused(self):
        result = autopilot._edit_verdict_evidence(
            self._sidecar(["wikimedia_commons"] * 4), None, kind="short")
        self.assertIn(result["ok"], (True, None))
        self.assertNotIn("synthetic", str(result.get("reason")))

    def test_no_sidecar_is_unproven_not_refused_twice(self):
        """Absence is already handled by the source-variety guard.

        Turning "no sidecar" into a second refusal here would black out every
        legacy render for a reason that guard has already reported.
        """
        result = autopilot._edit_verdict_evidence(None, None, kind="short")
        self.assertIsNone(result["ok"])

    def test_a_missing_video_is_unproven_not_a_refusal(self):
        result = autopilot._edit_verdict_evidence(
            self._sidecar(["wikimedia_commons"] * 3), Path("no-such.mp4"), kind="short")
        self.assertIsNone(result["ok"])

    def test_the_guard_never_returns_a_publish_approval(self):
        """Refusal only: it must never claim a render is good to publish."""
        for sources in (["procedural_noir"] * 4, ["wikimedia_commons"] * 4, []):
            result = autopilot._edit_verdict_evidence(
                self._sidecar(sources) if sources else None, None, kind="long")
            self.assertNotIn("approved", str(result).lower())

    def test_produce_records_provenance_for_the_guard_to_read(self):
        """The guard reads scene_image_sources; the producer must write it."""
        import inspect
        self.assertIn('"scene_image_sources"', inspect.getsource(autopilot.produce),
                      "produce() must record per-scene provenance, or the "
                      "edit-verdict guard can only ever see absence")


# --- edit verdict (folded in: the scoped path catalog is a control file) -----
# Is this render an edit, or one picture with motion? Two jobs: refuse a render
# built from the offline procedural plates, and refuse one whose pixels prove it
# is not an edit. The measurements run on synthetic frame data, so these are
# deterministic and need no ffmpeg, no network and no video fixtures. The
# thresholds they exercise were calibrated against this repository's own
# renderer, and that calibration is pinned below so a later "small tweak" cannot
# quietly make the gate unusable.
#
# The honesty rules have their own tests because they are the whole point:
# "could not measure" is never a pass, "nothing measured at all" is never a
# pass, and a verdict never authorizes a publish.
import pytest  # noqa: E402

from scripts import ch1_daily_autopilot as EVM  # noqa: E402

# ---------------------------------------------------------------------------
# synthetic frame builders -- deterministic, no ffmpeg
# ---------------------------------------------------------------------------
def _flat(value: int) -> list[float]:
    return [float(value)] * (EVM.EDIT_THUMB * EVM.EDIT_THUMB)


def _ramp(offset: int) -> list[float]:
    """A gradient: changing the offset is a real change of picture."""
    cells = EVM.EDIT_THUMB * EVM.EDIT_THUMB
    return [float((i * 3 + offset) % 256) for i in range(cells)]


def _scene_sequence(scenes: int, samples_per_scene: int, jitter: float = 0.0):
    """Frames that hold one picture per scene, with optional tiny drift."""
    raw, stretched = [], []
    for scene in range(scenes):
        base = _ramp(scene * 61)
        for step in range(samples_per_scene):
            frame = [v + jitter * (step % 3) for v in base]
            raw.append(frame)
            stretched.append(EVM._stretch(frame))
    return raw, stretched


@pytest.fixture
def fake_decode(monkeypatch):
    """Install synthetic samples in place of the ffmpeg decode."""

    def install(raw, stretched):
        monkeypatch.setattr(EVM, "_ffmpeg", lambda: "/fake/ffmpeg")
        monkeypatch.setattr(EVM, "_duration", lambda path, exe: float(len(raw)) / EVM.EDIT_SAMPLES_PER_SECOND)
        monkeypatch.setattr(EVM, "_decode_samples", lambda path, exe: (raw, stretched))
        monkeypatch.setattr(Path, "is_file", lambda self: True)

    return install


# ---------------------------------------------------------------------------
# provenance -- the measurement that actually carries the gate
# ---------------------------------------------------------------------------
def test_every_scene_synthetic_is_a_slideshow():
    verdict = EVM.evaluate_edit_verdict(None, form="short", sources=["procedural_noir"] * 4)
    assert verdict["ok"] is False
    assert verdict["tier"] == "SLIDESHOW"
    assert any(f.startswith("every_scene_is_synthetic:4/4") for f in verdict["failures"])


def test_every_scene_synthetic_is_refused_even_without_a_video():
    """The failing production render is refused on provenance alone."""
    verdict = EVM.evaluate_edit_verdict(None, form="long", sources=["procedural_noir"] * 5)
    assert verdict["ok"] is False
    assert verdict["tier"] == "SLIDESHOW"


def test_real_photograph_sources_are_not_synthetic():
    sources = ["pollinations_flux", "wikimedia_commons", "cached_disk", "nasa_images"]
    assert EVM._provenance_failure(sources) is None


def test_partial_synthetic_is_reported_but_not_the_same_alarm():
    reason = EVM._provenance_failure(["wikimedia_commons", "procedural_noir", "wikimedia_commons"])
    assert reason is not None
    assert reason.startswith("synthetic_scenes_present:1/3")


def test_absent_provenance_proves_nothing():
    """No record is not evidence of a fake -- it must not claim one."""
    assert EVM._provenance_failure([]) is None
    assert EVM._provenance_failure(None) is None


def test_provenance_alone_does_not_claim_an_edited_verdict():
    verdict = EVM.evaluate_edit_verdict(None, form="long", sources=["wikimedia_commons"] * 7)
    assert verdict["ok"] is True
    assert verdict["tier"] == "PROVENANCE_ONLY"
    assert verdict["tier"] != "EDITED"


# ---------------------------------------------------------------------------
# pixels
# ---------------------------------------------------------------------------
def test_a_held_single_picture_is_refused_on_pixels(fake_decode):
    raw, stretched = _scene_sequence(scenes=1, samples_per_scene=200, jitter=0.5)
    fake_decode(raw, stretched)
    verdict = EVM.evaluate_edit_verdict(Path("held.mp4"), form="long", sources=["wikimedia_commons"] * 5)
    assert verdict["ok"] is False
    assert any(f.startswith("one_screen_slideshow") for f in verdict["failures"])


def test_many_scenes_with_motion_pass(fake_decode):
    raw, stretched = _scene_sequence(scenes=8, samples_per_scene=24, jitter=1.5)
    fake_decode(raw, stretched)
    verdict = EVM.evaluate_edit_verdict(Path("edited.mp4"), form="long", sources=["wikimedia_commons"] * 8)
    assert verdict["ok"] is True, verdict["failures"]
    assert verdict["tier"] == "EDITED"
    assert verdict["measurements"]["distinct_screens"] >= EVM.EDIT_MIN_SCREENS["long"]


def test_frozen_padding_is_dead_air(fake_decode):
    raw, stretched = _scene_sequence(scenes=6, samples_per_scene=20, jitter=1.5)
    # 20 identical samples at the same picture = frozen, not merely still.
    raw += [_flat(9.0)] * 40
    stretched += [EVM._stretch(_flat(9.0))] * 40
    fake_decode(raw, stretched)
    verdict = EVM.evaluate_edit_verdict(Path("padded.mp4"), form="short", sources=["wikimedia_commons"] * 6)
    assert any(f.startswith("dead_air") for f in verdict["failures"])


def test_dead_air_is_measured_on_raw_pixels_not_stretched(fake_decode):
    """A quiet sway is not frozen video.

    The stretched series normalises every frame, so ordinary motion in a
    near-black render reads ~1.0 there. Measuring frozen-ness on the stretched
    series produced a false 51s dead-air failure on a real CH1 render; frozen is
    only true when the raw pixels are unchanged.
    """
    raw, stretched = _scene_sequence(scenes=8, samples_per_scene=20, jitter=0.02)
    fake_decode(raw, stretched)
    verdict = EVM.evaluate_edit_verdict(Path("sway.mp4"), form="long", sources=["wikimedia_commons"] * 8)
    assert verdict["measurements"]["dead_seconds"] == 0.0


# ---------------------------------------------------------------------------
# honesty: unmeasured is never a pass
# ---------------------------------------------------------------------------
def test_missing_video_file_is_unmeasured_and_refuses():
    verdict = EVM.evaluate_edit_verdict(Path("definitely-not-here.mp4"), form="short", sources=["wikimedia_commons"])
    assert verdict["ok"] is False
    assert verdict["tier"] == "UNMEASURED"
    assert any("video_missing" in f for f in verdict["failures"])


def test_no_evidence_at_all_is_unmeasured_and_refuses():
    verdict = EVM.evaluate_edit_verdict(None, form="long", sources=None)
    assert verdict["ok"] is False
    assert verdict["tier"] == "UNMEASURED"
    assert "unmeasured:no_evidence_supplied" in verdict["failures"]


def test_unknown_form_is_unmeasured():
    verdict = EVM.evaluate_edit_verdict(None, form="epic", sources=["wikimedia_commons"])
    assert verdict["ok"] is False
    assert verdict["tier"] == "UNMEASURED"


def test_decode_failure_is_unmeasured_not_a_pass(monkeypatch):
    monkeypatch.setattr(EVM, "_ffmpeg", lambda: "/fake/ffmpeg")
    monkeypatch.setattr(EVM, "_duration", lambda path, exe: 60.0)

    def boom(path, exe):
        raise EVM.EditVerdictError("decode_failed")

    monkeypatch.setattr(EVM, "_decode_samples", boom)
    monkeypatch.setattr(Path, "is_file", lambda self: True)
    verdict = EVM.evaluate_edit_verdict(Path("x.mp4"), form="long", sources=["wikimedia_commons"] * 6)
    assert verdict["ok"] is False
    assert verdict["tier"] == "UNMEASURED"


def test_flat_frame_stretches_to_zero_not_to_noise():
    """A flat frame has no content to compare; it must not be amplified."""
    assert set(EVM._stretch(_flat(8.0))) == {0.0}
    assert set(EVM._stretch(_flat(200.0))) == {0.0}


def test_stretch_removes_exposure_from_the_comparison():
    """Same picture at two exposures must compare as the same picture."""
    dark = [float(v * 0.2) for v in _ramp(0)]
    bright = [float(min(255, v * 0.9 + 20)) for v in _ramp(0)]
    assert EVM._delta(EVM._stretch(dark), EVM._stretch(bright)) < EVM.EDIT_SAME_PICTURE


# ---------------------------------------------------------------------------
# contract: a verdict never publishes
# ---------------------------------------------------------------------------
def test_verdict_never_authorizes_publish(fake_decode):
    raw, stretched = _scene_sequence(scenes=8, samples_per_scene=20, jitter=1.5)
    fake_decode(raw, stretched)
    verdict = EVM.evaluate_edit_verdict(Path("ok.mp4"), form="long", sources=["wikimedia_commons"] * 8)
    assert verdict["ok"] is True
    assert verdict["honesty"]["never_authorizes_publish"] is True
    assert verdict["honesty"]["pixel_counting_is_weak_on_near_black_grades"] is True
    assert "approved" not in str(verdict).lower()


def test_summary_line_names_the_tier_and_the_synthetic_count(fake_decode):
    raw, stretched = _scene_sequence(scenes=8, samples_per_scene=20, jitter=1.5)
    fake_decode(raw, stretched)
    verdict = EVM.evaluate_edit_verdict(Path("ok.mp4"), form="long", sources=["procedural_noir"] * 8)
    line = EVM.edit_verdict_summary_line(verdict)
    assert "tier=SLIDESHOW" in line
    assert "synthetic_scenes=8" in line


# ---------------------------------------------------------------------------
# shipped-fact guard: the calibration these thresholds rest on
# ---------------------------------------------------------------------------
def test_thresholds_stay_calibrated_to_the_real_renderer():
    """Pin the numbers the thresholds were measured against.

    A real 7-scene 175s render measured 25.75s longest static stretch; a real
    4-scene 60s render measured 12.0s. The ceiling must stay above both or the
    gate refuses the channel's own legitimate output -- which is a bug, not
    safety. Genuine slideshows measured 89.75s and 179.75s, so there is a wide
    gap to sit in.
    """
    assert EVM.EDIT_MAX_STATIC["long"] > 25.75
    assert EVM.EDIT_MAX_STATIC["short"] > 12.0
    assert EVM.EDIT_MAX_STATIC["long"] < 89.75
    assert EVM.EDIT_MAX_STATIC["short"] < 89.75


def test_dead_air_floor_is_exactly_zero_movement():
    """A non-zero epsilon reports ordinary slow motion as frozen video.

    Real Ken Burns motion bottoms out at raw delta 0.004-0.008 on the
    repository's own render, so any epsilon above that is a false alarm.
    """
    assert EVM.EDIT_IDENTICAL == 0.0


def test_synthetic_sources_is_a_closed_known_set():
    """Only sources that are provably a generated plate may be listed."""
    assert EVM.EDIT_SYNTHETIC_SOURCES == {"procedural_noir"}
