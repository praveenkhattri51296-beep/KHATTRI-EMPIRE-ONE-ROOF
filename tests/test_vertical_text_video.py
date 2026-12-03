from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import vertical_text_video  # noqa: E402


class TestVerticalTextVideo(unittest.TestCase):
    def test_vertical_renderer_rejects_unsafe_paths_and_bad_disclosure(self):
            scenes = [{"text": "A sufficiently long scene."}] * 6
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                traversal = vertical_text_video.render_text_video(
                    root=root,
                    output_relative_path="instagram/production/previews/../../escape.mp4",
                    allowed_prefix="instagram/production/previews",
                    scenes=scenes,
                    brand="TEST",
                    disclosure_text="AI-generated preview only.",
                )
                cross_pillar = vertical_text_video.render_text_video(
                    root=root,
                    output_relative_path="ch3/production/previews/escape.mp4",
                    allowed_prefix="instagram/production/previews",
                    scenes=scenes,
                    brand="TEST",
                    disclosure_text="AI-generated preview only.",
                )
                bad_disclosure = vertical_text_video.render_text_video(
                    root=root,
                    output_relative_path="instagram/production/previews/safe.mp4",
                    allowed_prefix="instagram/production/previews",
                    scenes=scenes,
                    brand="TEST",
                    disclosure_text="not disclosed",
                )
            self.assertEqual(traversal["state"], "BLOCKED_UNSAFE_OUTPUT_PATH")
            self.assertEqual(cross_pillar["state"], "BLOCKED_UNSAFE_OUTPUT_PATH")
            self.assertEqual(bad_disclosure["state"], "BLOCKED_MISSING_AI_DISCLOSURE")

    def test_vertical_renderer_keeps_late_ai_disclosure_visible_inside_safe_box(self):
            class FixedWidthDraw:
                @staticmethod
                def textlength(text, font=None):
                    return len(text) * font

            disclosure = "x" * 75 + " AI-generated disclosure " + "y" * 40
            draw = FixedWidthDraw()
            with patch.object(vertical_text_video, "_load_font", side_effect=lambda size: size):
                font, lines, line_height = vertical_text_video._layout_disclosure_text(draw, disclosure)
            rendered_text = " ".join(lines)
            self.assertIn("ai", rendered_text.casefold())
            self.assertTrue(all(draw.textlength(line, font=font) <= 600 for line in lines))
            self.assertLessEqual(len(lines) * line_height, 110)
            self.assertEqual("".join(lines).replace(" ", ""), disclosure.replace(" ", ""))

    def test_vertical_renderer_rejects_overlong_ai_disclosure_before_writing(self):
            with tempfile.TemporaryDirectory() as tmp:
                report = vertical_text_video.render_text_video(
                    root=Path(tmp),
                    output_relative_path="instagram/production/previews/too-long.mp4",
                    allowed_prefix="instagram/production/previews",
                    scenes=[{"text": "A sufficiently long scene."}] * 6,
                    brand="TEST",
                    disclosure_text="AI" + ("x" * 220),
                )
                self.assertFalse((Path(tmp) / "instagram").exists())
            self.assertEqual(report["state"], "BLOCKED_INVALID_DISCLOSURE")

    def test_vertical_renderer_shrinks_long_scene_copy_to_safe_box(self):
            class SizeScaledDraw:
                @staticmethod
                def textlength(text, font=None):
                    return len(text) * font

            draw = SizeScaledDraw()
            with patch.object(vertical_text_video, "_load_font", side_effect=lambda size: size):
                font, lines, line_height = vertical_text_video._layout_scene_text(
                    draw, "W" * 220, max_width=576, max_height=530
                )
            self.assertLess(font, 54)
            self.assertTrue(all(draw.textlength(line, font=font) <= 576 for line in lines))
            self.assertLessEqual(len(lines) * line_height, 530)
            self.assertEqual("".join(lines), "W" * 220)

    def test_vertical_renderer_wraps_long_unbroken_tokens_without_clipping(self):
            class FixedWidthDraw:
                @staticmethod
                def textlength(text, font=None):
                    return len(text) * 10

            source = "intro " + ("W" * 25) + " outro"
            lines = vertical_text_video._wrap_text(FixedWidthDraw(), source, font=None, max_width=50)
            self.assertTrue(lines)
            self.assertTrue(all(FixedWidthDraw.textlength(line) <= 50 for line in lines))
            self.assertEqual("".join(lines).replace(" ", ""), source.replace(" ", ""))

    def test_vertical_renderer_requires_explicit_pillar_preview_prefix(self):
            invalid_prefixes = (None, "", ".", "facebook/production/previews", "instagram/production/previews/../../")
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                for prefix in invalid_prefixes:
                    with self.subTest(prefix=prefix):
                        report = vertical_text_video.render_text_video(
                            root=root,
                            output_relative_path="instagram/production/previews/safe.mp4",
                            allowed_prefix=prefix,
                            scenes=[{"text": "A sufficiently long scene."}] * 6,
                            brand="TEST",
                            disclosure_text="AI-generated preview only.",
                        )
                        self.assertEqual(report["state"], "BLOCKED_UNSAFE_OUTPUT_PATH")
                self.assertFalse((root / "instagram").exists())

    def test_vertical_renderer_rejects_invalid_root_without_raising(self):
            with tempfile.TemporaryDirectory() as tmp:
                for root in (None, Path("\x00")):
                    with self.subTest(root_type=type(root).__name__):
                        report = vertical_text_video.render_text_video(
                            root=root,
                            output_relative_path="instagram/production/previews/safe.mp4",
                            allowed_prefix="instagram/production/previews",
                            scenes=[{"text": "A sufficiently long scene."}] * 6,
                            brand="TEST",
                            disclosure_text="AI-generated preview only.",
                        )
                        self.assertEqual(report["state"], "BLOCKED_UNSAFE_OUTPUT_PATH")
                self.assertFalse((Path(tmp) / "instagram").exists())

    def test_vertical_renderer_rejects_symlinked_preview_folder(self):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "repo"
                root.mkdir()
                outside = Path(tmp) / "outside"
                outside.mkdir()
                preview_dir = root / "instagram/production/previews"
                preview_dir.parent.mkdir(parents=True)
                try:
                    preview_dir.symlink_to(outside, target_is_directory=True)
                except (OSError, NotImplementedError):
                    self.skipTest("symlink creation unavailable")
                report = vertical_text_video.render_text_video(
                    root=root,
                    output_relative_path="instagram/production/previews/blocked.mp4",
                    allowed_prefix="instagram/production/previews",
                    scenes=[{"text": "A sufficiently long scene."}] * 6,
                    brand="TEST",
                    disclosure_text="AI-generated preview only.",
                )
                self.assertEqual(report["state"], "BLOCKED_UNSAFE_OUTPUT_PATH")
                self.assertEqual(list(outside.iterdir()), [])

    def test_vertical_renderer_never_overwrites_existing_preview(self):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                output = root / "instagram/production/previews/existing.mp4"
                output.parent.mkdir(parents=True)
                output.write_bytes(b"preserve existing preview")
                report = vertical_text_video.render_text_video(
                    root=root,
                    output_relative_path="instagram/production/previews/existing.mp4",
                    allowed_prefix="instagram/production/previews",
                    scenes=[{"text": "A sufficiently long scene."}] * 6,
                    brand="TEST",
                    disclosure_text="AI-generated preview only.",
                )
                self.assertEqual(report["state"], "BLOCKED_OUTPUT_ALREADY_EXISTS")
                self.assertEqual(output.read_bytes(), b"preserve existing preview")

    def test_vertical_renderer_returns_structured_failure_when_tempfile_cannot_be_created(self):
            imageio_stub = type(sys)("imageio_ffmpeg")
            imageio_stub.get_ffmpeg_exe = lambda: "synthetic-ffmpeg"
            pil_stub = type(sys)("PIL")
            pil_stub.Image = object()
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with patch.dict(sys.modules, {"imageio_ffmpeg": imageio_stub, "PIL": pil_stub}):
                    with patch.object(vertical_text_video.tempfile, "mkstemp", side_effect=PermissionError("synthetic denied")):
                        report = vertical_text_video.render_text_video(
                            root=root,
                            output_relative_path="instagram/production/previews/tempfile-failure.mp4",
                            allowed_prefix="instagram/production/previews",
                            scenes=[{"text": "A sufficiently long scene."}] * 6,
                            brand="TEST",
                            disclosure_text="AI-generated preview only.",
                        )
                output_dir = root / "instagram/production/previews"
                self.assertEqual(report["state"], "RENDER_FAILED")
                self.assertFalse(report["rendered"])
                self.assertEqual(list(output_dir.iterdir()), [])

    def test_vertical_renderer_cleans_partial_file_when_encoder_cannot_start(self):
            imageio_stub = type(sys)("imageio_ffmpeg")
            imageio_stub.get_ffmpeg_exe = lambda: "synthetic-ffmpeg"
            pil_stub = type(sys)("PIL")
            pil_stub.Image = object()
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with patch.dict(sys.modules, {"imageio_ffmpeg": imageio_stub, "PIL": pil_stub}):
                    with patch.object(vertical_text_video.subprocess, "Popen", side_effect=OSError("synthetic start failure")):
                        report = vertical_text_video.render_text_video(
                            root=root,
                            output_relative_path="instagram/production/previews/start-failure.mp4",
                            allowed_prefix="instagram/production/previews",
                            scenes=[{"text": "A sufficiently long scene."}] * 6,
                            brand="TEST",
                            disclosure_text="AI-generated preview only.",
                        )
                output_dir = root / "instagram/production/previews"
                self.assertEqual(report["state"], "RENDER_FAILED")
                self.assertEqual(list(output_dir.iterdir()), [])

    def test_vertical_renderer_preserves_output_created_during_render(self):
            class FakeStdin:
                def write(self, _data):
                    return None

                def close(self):
                    return None

            class FakeProcess:
                def __init__(self, command, **_kwargs):
                    self.output_path = Path(command[-1])
                    self.stdin = FakeStdin()

                def wait(self, timeout=None):
                    self.output_path.write_bytes(b"synthetic encoder output")
                    return 0

                def kill(self):
                    return None

            class FakeFrame:
                def tobytes(self):
                    return b"synthetic frame"

            imageio_stub = type(sys)("imageio_ffmpeg")
            imageio_stub.get_ffmpeg_exe = lambda: "synthetic-ffmpeg"
            pil_stub = type(sys)("PIL")
            pil_stub.Image = object()

            def create_concurrent_output(source, destination):
                self.assertTrue(Path(source).is_file())
                Path(destination).write_bytes(b"created by another process")
                raise FileExistsError(destination)

            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                with patch.dict(sys.modules, {"imageio_ffmpeg": imageio_stub, "PIL": pil_stub}):
                    with patch.object(vertical_text_video.subprocess, "Popen", FakeProcess):
                        with patch.object(vertical_text_video, "_frame", return_value=FakeFrame()):
                            with patch.object(vertical_text_video.os, "link", side_effect=create_concurrent_output):
                                report = vertical_text_video.render_text_video(
                                    root=root,
                                    output_relative_path="instagram/production/previews/concurrent.mp4",
                                    allowed_prefix="instagram/production/previews",
                                    scenes=[{"text": "A sufficiently long scene."}] * 6,
                                    brand="TEST",
                                    disclosure_text="AI-generated preview only.",
                                )
                output_dir = root / "instagram/production/previews"
                output = output_dir / "concurrent.mp4"
                self.assertEqual(report["state"], "BLOCKED_OUTPUT_ALREADY_EXISTS")
                self.assertEqual(output.read_bytes(), b"created by another process")
                self.assertEqual(list(output_dir.glob("*.partial.mp4")), [])


if __name__ == "__main__":
    unittest.main()
