"""Tests for scripts/ch1_voiceover.py -- the network call is always mocked."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import ch1_voiceover as voiceover


async def _fake_synthesize_writes_bytes(text, voice, out_path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(b"FAKE-MP3-BYTES")


async def _fake_synthesize_writes_nothing(text, voice, out_path):
    return None


class SynthesizeToFileTests(unittest.TestCase):
    def test_empty_text_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.mp3"
            with self.assertRaises(voiceover.VoiceoverError):
                voiceover.synthesize_to_file("   ", out)

    @mock.patch.object(voiceover, "_synthesize", _fake_synthesize_writes_bytes)
    def test_writes_audio_file_on_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "narration.mp3"
            result = voiceover.synthesize_to_file("Hello world.", out)
            self.assertTrue(result["ok"])
            self.assertTrue(out.exists())
            self.assertGreater(out.stat().st_size, 0)

    @mock.patch.object(voiceover, "_synthesize", _fake_synthesize_writes_nothing)
    def test_raises_if_no_audio_produced(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "narration.mp3"
            with self.assertRaises(voiceover.VoiceoverError):
                voiceover.synthesize_to_file("Hello world.", out)

    @mock.patch.object(voiceover, "_synthesize", _fake_synthesize_writes_bytes)
    def test_creates_parent_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nested" / "dir" / "narration.mp3"
            voiceover.synthesize_to_file("Hello world.", out)
            self.assertTrue(out.exists())

    def test_locked_ch1_uses_only_exact_kokoro_provider(self):
        def fake_locked(_text, out_path, *, channel, voice_override):
            self.assertEqual(channel, "ch1")
            self.assertEqual(voice_override, "am_onyx")
            out_path.write_bytes(b"x" * 2048)
            return "kokoro_onnx:am_onyx"

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(voiceover.studio, "_kokoro_synthesize", side_effect=fake_locked), \
             mock.patch.object(voiceover, "_synthesize", side_effect=AssertionError("Edge fallback forbidden")):
            out = Path(tmp) / "locked.mp3"
            result = voiceover.synthesize_to_file(
                "Locked narration.", out, exact_voice_id="kokoro_onnx:am_onyx"
            )
        self.assertEqual(result["actual_voice_id"], "kokoro_onnx:am_onyx")
        self.assertEqual(result["provider"], "kokoro_onnx:am_onyx")

    def test_locked_ch1_provider_mismatch_fails_closed_without_fallback(self):
        def fake_wrong(_text, out_path, *, channel, voice_override):
            out_path.write_bytes(b"x" * 2048)
            return "kokoro_onnx:am_michael"

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(voiceover.studio, "_kokoro_synthesize", side_effect=fake_wrong), \
             mock.patch.object(voiceover, "_synthesize", side_effect=AssertionError("Edge fallback forbidden")):
            out = Path(tmp) / "locked.mp3"
            with self.assertRaises(voiceover.VoiceoverError):
                voiceover.synthesize_to_file(
                    "Locked narration.", out, exact_voice_id="kokoro_onnx:am_onyx"
                )
            self.assertFalse(out.exists())


class SynthesizeScriptsBundleTests(unittest.TestCase):
    @mock.patch.object(voiceover, "_synthesize", _fake_synthesize_writes_bytes)
    def test_synthesizes_long_and_both_shorts(self):
        doc = {
            "topic_id": "sample",
            "long": {"narration_text": "Long narration."},
            "shorts": [
                {"index": 0, "narration_text": "Short one."},
                {"index": 1, "narration_text": "Short two."},
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "audio"
            result = voiceover.synthesize_scripts_bundle(doc, out_dir)
            self.assertIsNotNone(result["long"])
            self.assertEqual(len(result["shorts"]), 2)
            self.assertTrue(Path(result["long"]["path"]).exists())

    @mock.patch.object(voiceover, "_synthesize", _fake_synthesize_writes_bytes)
    def test_skips_shorts_with_no_narration_text(self):
        doc = {
            "topic_id": "sample",
            "long": {"narration_text": "Long narration."},
            "shorts": [{"index": 0, "narration_text": ""}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "audio"
            result = voiceover.synthesize_scripts_bundle(doc, out_dir)
            self.assertEqual(result["shorts"], [])

    @mock.patch.object(voiceover, "_synthesize", _fake_synthesize_writes_bytes)
    def test_missing_long_script_leaves_long_none(self):
        doc = {"topic_id": "sample", "shorts": []}
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "audio"
            result = voiceover.synthesize_scripts_bundle(doc, out_dir)
            self.assertIsNone(result["long"])


class MainCliTests(unittest.TestCase):
    def test_missing_mode_args_returns_error(self):
        rc = voiceover.main([])
        self.assertEqual(rc, 1)

    def test_text_file_without_out_returns_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            text_file = Path(tmp) / "t.txt"
            text_file.write_text("hi", encoding="utf-8")
            rc = voiceover.main(["--text-file", str(text_file)])
            self.assertEqual(rc, 1)

    def test_text_file_mode_end_to_end(self):
        def fake_locked(_text, out_path, *, channel, voice_override):
            out_path.write_bytes(b"x" * 2048)
            return "kokoro_onnx:am_onyx"

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(voiceover.studio, "_kokoro_synthesize", side_effect=fake_locked):
            text_file = Path(tmp) / "t.txt"
            text_file.write_text("Hello narration.", encoding="utf-8")
            out_file = Path(tmp) / "out.mp3"
            rc = voiceover.main(["--text-file", str(text_file), "--out", str(out_file)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.exists())


class VoiceRosterDerivationTests(unittest.TestCase):
    """The four CH1 voice layers are derived from the owner records, not a new file."""

    def _root(self, tmp, *, prefs=None, selected=None):
        root = Path(tmp)
        (root / "config").mkdir(parents=True, exist_ok=True)
        prefs_doc = {
            "channels": {"CH1": {"voice": {"approval_state": "OWNER_APPROVED",
                                           "owner_approved_voice_id": "kokoro_onnx:am_onyx"}}},
            "rejected_voice_ids": ["voice-06", "voice-07", "voice-08",
                                   "voice-09", "voice-10", "voice-11"],
        }
        selected_doc = {"assets": [
            {"key": key, "drive_id": f"drive-{key}", "sha256": f"sha-{key}"}
            for key in ("A_video", "A_voice", "B_video", "B_voice", "C_video", "C_voice")
        ]}
        if prefs is not None:
            prefs_doc = prefs(prefs_doc)
        if selected is not None:
            selected_doc = selected(selected_doc)
        (root / voiceover.VOICE_PREFS_REL).write_text(__import__("json").dumps(prefs_doc), encoding="utf-8")
        (root / voiceover.SELECTED_ASSETS_REL).write_text(
            __import__("json").dumps(selected_doc), encoding="utf-8")
        return root

    def test_real_repository_roster_derives_owner_voice(self):
        roster = voiceover.load_voice_roster()
        self.assertEqual(roster["schema"], "KHATTRI_CH1_VOICE_ROSTER_V1")
        self.assertEqual(voiceover.roster_primary_voice_id(roster), "kokoro_onnx:am_onyx")
        self.assertEqual(roster["master_lock"]["approval_state"], "OWNER_APPROVED")
        keys = [layer["key"] for layer in roster["layers"]]
        self.assertEqual(keys, ["voice_a_deep", "voice_b_dark", "voice_c_cinema", "heavy_bass_bed"])

    def test_exactly_one_primary_narration_layer(self):
        roster = voiceover.load_voice_roster()
        primary = [l for l in roster["layers"] if l["role"] == voiceover.PRIMARY_NARRATION_ROLE]
        self.assertEqual(len(primary), 1)
        self.assertEqual(primary[0]["provider"], "kokoro_onnx")
        self.assertEqual(primary[0]["provider_voice"], "am_onyx")

    def test_heavy_bed_is_never_a_narration_voice(self):
        roster = voiceover.load_voice_roster()
        bed = [l for l in roster["layers"] if l["key"] == "heavy_bass_bed"][0]
        self.assertEqual(bed["role"], voiceover.BED_ROLE)
        self.assertIsNone(bed["approved_voice_id"])
        self.assertEqual(bed["provider"], "ffmpeg_lavfi_sine_bed")

    def test_reference_layers_are_not_synthesized(self):
        roster = voiceover.load_voice_roster()
        for layer in roster["layers"]:
            if layer["role"] == voiceover.REFERENCE_ONLY_ROLE:
                self.assertEqual(layer["provider"], "reference_only")
                self.assertTrue(layer["approved_voice_id"].startswith("reference:"))

    def test_missing_preferences_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            (root / voiceover.VOICE_PREFS_REL).unlink()
            with self.assertRaises(voiceover.VoiceoverError) as ctx:
                voiceover.load_voice_roster(root)
            self.assertIn("voice_roster_unavailable:preferences", str(ctx.exception))

    def test_missing_selected_assets_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            (root / voiceover.SELECTED_ASSETS_REL).unlink()
            with self.assertRaises(voiceover.VoiceoverError) as ctx:
                voiceover.load_voice_roster(root)
            self.assertIn("voice_roster_unavailable:selected_assets", str(ctx.exception))

    def test_not_owner_approved_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, prefs=lambda d: {
                **d, "channels": {"CH1": {"voice": {"approval_state": "PENDING",
                                                    "owner_approved_voice_id": "kokoro_onnx:am_onyx"}}}})
            with self.assertRaises(voiceover.VoiceoverError) as ctx:
                voiceover.load_voice_roster(root)
            self.assertIn("not_owner_approved", str(ctx.exception))

    def test_approved_voice_that_is_rejected_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, prefs=lambda d: {
                **d, "channels": {"CH1": {"voice": {"approval_state": "OWNER_APPROVED",
                                                    "owner_approved_voice_id": "voice-07"}}}})
            with self.assertRaises(voiceover.VoiceoverError) as ctx:
                voiceover.load_voice_roster(root)
            self.assertIn("voice_roster_invalid", str(ctx.exception))

    def test_lock_asset_missing_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, selected=lambda d: {"assets": [
                a for a in d["assets"] if a["key"] != "B_voice"]})
            with self.assertRaises(voiceover.VoiceoverError) as ctx:
                voiceover.load_voice_roster(root)
            self.assertIn("lock_asset_missing", str(ctx.exception))

    def test_malformed_json_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp)
            (root / voiceover.VOICE_PREFS_REL).write_text("{not json", encoding="utf-8")
            with self.assertRaises(voiceover.VoiceoverError) as ctx:
                voiceover.load_voice_roster(root)
            self.assertIn("_unreadable", str(ctx.exception))

    def test_roster_primary_requires_single_layer(self):
        with self.assertRaises(voiceover.VoiceoverError):
            voiceover.roster_primary_voice_id({"layers": []})
        with self.assertRaises(voiceover.VoiceoverError):
            voiceover.roster_primary_voice_id({"layers": [
                {"role": voiceover.PRIMARY_NARRATION_ROLE, "enabled": True, "approved_voice_id": "a"},
                {"role": voiceover.PRIMARY_NARRATION_ROLE, "enabled": True, "approved_voice_id": "b"},
            ]})

    def test_cli_blocks_when_roster_and_master_lock_disagree(self):
        real_load = voiceover.load_voice_roster
        with mock.patch.object(voiceover, "load_voice_roster",
                               side_effect=lambda root=None: {**real_load(root),
                                                              "layers": [
                                                                  {**real_load(root)["layers"][0],
                                                                   "approved_voice_id": "edge_tts:other"},
                                                                  *real_load(root)["layers"][1:]]}), \
             mock.patch("builtins.print") as printed, \
             mock.patch("sys.stdout"):
            rc = voiceover.main([])
        self.assertEqual(rc, 1)
        payload = printed.call_args[0][0]
        self.assertIn("voice_roster_blocked:master_lock_disagrees", payload)


class Ch1LockedVoiceRecipeTests(unittest.TestCase):
    """Pin CH1's owner-selected variation, transcribed from CH1-VOICE-A-LOCK.json.

    The owner approved exactly one variation by ear (speed 0.9, pitch_ratio 0.98,
    0.26 s gap, the per-sentence asetrate/atempo shift and the 45 Hz / 100 Hz
    +2.8 dB / 3:1 mastering chain). The code previously ran a *different*
    variation, so every CH1 render was a voice the owner never picked. These
    assertions exist so a later edit cannot silently drift back.
    """

    def setUp(self):
        from scripts import empire_studio_assets as studio

        self.studio = studio
        self.profile = studio.CHANNEL_KOKORO_PROFILES["ch1"]

    def test_locked_voice_and_speed(self):
        self.assertEqual(self.profile["voice"], "am_onyx")
        self.assertEqual(self.profile["speed"], 0.9)
        self.assertEqual(self.profile["lang"], "en-us")

    def test_locked_pitch_and_sentence_gap(self):
        self.assertEqual(self.profile["pitch_ratio"], 0.98)
        self.assertEqual(self.profile["inter_sentence_gap_seconds"], 0.26)
        self.assertEqual(
            self.profile["pitch_processing"],
            "asetrate=23520,aresample=24000,atempo=1.020408163",
        )

    def test_locked_mastering_chain_and_output_format(self):
        chain = self.profile["mastering"]
        self.assertIn("highpass=f=45", chain)
        self.assertIn("f=100", chain)
        self.assertIn("g=2.8", chain)
        self.assertIn("ratio=3", chain)
        self.assertEqual(self.profile["loudness_target_lufs"], -14)
        self.assertEqual(self.profile["true_peak_db"], -2.0)
        self.assertEqual(self.profile["sample_rate"], 44100)
        self.assertEqual(self.profile["channels"], 2)

    def test_other_channels_keep_the_generic_defaults(self):
        ch3 = self.studio.CHANNEL_KOKORO_PROFILES["ch3"]
        self.assertEqual(ch3, {"voice": "am_michael", "speed": 1.04, "lang": "en-us"})
        for key in ("pitch_processing", "mastering", "inter_sentence_gap_seconds"):
            self.assertNotIn(key, ch3)

    def test_profile_mastering_overrides_the_generic_chain(self):
        import inspect

        source = inspect.getsource(self.studio._master_voice_file)
        # The generic chain must remain available as the fallback, and the pinned
        # profile chain must win when present.
        self.assertIn('prof.get("mastering")', source)
        self.assertIn('sample_rate = int(prof.get("sample_rate") or 48000)', source)
        self.assertIn('channels = int(prof.get("channels") or 2)', source)


if __name__ == "__main__":
    unittest.main()


class Ch1VoiceBucketTests(unittest.TestCase):
    """The CH1 voice bucket: A, B, C, and nothing else.

    The owner picked three narrator takes by ear and said a CH1 render must never
    use a voice outside that set. The bucket lives inside the owner's own
    preferences file so it cannot drift from the recorded decision.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        self.prefs = self.root / "config" / "owner-voice-theme-preferences.json"

    def _write(self, bucket=None, rejected=None):
        doc = {"rejected_voice_ids": rejected or [], "channels": {}}
        if bucket is not None:
            doc["ch1_voice_bucket"] = bucket
        self.prefs.write_text(json.dumps(doc), encoding="utf-8")

    @staticmethod
    def _bucket(voices=None, channel="CH1", scope="CH1_ONLY"):
        return {
            "channel": channel,
            "scope": scope,
            "voices": voices if voices is not None else {
                "A": {"voice_id": "kokoro_onnx:am_onyx", "owner_picked": True},
                "B": {"voice_id": "edge_tts:en-US-AndrewMultilingualNeural", "owner_picked": True},
                "C": {"voice_id": "edge_tts:en-US-BrianMultilingualNeural", "owner_picked": True},
            },
        }

    def test_real_repo_bucket_has_exactly_the_three_owner_takes(self):
        real = voiceover.load_bucket()
        self.assertEqual(sorted(real), ["A", "B", "C"])
        self.assertEqual(real["A"]["voice_id"], "kokoro_onnx:am_onyx")
        for row in real.values():
            self.assertIs(row["owner_picked"], True)

    def test_ch3_voice_is_not_a_ch1_voice(self):
        self.assertTrue(voiceover.is_bucket_voice("kokoro_onnx:am_onyx"))
        self.assertFalse(voiceover.is_bucket_voice("kokoro_onnx:am_michael"))

    def test_missing_bucket_refuses(self):
        self._write(bucket=None)
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_MISSING")

    def test_bucket_scoped_to_another_channel_refuses(self):
        self._write(bucket=self._bucket(channel="CH2"))
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_WRONG_CHANNEL")

    def test_bucket_not_marked_ch1_only_refuses(self):
        self._write(bucket=self._bucket(scope="SHARED"))
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_NOT_CH1_ONLY")

    def test_incomplete_slate_refuses(self):
        voices = {"A": {"voice_id": "kokoro_onnx:am_onyx", "owner_picked": True}}
        self._write(bucket=self._bucket(voices=voices))
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_BUCKET_INCOMPLETE")

    def test_slot_the_owner_never_picked_refuses(self):
        voices = self._bucket()["voices"]
        voices["C"] = {"voice_id": "edge_tts:en-US-GuyNeural", "owner_picked": False}
        self._write(bucket=self._bucket(voices=voices))
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_NOT_OWNER_PICKED")

    def test_empty_slot_refuses(self):
        voices = self._bucket()["voices"]
        voices["B"] = {"voice_id": "   ", "owner_picked": True}
        self._write(bucket=self._bucket(voices=voices))
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_SLOT_EMPTY")

    def test_duplicate_voice_across_slots_refuses(self):
        voices = self._bucket()["voices"]
        voices["C"] = {"voice_id": "kokoro_onnx:am_onyx", "owner_picked": True}
        self._write(bucket=self._bucket(voices=voices))
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_SLOT_DUPLICATE")

    def test_owner_rejected_voice_refuses(self):
        voices = self._bucket()["voices"]
        voices["C"] = {"voice_id": "voice-06", "owner_picked": True}
        self._write(bucket=self._bucket(voices=voices), rejected=["voice-06"])
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.load_bucket(self.root)
        self.assertEqual(caught.exception.code, "CH1_VOICE_IS_OWNER_REJECTED")

    def test_voice_for_unknown_slot_refuses(self):
        with self.assertRaises(voiceover.VoiceBucketError) as caught:
            voiceover.voice_for("D")
        self.assertEqual(caught.exception.code, "CH1_VOICE_SLOT_UNKNOWN")

    def test_voice_for_is_case_insensitive(self):
        self.assertEqual(voiceover.voice_for("a"), "kokoro_onnx:am_onyx")

    def test_unknown_voice_is_not_a_bucket_voice(self):
        self.assertFalse(voiceover.is_bucket_voice(""))
        self.assertFalse(voiceover.is_bucket_voice("edge_tts:en-US-GuyNeural"))


class PublishedTakesLedgerTests(unittest.TestCase):
    """Never publish the same video twice -- identity is what it says, not the file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_fingerprint_ignores_spacing_and_case(self):
        self.assertEqual(
            voiceover.narration_fingerprint("You  were never\nin control"),
            voiceover.narration_fingerprint("you were never in control"),
        )

    def test_unpublished_text_is_free(self):
        self.assertIsNone(voiceover.already_published("brand new words", root=self.root))

    def test_recorded_take_is_recognised_afterwards(self):
        voiceover.record_published(
            "This was said once.", video_id="vid-1", title="t", root=self.root,
        )
        earlier = voiceover.already_published("this  was said once.", root=self.root)
        self.assertIsNotNone(earlier)
        self.assertEqual(earlier["video_id"], "vid-1")

    def test_ledger_writes_only_hashes_never_the_script(self):
        voiceover.record_published("secret words here", root=self.root)
        raw = (self.root / "state" / "ch1-published-takes.json").read_text()
        self.assertNotIn("secret words here", raw)

    def test_ledger_is_stable_when_state_is_unreadable(self):
        (self.root / "state").mkdir()
        (self.root / "state" / "ch1-published-takes.json").write_text("{not json", encoding="utf-8")
        self.assertIsNone(voiceover.already_published("anything at all", root=self.root))


class RewordedNarrationTests(unittest.TestCase):
    """A reworded version of a shipped script is still the same video."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    SHIPPED = ("This is Unfortunately Human. Why agreeing to one small request "
               "makes you far more likely to agree to a bigger one later.")

    def test_the_same_opening_with_a_new_tail_is_a_repeat(self):
        voiceover.record_published(self.SHIPPED, video_id="old", root=self.root)
        reworded = self.SHIPPED + " Here is one more sentence added at the end."
        earlier = voiceover.already_published_phrase(reworded, root=self.root)
        self.assertIsNotNone(earlier)
        self.assertEqual(earlier["video_id"], "old")

    def test_a_genuinely_new_hook_is_not_a_repeat(self):
        voiceover.record_published(self.SHIPPED, root=self.root)
        fresh = ("Nobody teaches you what happens in the first nine seconds of a "
                 "conversation, and that is exactly where the trap is set.")
        self.assertIsNone(voiceover.already_published_phrase(fresh, root=self.root))

    def test_a_too_short_script_is_never_matched_by_a_fragment(self):
        voiceover.record_published(self.SHIPPED, root=self.root)
        self.assertIsNone(voiceover.already_published_phrase("This is Unfortunately Human.", root=self.root))

    def test_opening_words_are_stored_not_the_whole_script(self):
        voiceover.record_published(self.SHIPPED, root=self.root)
        raw = (self.root / "state" / "ch1-published-takes.json").read_text()
        self.assertNotIn("agreeing to one small request", raw)
        self.assertIn("opening_words", raw)


class SeededLedgerTests(unittest.TestCase):
    """A fresh checkout must still remember what the channel already shipped."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "state" / "youtube-publish-receipts").mkdir(parents=True)
        (self.root / "state" / "ch1-publish-approvals.json").write_text(json.dumps({
            "requests": {
                "a" * 64: {"title": "The Foot-in-the-Door Technique: why a small yes leads to a big one", "consumed": True},
                "b" * 64: {"title": "Never consumed, so never shipped", "consumed": False},
            }
        }), encoding="utf-8")
        (self.root / "state" / "youtube-publish-receipts" / "ch1.json").write_text(json.dumps({
            "videos": [{"video_id": "qMh-RtQNG7k", "title": "Anchoring Bias: the first number sets the range"}]
        }), encoding="utf-8")

    def test_a_missing_ledger_is_seeded_from_the_channels_own_record(self):
        log = voiceover._published_log(self.root)
        titles = " ".join(e["title"] for e in log["entries"]).lower()
        self.assertIn("foot-in-the-door", titles)
        self.assertIn("anchoring bias", titles)

    def test_an_unconsumed_approval_was_never_shipped(self):
        titles = " ".join(e["title"] for e in voiceover._published_log(self.root)["entries"])
        self.assertNotIn("Never consumed", titles)

    def test_a_seeded_shipment_is_refused_on_the_next_run(self):
        # A seeded entry is a title, so the repeat it must catch is a script that
        # opens with that same wording for at least the full run length.
        earlier = voiceover.already_published_phrase(
            "Anchoring Bias: the first number sets the range, and here is why it matters "
            "for every decision you think you made freely.", root=self.root,
        )
        self.assertIsNotNone(earlier)

    def test_the_seed_stores_no_script_text(self):
        for entry in voiceover._published_log(self.root)["entries"]:
            self.assertLessEqual(len(entry["opening_words"]), 40)
            self.assertNotIn("narration_text", entry)


class Ch2VoiceBucketTests(unittest.TestCase):
    """CH2's own bucket: four owner-locked characters, and the retired names stay dead."""

    KIT = Path(__file__).resolve().parents[1] / "channel-kits" / "ch2" / "kit.json"

    def _bucket(self):
        import json as _json
        return _json.loads(self.KIT.read_text(encoding="utf-8"))["voice_bucket"]

    def test_bucket_is_ch2_only_and_authorises_nothing(self):
        bucket = self._bucket()
        self.assertEqual(bucket["scope"], "CH2_ONLY")
        self.assertIs(bucket["authorizes_publish"], False)

    def test_every_character_is_owner_confirmed(self):
        expected = {"GOLU": "voice-22", "KHATTRI": "voice-25", "ROCKY": "voice-55", "PROFESSOR": "voice-08"}
        characters = self._bucket()["characters"]
        self.assertEqual({k: v["voice_id"] for k, v in characters.items()}, expected)
        for row in characters.values():
            self.assertIs(row["owner_confirmed"], True)

    def test_no_ch1_or_ch3_voice_is_in_the_ch2_bucket(self):
        bucket = self._bucket()
        ch2_voices = {row["voice_id"] for row in bucket["characters"].values()}
        for other in voiceover.load_bucket().values():
            self.assertNotIn(other["voice_id"], ch2_voices)
        self.assertIn("kokoro_onnx:am_onyx", bucket["excluded_for_ch2"])
        self.assertIn("kokoro_onnx:am_michael", bucket["excluded_for_ch2"])

    def test_retired_channel_names_cannot_come_back(self):
        retired = self._bucket()["retired_identities"]
        self.assertIn("Babloo Bawal", retired)
        self.assertIn("Desi Dramebaz", retired)
