"""Tests for scripts/ch1_video_assembler.py.

Skips cleanly (unittest.SkipTest, not pytest.importorskip, so this stays
compatible with `python -m unittest discover`) when the render-only
dependencies from requirements-render.txt are not installed -- the core
control-plane test run never requires Pillow/imageio-ffmpeg.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import PIL  # noqa: F401
    import imageio_ffmpeg  # noqa: F401
except ImportError:
    raise unittest.SkipTest(
        "Pillow/imageio-ffmpeg not installed -- see requirements-render.txt"
    )

from scripts import ch1_video_assembler as assembler


def _make_silent_audio(path: Path, seconds: float = 3.0) -> None:
    exe = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run(
        [exe, "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
         "-t", str(seconds), "-c:a", "libmp3lame", str(path)],
        check=True, capture_output=True,
    )


class WrapCaptionsTests(unittest.TestCase):
    def test_splits_into_expected_chunk_count(self):
        text = " ".join(f"word{i}" for i in range(27))
        chunks = assembler.wrap_captions(text, words_per_chunk=9)
        self.assertEqual(len(chunks), 3)

    def test_empty_text_returns_no_chunks(self):
        self.assertEqual(assembler.wrap_captions(""), [])

    def test_short_text_is_single_chunk(self):
        chunks = assembler.wrap_captions("just a few words")
        self.assertEqual(len(chunks), 1)


class ProbeDurationTests(unittest.TestCase):
    def test_probes_real_audio_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio_path = Path(tmp) / "a.mp3"
            _make_silent_audio(audio_path, seconds=4.0)
            duration = assembler.probe_duration_seconds(audio_path)
            self.assertAlmostEqual(duration, 4.0, delta=0.3)

    def test_missing_file_raises(self):
        with self.assertRaises(Exception):
            assembler.probe_duration_seconds(Path("/nonexistent/no.mp3"))


class RenderCaptionFrameTests(unittest.TestCase):
    def test_writes_image_at_requested_size(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "frame.png"
            assembler.render_caption_frame("Hello world caption text.", (640, 360), out_path)
            self.assertTrue(out_path.exists())
            with Image.open(out_path) as img:
                self.assertEqual(img.size, (640, 360))

    def test_long_text_wraps_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "frame.png"
            long_text = " ".join(["word"] * 40)
            assembler.render_caption_frame(long_text, (640, 360), out_path)
            self.assertTrue(out_path.exists())


class AssembleVideoTests(unittest.TestCase):
    def test_end_to_end_produces_playable_mp4(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            audio_path = tmp_path / "narration.mp3"
            _make_silent_audio(audio_path, seconds=5.0)
            out_path = tmp_path / "video.mp4"
            result = assembler.assemble_video(
                audio_path,
                "This is a short narration used only to validate the render pipeline end to end.",
                out_path,
                size=(640, 360),
            )
            self.assertTrue(result["ok"])
            self.assertTrue(out_path.exists())
            self.assertGreater(out_path.stat().st_size, 0)
            self.assertAlmostEqual(result["duration_seconds"], 5.0, delta=0.3)

    def test_missing_audio_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "video.mp4"
            with self.assertRaises(assembler.AssemblyError):
                assembler.assemble_video(Path("/nonexistent/a.mp3"), "some text", out_path)

    def test_empty_narration_text_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            audio_path = tmp_path / "narration.mp3"
            _make_silent_audio(audio_path, seconds=2.0)
            out_path = tmp_path / "video.mp4"
            with self.assertRaises(assembler.AssemblyError):
                assembler.assemble_video(audio_path, "   ", out_path)

    def test_short_orientation_produces_vertical_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            audio_path = tmp_path / "narration.mp3"
            _make_silent_audio(audio_path, seconds=3.0)
            out_path = tmp_path / "short.mp4"
            result = assembler.assemble_video(
                audio_path, "A short vertical caption test.", out_path,
                size=assembler.SHORT_SIZE,
            )
            self.assertEqual(result["size"], [1080, 1920])
            self.assertTrue(out_path.is_file() and out_path.stat().st_size > 0)


if __name__ == "__main__":
    unittest.main()
