"""Regression tests verifying cross-channel anti-duplicate & strict media quality gates."""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import (
    ch1_daily_autopilot,
    ch1_metadata_builder,
    ch1_voiceover,
    ch2_render_technical_qc,
    ch3_asset_render_engine,
    ch3_live_feed,
    ch3_youtube_publish,
    owner_voice_theme_heal,
    facebook_graph_publish,
    instagram_asset_render_engine,
    instagram_content_pipeline,
    instagram_graph_publish,
    telegram_render_dedup,
    viral_caption_seo_framework,
)

ROOT = Path(__file__).resolve().parents[1]


def _owner_open():
    """Open the owner lock for cases about other gates.

    The shipped LOCKED state is pinned by tests/test_owner_publish_lock.py.
    """
    from unittest import mock as _mock
    from scripts import owner_publish_lock
    return _mock.patch.object(
        owner_publish_lock, "evaluate",
        return_value={"authorized": True, "state": "OWNER_AUTHORIZED", "reason": None},
    )


class CrossChannelQualityAndDedupTests(unittest.TestCase):
    def test_ch3_live_feed_refuses_repeat_when_all_urls_exhausted(self) -> None:
        items = [
            {"source_name": "NASA", "title": "Signal A", "url": "https://nasa.gov/a", "summary": "First brief."},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            for fname in ("ch3-content-direction.json", "ch3-voice-identity.json", "ch3-asset-rights-ledger.json"):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")

            first = ch3_live_feed.run_live(root=root, items=items, advance_rotation=True)
            self.assertTrue(first["ok"])
            second = ch3_live_feed.run_live(root=root, items=items, advance_rotation=True)
            self.assertFalse(second["ok"])
            self.assertEqual(second["reason"], "no_unseen_live_feed_items")

    def test_ch3_live_feed_also_skips_urls_already_in_telegram_render_dedup(self) -> None:
        items = [
            {"source_name": "NASA", "title": "Already Sent", "url": "https://nasa.gov/sent", "summary": "Sent."},
            {"source_name": "NASA", "title": "Fresh Item", "url": "https://nasa.gov/fresh", "summary": "Fresh."},
        ]
        sent_topic_id = hashlib.sha256(b"https://nasa.gov/sent").hexdigest()[:12]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "state").mkdir()
            (root / "state" / "telegram-render-dedup.json").write_text(
                json.dumps({"sent_renders": [{"channel": "ch3", "script_id": f"{sent_topic_id}:abc"}]}),
                encoding="utf-8",
            )
            chosen = ch3_live_feed.pick_unseen_item(items, root=root, advance_rotation=True)
            self.assertIsNotNone(chosen)
            self.assertEqual(chosen["url"], "https://nasa.gov/fresh")

    def test_ch3_and_ig_cinema_fail_closed_when_tts_unavailable(self) -> None:
        sample_draft = {
            "slot_id": "TEST-FAIL-TTS",
            "topic_id": "test-topic",
            "edition_index": 1,
            "shots": [{"shot_id": 1, "beat": "hook", "caption": "Real test line", "narration": "Real test line"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_ch3 = Path(tmp) / "ch3.mp4"
            out_ig = Path(tmp) / "ig.mp4"
            with mock.patch.object(ch3_asset_render_engine, "_ffmpeg_exe", return_value="ffmpeg"), \
                 mock.patch.object(ch3_asset_render_engine, "_ch3_synthesize_audio", return_value=(None, [(0.0, 4.0)], False, "none")):
                res_ch3 = ch3_asset_render_engine.render_ch3_cinema_short(sample_draft, out_ch3, enable_tts=True)
            self.assertFalse(res_ch3["ok"])
            self.assertEqual(res_ch3["reason"], "tts_required_but_unavailable")

            with mock.patch.object(instagram_asset_render_engine, "_ffmpeg_exe", return_value="ffmpeg"), \
                 mock.patch.object(instagram_asset_render_engine, "_synthesize_reel_audio", return_value=(None, [(0.0, 4.0)], False, "none")):
                res_ig = instagram_asset_render_engine.render_cinema_reel(sample_draft, out_ig, enable_tts=True)
            self.assertFalse(res_ig["ok"])
            self.assertEqual(res_ig["reason"], "tts_required_but_unavailable")

    def test_publishers_refuse_corrupt_video_and_persistent_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            (root / "scripts").mkdir()
            (root / "ch3" / "production").mkdir(parents=True)
            (root / "instagram" / "production").mkdir(parents=True)
            for fname in (
                "ch3-content-direction.json",
                "ch3-voice-identity.json",
                "ch3-asset-rights-ledger.json",
                "owner-khattri-priority-loyalty-charter.json",
                "owner-voice-theme-preferences.json",
                "instagram-persona-strategy.json",
            ):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")
            for sname in (
                "ch3_trend_research.py", "ch3_decision_engine.py", "ch3_quality_gate.py",
                "instagram_content_pipeline.py", "instagram_posting_automation.py", "instagram_quality_gate.py",
            ):
                (root / "scripts" / sname).write_text((ROOT / "scripts" / sname).read_text(encoding="utf-8"), encoding="utf-8")
            # The readiness gates now refuse to score a manifest whose declared
            # render is absent (2026-12-08), so these fixtures materialize the
            # file each manifest points at. Otherwise readiness -- not the
            # strict media QC this test is about -- would be the first refusal
            # and the assertions below would never be reached.
            for manifest_rel in (
                "ch3/production/first-asset-manifest.json",
                "instagram/production/first-post-manifest.json",
            ):
                manifest_doc = json.loads((ROOT / manifest_rel).read_text(encoding="utf-8"))
                declared = root / manifest_doc["video_path"]
                declared.parent.mkdir(parents=True, exist_ok=True)
                declared.write_bytes(b"rendered-fixture-bytes")
                (root / manifest_rel).write_text(
                    json.dumps(manifest_doc), encoding="utf-8"
                )

            items = [{"source_name": "NASA", "title": "Signal Z", "url": "https://nasa.gov/z", "summary": "Test summary."}]
            res = ch3_live_feed.run_live(root=root, items=items, advance_rotation=False)
            ch3_draft = root / res["draft_path"]
            ig_draft = root / "ig_draft.json"
            ig_caption_seo = viral_caption_seo_framework.build_caption_seo(
                "Instagram",
                title="Test AI Reel",
                caption="Test AI Reel with disclosed AI tools.",
            )
            ig_draft.write_text(
                json.dumps({
                    "slot_id": "IG-Z",
                    "topic_id": "ig-z",
                    "draft_placeholder": False,
                    "disclosed_as_ai": True,
                    "caption": ig_caption_seo["caption"],
                    "caption_seo": ig_caption_seo,
                    "shots": [{
                        "beat": "hook",
                        "on_screen": "A sharper creator story",
                        "caption": "A sharper creator story with clear word-synced captions.",
                        "narration": "A sharper creator story with clear word-synced captions.",
                    }],
                }),
                encoding="utf-8",
            )
            bad_video = root / "bad.mp4"
            bad_video.write_bytes(b"corrupt-tiny-video")
            owner_voice_theme_heal.write_voice_render_receipt(
                "CH3", bad_video, "kokoro_onnx:am_michael", root=root
            )

            # 1. Strict media QC refuses corrupt MP4 by default
            with _owner_open(), mock.patch.dict(os.environ, {"CH3_PUBLISH_AUTHORIZED": "true"}, clear=False):
                with self.assertRaises(ch3_youtube_publish.Ch3PublishRefused) as ctx_ch3:
                    ch3_youtube_publish.publish_video(ch3_draft, bad_video, root=root)
                self.assertIn("strict_media_qc_failed", str(ctx_ch3.exception))

            with _owner_open(), mock.patch.dict(
                os.environ,
                {"IG_PUBLISH_AUTHORIZED": "true", "IG_GRAPH_ACCESS_TOKEN": "t", "IG_BUSINESS_ACCOUNT_ID": "id"},
                clear=False,
            ):
                with self.assertRaises(instagram_graph_publish.InstagramPublishRefused) as ctx_ig:
                    instagram_graph_publish.publish_reel(ig_draft, bad_video, root=root)
                self.assertIn("strict_media_qc_failed", str(ctx_ig.exception))

            # 2. Persistent dedup blocks already-sent video SHA-256 on CH3, IG, and FB
            telegram_render_dedup.record_sent_render(
                channel="ch3", video_path=bad_video, draft_path=ch3_draft, state_path=root / "state" / "telegram-render-dedup.json"
            )
            telegram_render_dedup.record_sent_render(
                channel="instagram", video_path=bad_video, draft_path=ig_draft, state_path=root / "state" / "telegram-render-dedup.json"
            )
            with mock.patch.dict(os.environ, {"CH3_PUBLISH_AUTHORIZED": "true"}, clear=False):
                with self.assertRaises(ch3_youtube_publish.Ch3PublishRefused) as ctx_dup_ch3:
                    ch3_youtube_publish.check_preflight(ch3_draft, bad_video, root=root)
                self.assertIn("persistent_dedup_blocked", str(ctx_dup_ch3.exception))

            with _owner_open(), mock.patch.dict(
                os.environ,
                {"IG_PUBLISH_AUTHORIZED": "true", "IG_GRAPH_ACCESS_TOKEN": "t", "IG_BUSINESS_ACCOUNT_ID": "id"},
                clear=False,
            ):
                with self.assertRaises(instagram_graph_publish.InstagramPublishRefused) as ctx_dup_ig:
                    instagram_graph_publish.publish_reel(ig_draft, bad_video, root=root)
                self.assertIn("persistent_dedup_blocked", str(ctx_dup_ig.exception))

            telegram_render_dedup.record_sent_render(
                channel="facebook", video_path=bad_video, state_path=root / "state" / "telegram-render-dedup.json"
            )
            fb_variants = root / "facebook" / "production" / "variants"
            fb_variants.mkdir(parents=True, exist_ok=True)
            fb_video = fb_variants / "dedup-native.mp4"
            fb_video.write_bytes(bad_video.read_bytes())
            fb_manifest_path = fb_variants / "dedup-native.json"
            fb_manifest_path.write_text("{}\\n", encoding="utf-8")
            fb_kit_path = root / "channel-kits" / "facebook" / "kit.json"
            fb_kit_path.parent.mkdir(parents=True, exist_ok=True)
            fb_kit_path.write_text(json.dumps({
                "schema": "CHANNEL_PRODUCTION_KIT_V1",
                "channel_id": "Facebook",
                "publishing": {
                    "publisher": "scripts/facebook_graph_publish.py",
                    "default_enabled": False,
                    "owner_approved_page_binding": True,
                },
            }), encoding="utf-8")
            fb_page_copy = "Toonbaazi Facebook native release copy with a source-approved description."
            fb_seo = viral_caption_seo_framework.build_caption_seo(
                "Facebook",
                title=fb_page_copy,
                hook=fb_page_copy,
                body=fb_page_copy,
                caption=fb_page_copy,
                source_channel="CH2",
            )
            fb_row = {
                "manifest_path": "facebook/production/variants/dedup-native.json",
                "variant": {
                    "rendered_video_path": "facebook/production/variants/dedup-native.mp4",
                    "rendered_video_sha256": hashlib.sha256(fb_video.read_bytes()).hexdigest(),
                    "page_post_text": fb_page_copy,
                    "caption_seo": fb_seo,
                    "caption_seo_state": "SEO_RECOMMENDATION_ONLY_RELEASE_COPY_PRESERVED",
                },
            }
            with _owner_open(), \
                 mock.patch.object(facebook_graph_publish.facebook_crosspost_engine, "build_manifest", return_value={"eligible_count": 1}), \
                 mock.patch.object(facebook_graph_publish.facebook_posting_automation, "eligible_variants", return_value=[fb_row]), \
                 mock.patch.dict(os.environ, {"FB_PUBLISH_AUTHORIZED": "true"}, clear=False):
                with self.assertRaises(facebook_graph_publish.FacebookPublishRefused) as ctx_dup_fb:
                    facebook_graph_publish.publish_video(fb_video, root=root)
                self.assertIn("persistent_dedup_blocked", str(ctx_dup_fb.exception))

    def test_ch1_short_titles_are_unique_and_voiceover_fails_closed_without_gtts(self) -> None:
        doc = {
            "topic_id": "darvo",
            "topic_title": "DARVO",
            "long": {"kind": "long", "title": "DARVO", "narration_text": "..."},
            "shorts": [{"index": 0, "narration_text": "p1"}, {"index": 1, "narration_text": "p2"}],
        }
        topic = {
            "id": "darvo",
            "hook": "Deny, Attack, Reverse Victim and Offender.",
            "cta_line": "Name the pattern.",
            "mechanism_points": ["Deny: behavior is rejected.", "Attack: credibility is challenged."],
        }
        bundle = ch1_metadata_builder.build_metadata_bundle(doc, topic)
        self.assertNotEqual(bundle["shorts"][0]["title"], bundle["shorts"][1]["title"])
        self.assertIn("#shorts", bundle["shorts"][0]["title"])
        self.assertIn("#shorts", bundle["shorts"][1]["title"])

        async def _raise_403(*args, **kwargs):
            raise RuntimeError("403 Forbidden")

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "voice.mp3"
            with mock.patch.object(ch1_voiceover, "_synthesize", _raise_403):
                with self.assertRaises(ch1_voiceover.VoiceoverError):
                    ch1_voiceover.synthesize_to_file("Test line.", out)

    def test_studio_quality_upgrades_across_ch1_ch3_and_ig(self) -> None:
        from scripts import ch1_script_writer, empire_studio_assets

        # 1. CH1 spoken narration contains zero literal "- " markdown bullets
        topic = json.loads((ROOT / "config" / "ch1-topic-bank.json").read_text(encoding="utf-8"))["topics"][0]
        long_doc = ch1_script_writer.build_long_script(topic)
        for line in long_doc["narration_text"].splitlines():
            self.assertFalse(line.lstrip().startswith("- "), f"Bullet prefix leaked into TTS narration: {line!r}")

        # 2. CH3 live feed emits 6 clean documentary shots with image_prompt + zero robotic boilerplate
        draft = ch3_live_feed.build_ch3_draft_from_item(
            {
                "source_name": "NASA Breaking News",
                "title": "James Webb Telescope Detects Surprising Atmospheric Carbon Signature on Distant Exoplanet",
                "url": "https://nasa.gov/webb-carbon",
                "summary": "Astronomers measured unexpected methane and carbon dioxide ratios using infrared spectroscopy.",
                "edition_index": 3,
            },
        )
        self.assertGreaterEqual(len(draft["shots"]), 6)
        joined = json.dumps(draft)
        for banned in ("SOURCE:", "CORE FINDING", "PRIMARY SOURCE VERIFIED", "LOG:", "VERIFIED SOURCE LOG"):
            self.assertNotIn(banned, joined)
        for shot in draft["shots"]:
            self.assertTrue(shot.get("image_prompt"))
            self.assertTrue(shot.get("editorial_query"))

        # 3. Studio caption timing + clean display text
        cues = empire_studio_assets.build_word_timed_captions(
            "Stop paying five hundred dollars per video right now.",
            1.0,
            5.0,
            words_per_cue=3,
        )
        self.assertGreaterEqual(len(cues), 3)
        self.assertAlmostEqual(cues[0]["start"], 1.0, places=3)
        self.assertAlmostEqual(cues[-1]["end"], 5.0, places=3)
        cleaned = empire_studio_assets.clean_display_text("SOURCE: NASA Breaking News - Core Finding")
        self.assertNotIn("SOURCE:", cleaned)
        self.assertNotIn("CORE FINDING", cleaned.upper())

        # 4. Airgapped distinct neural voices across CH1 / CH3 / IG (zero invalid NeerjaExpressive)
        ig_voice = json.loads((ROOT / "config" / "instagram-voice-identity.json").read_text(encoding="utf-8"))
        self.assertNotEqual(ig_voice["tts_engine_cpu_fallback"], "en-IN-NeerjaExpressiveNeural")
        self.assertEqual(
            len({ch1_voiceover.DEFAULT_VOICE, ch3_asset_render_engine.CH3_TTS_VOICE, ig_voice["tts_engine_cpu_fallback"]}),
            3,
        )

        # 5. Verify CH3 & IG audio synthesis call synthesize_studio_speech with valid kwargs
        import inspect

        sig = inspect.signature(empire_studio_assets.synthesize_studio_speech)
        self.assertIn("exact_provider_id", sig.parameters)
        ch3_src = inspect.getsource(ch3_asset_render_engine._ch3_synthesize_audio)
        self.assertIn("exact_provider_id=exact_voice_id", ch3_src)
        self.assertIn("provider != exact_voice_id", ch3_src)
        for ch_mod, fn_name in (
            (ch3_asset_render_engine, "_ch3_synthesize_audio"),
            (instagram_asset_render_engine, "_synthesize_reel_audio"),
        ):
            src = inspect.getsource(getattr(ch_mod, fn_name))
            self.assertIn("synthesize_studio_speech", src)
            self.assertNotIn("ffmpeg_exe=", src)
            self.assertNotIn("edge_voice=", src)
            self.assertIn("edge_voices", sig.parameters)

    def test_ch1_produce_dry_run_skips_telegram_and_rotation_state(self) -> None:
        from scripts import ch1_script_writer

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            (root / "config" / "ch1-topic-bank.json").write_text(
                (ROOT / "config" / "ch1-topic-bank.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (root / "config" / "owner-voice-theme-preferences.json").write_text(
                (ROOT / "config" / "owner-voice-theme-preferences.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            class _StubVoice:
                # Bucket lookups stay REAL: the stub only fakes synthesis.
                load_bucket = staticmethod(ch1_voiceover.load_bucket)
                voice_for = staticmethod(ch1_voiceover.voice_for)
                is_bucket_voice = staticmethod(ch1_voiceover.is_bucket_voice)
                VOICE_BUCKET_SLOTS = ch1_voiceover.VOICE_BUCKET_SLOTS

                def synthesize_to_file(self, text: str, out_path: Path, voice=None, *, exact_voice_id=None):
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(b"FAKE-AUDIO")
                    return {"ok": True, "actual_voice_id": exact_voice_id, "provider": exact_voice_id}

            class _StubVideo:
                LONG_SIZE = (1920, 1080)
                SHORT_SIZE = (1080, 1920)

                def assemble_video(self, audio_path: Path, text: str, out_path: Path, size=None):
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(b"FAKE-VIDEO")
                    return {"ok": True}

            with mock.patch.object(ch1_daily_autopilot, "ROOT", root), \
                 mock.patch.object(ch1_daily_autopilot, "RUNTIME_DIR", root / "runtime" / "ch1-autopilot"), \
                 mock.patch.object(ch1_daily_autopilot, "MANIFEST_PATH", root / "runtime" / "ch1-autopilot" / "pending-videos.json"), \
                 mock.patch.object(ch1_daily_autopilot, "SCRIPTS_PATH", root / "runtime" / "ch1-autopilot" / "scripts.json"), \
                 mock.patch.object(ch1_daily_autopilot, "METADATA_PATH", root / "runtime" / "ch1-autopilot" / "metadata.json"), \
                 mock.patch.object(ch1_daily_autopilot, "AUDIO_DIR", root / "runtime" / "ch1-autopilot" / "audio"), \
                 mock.patch.object(ch1_daily_autopilot, "VIDEO_DIR", root / "runtime" / "ch1-autopilot" / "video"), \
                 mock.patch.object(ch1_daily_autopilot.premium_grade_gate, "evaluate",
                                   lambda *a, **k: {"ok": True, "score": 100, "verdict": "PREMIUM_100",
                                                    "breakdown": [], "graded_at_utc": "2026-01-01T00:00:00+00:00"}), \
                 mock.patch.object(ch1_daily_autopilot.premium_grade_gate, "record_audit", lambda *a, **k: None), \
                 mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}, clear=False):
                res = ch1_daily_autopilot.produce(_StubVoice(), _StubVideo(), dry_run=True)

            self.assertTrue(res["ok"], res)
            self.assertTrue(res["dry_run"])
            self.assertEqual(len(res["requested"]), 3)
            self.assertFalse((root / ch1_script_writer.ROTATION_STATE_REL).exists())
            self.assertFalse((root / "runtime" / "ch1-autopilot" / "pending-videos.json").exists())

    def test_instagram_pipeline_skips_topics_already_in_render_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "state").mkdir()
            for fname in ("instagram-persona-strategy.json", "instagram-topic-bank.json"):
                (root / "config" / fname).write_text((ROOT / "config" / fname).read_text(encoding="utf-8"), encoding="utf-8")
            (root / "state" / "telegram-render-dedup.json").write_text(
                json.dumps({"sent_renders": [{"channel": "instagram", "script_id": "ig-ai-workflow-01:abc"}]}),
                encoding="utf-8",
            )
            res = instagram_content_pipeline.build_daily_production_draft(root, advance_rotation=False)
            self.assertIsNotNone(res)
            self.assertNotEqual(res["topic_id"], "ig-ai-workflow-01")

    def test_workflows_enforce_dedup_and_media_qc_without_ignoring_failures(self) -> None:
        for wf_rel in (".github/workflows/ch3-daily-produce.yml", ".github/workflows/instagram-daily-produce.yml"):
            text = (ROOT / wf_rel).read_text(encoding="utf-8")
            self.assertIn("--channel-media-qc", text)
            self.assertIn("steps.render_dedup.outputs.eligible == 'true'", text)
            for line in text.splitlines():
                if "telegram_render_dedup.py --check" in line:
                    self.assertNotIn("|| true", line, f"|| true found on dedup check in {wf_rel}")

    def test_ffmpeg_rawvideo_pipes_avoid_stderr_pipe_deadlock_and_ch2_hardening(self) -> None:
        for rel in (
            "scripts/ch1_video_assembler.py",
            "scripts/ch2_2d_rig_engine.py",
            "scripts/ch3_asset_render_engine.py",
            "scripts/instagram_asset_render_engine.py",
        ):
            src = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("stderr=subprocess.PIPE", src, f"stderr=subprocess.PIPE deadlock risk in {rel}")
        ch2_src = (ROOT / "scripts/ch2_video_assembler.py").read_text(encoding="utf-8")
        self.assertIn("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", ch2_src)
        self.assertIn("_master_voice_file", ch2_src)
        self.assertIn("alt_voice", ch2_src)


class DedupAbsenceIsNotAMatchTests(unittest.TestCase):
    """CH1 refused its own second topic for nine days.

    Every draft the autopilot writes carries shots with a beat and a caption and
    no image name. The placeholder "shot_0" was treated as an image identity, and
    compute_fingerprints defaulted has_asset_identity to True whenever a shape did
    not set it, so two unrelated topics compared equal on an empty image set and
    the second one was refused as "same_base_image_reuse_blocked".

    The rule these tests pin: absence of an image identity is not a claim of
    equality, and a positional placeholder never counts as an identity.
    """

    def _state(self, td: Path) -> Path:
        sp = td / "state.json"
        sp.write_text(json.dumps({"version": 1, "sent_renders": [],
                                  "rejected_video_sha256s": [], "blocked_attempts": []}))
        return sp

    def _draft(self, td: Path, name: str, caption: str) -> Path:
        dp = td / f"{name}.json"
        dp.write_text(json.dumps({"topic_id": name,
                                  "shots": [{"shot_id": 1, "beat": "long", "caption": caption}]}))
        return dp

    def test_a_positional_placeholder_is_not_an_image_identity(self):
        self.assertTrue(telegram_render_dedup._is_positional_placeholder("shot_0"))
        self.assertTrue(telegram_render_dedup._is_positional_placeholder("SHOT-12"))
        self.assertFalse(telegram_render_dedup._is_positional_placeholder("scenes/sunset.png"))
        self.assertFalse(telegram_render_dedup._is_positional_placeholder(""))

    def test_a_draft_with_no_image_says_so_instead_of_defaulting_to_true(self):
        with tempfile.TemporaryDirectory() as t:
            td = Path(t)
            fp = telegram_render_dedup.compute_fingerprints(
                channel="ch1", draft_path=self._draft(td, "a", "one"))
        self.assertIs(fp.get("has_asset_identity"), False)
        self.assertEqual(fp["base_asset_ids"], [])

    def test_two_unrelated_topics_are_both_eligible(self):
        """The exact 2026-12-05 failure: topic two refused as a duplicate of topic one."""
        with tempfile.TemporaryDirectory() as t:
            td = Path(t)
            sp = self._state(td)
            first = self._draft(td, "triangulation-short-2", "triangulation explained")
            second = self._draft(td, "confirmation-bias-long-0", "confirmation bias explained")

            self.assertTrue(telegram_render_dedup.check_render_eligibility(
                channel="ch1", draft_path=first, state_path=sp)["ok"])
            telegram_render_dedup.record_sent_render(
                channel="ch1", draft_path=first, state_path=sp)

            verdict = telegram_render_dedup.check_render_eligibility(
                channel="ch1", draft_path=second, state_path=sp)
        self.assertTrue(verdict["ok"], f"second topic was refused: {verdict['reason']}")

    def test_a_genuine_script_repeat_is_still_blocked(self):
        """The guard must not have been loosened into always-pass."""
        with tempfile.TemporaryDirectory() as t:
            td = Path(t)
            sp = self._state(td)
            draft = self._draft(td, "same-topic", "byte identical narration")
            telegram_render_dedup.record_sent_render(channel="ch1", draft_path=draft, state_path=sp)
            verdict = telegram_render_dedup.check_render_eligibility(
                channel="ch1", draft_path=draft, state_path=sp)
        self.assertFalse(verdict["ok"])
        self.assertIn("duplicate_script", verdict["reason"])

    def test_a_known_image_reuse_is_still_blocked(self):
        """Real base-image reuse, the case the check exists for, must still fire."""
        with tempfile.TemporaryDirectory() as t:
            td = Path(t)
            sp = self._state(td)
            same = {"topic_id": "x", "shots": [{"shot_id": 1, "image": "scenes/beach.png",
                                                "caption": "one"}]}
            other = {"topic_id": "y", "shots": [{"shot_id": 1, "image": "scenes/beach.png",
                                                 "caption": "a different narration entirely"}]}
            a, b = td / "a.json", td / "b.json"
            a.write_text(json.dumps(same))
            b.write_text(json.dumps(other))
            telegram_render_dedup.record_sent_render(channel="ch1", draft_path=a, state_path=sp)
            verdict = telegram_render_dedup.check_render_eligibility(
                channel="ch1", draft_path=b, state_path=sp)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["reason"], "same_base_image_reuse_blocked")


if __name__ == "__main__":
    unittest.main()


class RejectedBaselineUnblockTests(unittest.TestCase):
    """A rejected sample must never block the re-render that rejection asked for."""

    def _state(self, verdict: str) -> dict:
        return {
            "version": 1,
            "sent_renders": [{
                "recorded_at_utc": "2026-12-05T11:40:00+00:00",
                "channel": "ch2",
                "script_id": "tb-s01e01:9b5fc3b9a947",
                "script_sha256": "9b5fc3b9a947a477af82a10fe1df9cff460f5aa798ff3d47faa15f9f4146e9d5",
                "video_sha256": "71cde553d44005ed81c4c71a0656eaee94742eb7d1a6b5406a496c6098213d45",
                "base_assets_fingerprint": "1a73752d9bb9d14e0f46ab5fe690349bdbbd3a68eefd46b8854bef98f3a4f20b",
                "neural_upgrade_fingerprint": "5cd7306f8648165f55b86b0094ff9a5f165fd4067bdeab627618b61217ca32b5",
                "quality_verdict": verdict,
            }],
            "rejected_video_sha256s": [],
            "blocked_attempts": [],
        }

    def test_rejected_prior_render_does_not_block_rerender(self) -> None:
        import tempfile
        from pathlib import Path as _Path
        dedup = importlib.import_module("scripts.telegram_render_dedup")
        ep = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
        with tempfile.TemporaryDirectory() as tmp:
            state = _Path(tmp) / "dedup.json"
            state.write_text(json.dumps(self._state("REJECTED_PRIOR_CPU_SAMPLE_BASELINE")))
            report = dedup.check_render_eligibility(
                channel="ch2", episode_dir=ep, state_path=state,
                clip_approvals_path=_Path(tmp) / "none.json", record_blocked=False)
        self.assertIs(report["eligible"], True)
        self.assertEqual(report["reason"], "unique_fresh_render")

    def test_passed_prior_render_still_blocks_identical_reuse(self) -> None:
        import tempfile
        from pathlib import Path as _Path
        dedup = importlib.import_module("scripts.telegram_render_dedup")
        ep = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
        with tempfile.TemporaryDirectory() as tmp:
            state = _Path(tmp) / "dedup.json"
            state.write_text(json.dumps(self._state("PASS")))
            report = dedup.check_render_eligibility(
                channel="ch2", episode_dir=ep, state_path=state,
                clip_approvals_path=_Path(tmp) / "none.json", record_blocked=False)
        self.assertIs(report["eligible"], False)
        self.assertIn(report["reason"], (
            "duplicate_script_and_base_image_reuse", "same_base_image_reuse_blocked"))


class UnnamedImageDraftTests(unittest.TestCase):
    """Two different topics must never fingerprint as the same render.

    CH1's autopilot drafts carry a beat and a caption and no image name; the
    still is chosen at render time. Those shots used to be indexed as
    ``shot_0``, so every unnamed-image draft shared one base assets fingerprint
    and one neural fingerprint, and the second topic ever drafted was refused as
    ``same_base_image_reuse_blocked`` forever. The lane looked healthy and could
    never ship a second video.
    """

    def _draft(self, tmp, name, topic, caption):
        path = tmp / f"{name}.json"
        path.write_text(json.dumps({
            "topic_id": topic,
            "title": caption,
            "caption": caption,
            "shots": [{"shot_id": 1, "beat": "long", "caption": caption}],
        }))
        return path

    def test_two_unnamed_image_drafts_get_different_fingerprints(self) -> None:
        import tempfile
        from pathlib import Path as _Path
        dedup = importlib.import_module("scripts.telegram_render_dedup")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = _Path(tmp)
            a = dedup.compute_fingerprints(
                channel="ch1", draft_path=self._draft(tmp, "a", "darvo-long-0", "DARVO explained."))
            b = dedup.compute_fingerprints(
                channel="ch1", draft_path=self._draft(tmp, "b", "stonewalling-long-0", "Stonewalling explained."))
        self.assertNotEqual(a["script_id"], b["script_id"])
        self.assertIs(a["has_asset_identity"], False)
        self.assertIs(b["has_asset_identity"], False)

    def test_a_different_topic_is_eligible_after_a_passed_render(self) -> None:
        import tempfile
        from pathlib import Path as _Path
        dedup = importlib.import_module("scripts.telegram_render_dedup")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = _Path(tmp)
            state = tmp / "dedup.json"
            state.write_text(json.dumps({"version": 1, "sent_renders": [], "blocked_attempts": []}))
            first = self._draft(tmp, "first", "darvo-long-0", "DARVO explained.")
            fp = dedup.compute_fingerprints(channel="ch1", draft_path=first)
            state.write_text(json.dumps({
                "version": 1,
                "sent_renders": [{
                    "recorded_at_utc": "2026-12-06T00:00:00+00:00",
                    "channel": "ch1",
                    "script_id": fp["script_id"],
                    "script_sha256": fp["script_sha256"],
                    "video_sha256": "",
                    "base_assets_fingerprint": fp["base_assets_fingerprint"],
                    "neural_upgrade_fingerprint": fp["neural_upgrade_fingerprint"],
                    "quality_verdict": "PASS",
                }],
                "blocked_attempts": [],
            }))
            second = self._draft(tmp, "second", "stonewalling-long-0", "Stonewalling explained.")
            report = dedup.check_render_eligibility(
                channel="ch1", draft_path=second, state_path=state,
                clip_approvals_path=tmp / "none.json", record_blocked=False)
        self.assertIs(report["eligible"], True, report.get("reason"))

    def test_the_same_unidentified_draft_repeated_still_blocks(self) -> None:
        import tempfile
        from pathlib import Path as _Path
        dedup = importlib.import_module("scripts.telegram_render_dedup")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = _Path(tmp)
            draft = self._draft(tmp, "same", "darvo-long-0", "DARVO explained.")
            fp = dedup.compute_fingerprints(channel="ch1", draft_path=draft)
            state = tmp / "dedup.json"
            state.write_text(json.dumps({
                "version": 1,
                "sent_renders": [{
                    "recorded_at_utc": "2026-12-06T00:00:00+00:00",
                    "channel": "ch1",
                    "script_id": fp["script_id"],
                    "script_sha256": fp["script_sha256"],
                    "video_sha256": "",
                    "base_assets_fingerprint": fp["base_assets_fingerprint"],
                    "neural_upgrade_fingerprint": fp["neural_upgrade_fingerprint"],
                    "quality_verdict": "PASS",
                }],
                "blocked_attempts": [],
            }))
            report = dedup.check_render_eligibility(
                channel="ch1", draft_path=draft, state_path=state,
                clip_approvals_path=tmp / "none.json", record_blocked=False)
        self.assertIs(report["eligible"], False)
        self.assertEqual(report["reason"], "duplicate_script_and_base_image_reuse")


class KenBurnsTravelTests(unittest.TestCase):
    """A shot must actually travel across the window the QC samples.

    The media QC samples two luma frames 0.45s apart and demands a mean delta of
    0.75. A whole scene spans one Ken Burns ramp, so with a 1.02->1.13 push 0.45s
    of travel is ~0.1% of the frame: 0.639 measured against a 0.75 floor, and
    every CH1 short refused as "low_motion_variance" (run 48593097043). These pin
    the travel, not the pixel values -- ffmpeg is absent here and a render cannot
    be heard or seen, so the assertion is on the geometry the renderer computes.
    """

    @staticmethod
    def _zoom_at(progress, shot_index=0):
        """The zoom factor render_ken_burns_frame computes, read from its source.

        The formula is read out of the real function rather than copied, so the
        test cannot drift from the renderer. Only the `zoom = ...` expression is
        evaluated, in both of its branches.
        """
        import ast
        import inspect
        import math as _math
        from scripts import empire_studio_assets as studio

        tree = ast.parse(inspect.getsource(studio.render_ken_burns_frame))
        assign = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "zoom"
        )
        node = assign.value
        if isinstance(node, ast.IfExp):
            even = (shot_index % 2) == 0
            node = node.body if even else node.orelse
        ease = 0.5 - 0.5 * _math.cos(_math.pi * progress)
        return eval(
            compile(ast.Expression(node), "<zoom>", "eval"),
            {"math": _math, "ease": ease},
        )

    def test_the_zoom_ramp_has_real_travel_within_one_sample_window(self):
        """0.45s of a scene must move the frame by a visible amount."""
        # A 0.45s window over a 30s scene is 1.5% of the ramp.
        start, end = 0.40, 0.415
        travel = abs(self._zoom_at(end) - self._zoom_at(start))
        # Measured on the two real ramps: the old 1.02->1.13 push gives 0.00248
        # in this window and was refused at 0.639/255; the 1.06->1.24 ramp gives
        # 0.00406. 0.0035 sits between them, so this pins the bug rather than
        # approximately describing it.
        self.assertGreater(travel, 0.0035,
                           f"only {travel:.5f} zoom travel in one sampled window")

    def test_the_ramp_stays_within_cinema_bounds(self):
        """Alternating shots ramp in opposite directions, never past a sane crop."""
        for shot in (0, 1, 2, 3):
            for progress in (0.0, 0.5, 1.0):
                z = self._zoom_at(progress, shot)
                # Always a real push, never a crash zoom.
                self.assertGreater(z, 1.0, f"shot {shot} p={progress} zoom {z}")
                self.assertLessEqual(z, 1.30, f"shot {shot} p={progress} zoom {z}")

    def test_alternating_shots_still_ramp_in_opposite_directions(self):
        """The direction alternation is the look of the channel, not incidental."""
        self.assertGreater(self._zoom_at(1.0, 0), self._zoom_at(0.0, 0))
        self.assertLess(self._zoom_at(1.0, 1), self._zoom_at(0.0, 1))
