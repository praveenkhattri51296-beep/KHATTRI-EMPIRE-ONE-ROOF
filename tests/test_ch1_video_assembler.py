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


class ProceduralNoirSceneTests(unittest.TestCase):
    """Offline fallback frames must look like different pictures, not one plate.

    The old renderer moved a single spotlight: bytes hashed differently while
    an 8x8 luma comparison read min 1.5 (media-QC distinct-picture threshold
    is 26.0) and the exposure spread across seven scenes was 0.5 -- the viewer
    saw one picture and the evidence said seven. The archetype renderer must
    clear floors well above that on every metric, deterministically.
    """

    @staticmethod
    def _scenes(variation=4242, count=7):
        return [assembler._procedural_noir_scene((960, 540), i, variation=variation)
                for i in range(count)]

    @staticmethod
    def _qc8(img):
        # The media-QC distinct-picture shape: 8x8 greyscale, mean |delta|.
        return list(img.convert("L").resize((8, 8)).getdata())

    def _qc_dist(self, a, b):
        return sum(abs(x - y) for x, y in zip(self._qc8(a), self._qc8(b))) / 64

    @staticmethod
    def _block_means(img):
        grid = img.convert("L").resize((32, 16))
        data = list(grid.getdata())
        return [sum(data[(by * 4 + dy) * 32 + bx * 4 + dx]
                    for dy in range(4) for dx in range(4)) / 16
                for by in range(4) for bx in range(8)]

    def test_every_scene_is_a_different_picture(self):
        scenes = self._scenes()
        self.assertEqual(len({s.tobytes() for s in scenes}), 7)
        worst = min(self._qc_dist(a, b)
                    for i, a in enumerate(scenes) for b in scenes[i + 1:])
        # old renderer: 1.5; media-QC counts pictures at > 26.0 on real
        # footage -- fallbacks are refused by provenance before QC, so the
        # bar here is "clearly different to the eye and to a coarse grid".
        self.assertGreaterEqual(
            worst, 5.0, f"closest scene pair only {worst:.1f} on the QC metric")

    def test_scenes_spread_exposure_not_just_geometry(self):
        lumas = [sum(self._qc8(s)) / 64 for s in self._scenes()]
        # old renderer: 0.5 spread (every scene equally dark)
        self.assertGreaterEqual(max(lumas) - min(lumas), 15.0)

    def test_block_structure_differs_between_scenes(self):
        scenes = self._scenes()
        worst = min(
            sum((x - y) ** 2 for x, y in zip(self._block_means(a),
                                             self._block_means(b))) ** 0.5
            for i, a in enumerate(scenes) for b in scenes[i + 1:])
        # old renderer: 2.0 on the same coarse block grid
        self.assertGreaterEqual(worst, 4.5, f"block distance only {worst:.1f}")

    def test_render_is_deterministic(self):
        first = assembler._procedural_noir_scene((960, 540), 3, variation=4242)
        second = assembler._procedural_noir_scene((960, 540), 3, variation=4242)
        self.assertEqual(first.tobytes(), second.tobytes())

    def test_topics_get_different_geometry_for_the_same_scene(self):
        topic_a = assembler._procedural_noir_scene((960, 540), 1, variation=4242)
        topic_b = assembler._procedural_noir_scene((960, 540), 1, variation=999)
        self.assertNotEqual(topic_a.tobytes(), topic_b.tobytes())


if __name__ == "__main__":
    unittest.main()
