"""Tests for scripts/ch1_voiceover.py -- the network call is always mocked."""
from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main()
