import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_asset_render_engine as renderer  # noqa: E402


class TestFacebookAssetRenderEngine(unittest.TestCase):
    def _source(self, root: Path) -> dict:
        source_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
        source_dir.mkdir(parents=True)
        video_rel = "toonbaazi/production/episodes/tb-s01e01/final.mp4"
        srt_rel = "toonbaazi/production/episodes/tb-s01e01/final.srt"
        video = b"original source video"
        captions = b"1\n00:00:00,000 --> 00:00:01,000\nA real caption\n"
        (root / video_rel).write_bytes(video)
        (root / srt_rel).write_bytes(captions)
        release_bytes = b"{}"
        (source_dir / "facebook-source-release.json").write_bytes(release_bytes)
        return {
            "source_channel": "CH2",
            "episode": "tb-s01e01",
            "source_video_path": video_rel,
            "source_video_sha256": hashlib.sha256(video).hexdigest(),
            "captions_srt_path": srt_rel,
            "captions_srt_sha256": hashlib.sha256(captions).hexdigest(),
            "source_release_path": "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json",
            "source_release_sha256": hashlib.sha256(release_bytes).hexdigest(),
            "facebook_post_text": "Toonbaazi ka Facebook-native cut: EP01 premium variant.",
            "page_post_hook": "Pehle 3 second me hi twist reveal hota hai.",
            "premium_score": 100,
            "premium_graded": True,
            "rights_cleared": True,
            "source_qc_state": "pass",
        }

    def test_missing_verified_source_blocks_before_renderer_or_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[]):
                result = renderer.render_facebook_variant(root=root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_NO_VERIFIED_CH2_SOURCE")
            self.assertFalse(result["rendered"])
            self.assertFalse((root / "facebook" / "production" / "rendered").exists())

    def test_ai_text_in_source_caption_track_blocks_before_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            captions = root / source["captions_srt_path"]
            captions.write_text("1\n00:00:00,000 --> 00:00:01,000\nAI-generated disclosure\n", encoding="utf-8")
            source["captions_srt_sha256"] = hashlib.sha256(captions.read_bytes()).hexdigest()
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe") as mock_ffmpeg,
                patch.object(renderer.subprocess, "run") as mock_run,
            ):
                result = renderer.render_facebook_variant(root=root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_VISUAL_TEXT_GATE")
            self.assertFalse(result["rendered"])
            self.assertTrue(any("on_screen_ai_text" in failure for failure in result["visual_text_gate"]["failures"]))
            mock_ffmpeg.assert_not_called()
            mock_run.assert_not_called()

    def test_successful_render_is_a_distinct_qc_pass_local_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)

            def write_overlay(path: Path) -> None:
                path.write_bytes(b"facebook-specific transparent overlay")

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"new Facebook-reframed-captioned-video")
                return SimpleNamespace(returncode=0, stderr="")

            # The renderer no longer trusts its own paperwork: the encoded file is
            # measured before a variant manifest is written. A fake two-line MP4
            # cannot be measured, so the measured-QC module is stubbed to a real
            # PASS here; the honest refusals are covered in the integration tests.
            measured = {"ok": True, "verdict": "PASS_CHANNEL_MEDIA_QC",
                        "failures": [], "luxury": {"tier": "LUXURY", "ok": True},
                        "audio_stats": {}, "picture_variety": {"distinct_pictures": 6}}
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer, "_write_brand_overlay", side_effect=write_overlay),
                patch.object(renderer.subprocess, "run", side_effect=fake_ffmpeg) as mock_run,
                patch.object(renderer, "_measure_encoded_variant", return_value=measured),
            ):
                result = renderer.render_facebook_variant(root=root)

            self.assertTrue(result["ok"], result)
            self.assertEqual(result["state"], "RENDERED_LOCAL_NOT_POSTED")
            self.assertEqual(result["qc"]["ok"], True)
            self.assertEqual(result["external_network_calls"], 0)
            self.assertFalse(result["publishing_performed"])
            self.assertEqual(mock_run.call_count, 1)
            output = root / result["video_path"]
            self.assertTrue(output.is_file())
            manifest = root / result["variant_manifest_path"]
            self.assertTrue(manifest.is_file())
            manifest_doc = json.loads(manifest.read_text(encoding="utf-8"))
            recommendation = manifest_doc["facebook_copy_recommendation"]
            self.assertEqual(manifest_doc["page_post_text"], source["facebook_post_text"])
            self.assertEqual(manifest_doc["watermark_text"], "TOONBAAZI")
            self.assertTrue(manifest_doc["visual_text_gate"]["ok"])
            self.assertFalse(manifest_doc["visual_text_gate"]["raster_ocr_claimed"])
            self.assertEqual(recommendation["post_text"].splitlines()[0], recommendation["hook"])
            self.assertEqual(manifest_doc["page_post_hook"], recommendation["hook"])
            self.assertEqual(manifest_doc["muted_hook"], recommendation["hook"])
            self.assertTrue(recommendation["page_post_text_preserved"])
            self.assertNotEqual(result["video_sha256"], source["source_video_sha256"])
            self.assertTrue((root / "facebook/production/first-post-manifest.json").is_file())

    def test_failed_render_removes_partial_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            out_path = root / "facebook/production/variants/custom.mp4"

            def fail_after_partial_write(command, **kwargs):
                Path(command[-1]).write_bytes(b"partial video")
                return SimpleNamespace(returncode=1, stderr="synthetic ffmpeg failure")

            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer, "_write_brand_overlay", side_effect=lambda path: path.write_bytes(b"overlay")),
                patch.object(renderer.subprocess, "run", side_effect=fail_after_partial_write),
            ):
                result = renderer.render_facebook_variant(root=root, output_path=out_path)
            self.assertFalse(result["ok"])
            self.assertFalse(out_path.exists())
            self.assertEqual(list(out_path.parent.glob("*.partial.mp4")), [])

    def test_output_path_outside_variants_cannot_overwrite_repo_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            protected = root / "facebook" / "production" / "README.md"
            protected.parent.mkdir(parents=True)
            protected.write_text("preserve me", encoding="utf-8")
            traversal = root / "facebook" / "production" / "variants" / ".." / "README.md"
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg") as mock_ffmpeg,
                patch.object(renderer.subprocess, "run") as mock_run,
            ):
                result = renderer.render_facebook_variant(root=root, output_path=traversal)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_UNSAFE_OR_EXISTING_OUTPUT_PATH")
            self.assertEqual(protected.read_text(encoding="utf-8"), "preserve me")
            mock_ffmpeg.assert_not_called()
            mock_run.assert_not_called()

    def test_existing_variant_output_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            output = root / "facebook" / "production" / "variants" / "custom.mp4"
            output.parent.mkdir(parents=True)
            output.write_bytes(b"existing variant")
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg") as mock_ffmpeg,
                patch.object(renderer.subprocess, "run") as mock_run,
            ):
                result = renderer.render_facebook_variant(root=root, output_path=output)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_UNSAFE_OR_EXISTING_OUTPUT_PATH")
            self.assertEqual(output.read_bytes(), b"existing variant")
            mock_ffmpeg.assert_not_called()
            mock_run.assert_not_called()

    def test_symlinked_variants_directory_is_rejected_before_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            source = self._source(root)
            outside = Path(tmp) / "outside"
            outside.mkdir()
            variants = root / "facebook" / "production" / "variants"
            variants.parent.mkdir(parents=True)
            variants.symlink_to(outside, target_is_directory=True)
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg") as mock_ffmpeg,
                patch.object(renderer.subprocess, "run") as mock_run,
            ):
                result = renderer.render_facebook_variant(root=root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_UNSAFE_OR_EXISTING_OUTPUT_PATH")
            self.assertEqual(list(outside.iterdir()), [])
            mock_ffmpeg.assert_not_called()
            mock_run.assert_not_called()

    def test_existing_first_post_manifest_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            manifest = root / "facebook" / "production" / "first-post-manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text("preserve manifest", encoding="utf-8")
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg") as mock_ffmpeg,
                patch.object(renderer.subprocess, "run") as mock_run,
            ):
                result = renderer.render_facebook_variant(root=root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_UNSAFE_OR_EXISTING_OUTPUT_PATH")
            self.assertEqual(manifest.read_text(encoding="utf-8"), "preserve manifest")
            mock_ffmpeg.assert_not_called()
            mock_run.assert_not_called()

    def test_atomic_manifest_write_does_not_replace_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text("preserve manifest", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                renderer._atomic_write_json(path, {"schema": "new"})
            self.assertEqual(path.read_text(encoding="utf-8"), "preserve manifest")

    def test_second_manifest_failure_rolls_back_new_render_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            out_path = root / "facebook/production/variants/custom.mp4"
            original_video = (root / source["source_video_path"]).read_bytes()
            write_json = renderer._atomic_write_json

            def fail_first_post(path, value):
                if path.name == "first-post-manifest.json":
                    raise OSError("synthetic manifest failure")
                write_json(path, value)

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"new Facebook-reframed-captioned-video")
                return SimpleNamespace(returncode=0, stderr="")

            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer, "_write_brand_overlay", side_effect=lambda path: path.write_bytes(b"overlay")),
                patch.object(renderer.subprocess, "run", side_effect=fake_ffmpeg),
                patch.object(renderer, "_measure_encoded_variant", return_value={"ok": True, "failures": []}),
                patch.object(renderer, "_atomic_write_json", side_effect=fail_first_post),
            ):
                result = renderer.render_facebook_variant(root=root, output_path=out_path)

            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "MANIFEST_WRITE_FAILED")
            self.assertEqual((root / source["source_video_path"]).read_bytes(), original_video)
            self.assertFalse(out_path.exists())
            self.assertFalse((root / "facebook/production/variants/tb-s01e01-facebook-native.json").exists())
            self.assertFalse((root / "facebook/production/first-post-manifest.json").exists())

    def test_path_traversal_source_never_reaches_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            source["source_video_path"] = "../../outside.mp4"
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer.subprocess, "run") as mock_run,
            ):
                result = renderer.render_facebook_variant(root=root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "BLOCKED_UNSAFE_SOURCE_PATH")
            mock_run.assert_not_called()

    def test_encoded_file_that_fails_media_qc_is_deleted_and_never_manifested(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"flat facebook-reframed-video")
                return SimpleNamespace(returncode=0, stderr="")

            refused = {"ok": False, "verdict": "FAIL_CHANNEL_MEDIA_QC",
                       "failures": ["single_picture_video:1<6"]}
            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer, "_write_brand_overlay", side_effect=lambda p: p.write_bytes(b"overlay")),
                patch.object(renderer.subprocess, "run", side_effect=fake_ffmpeg),
                patch.object(renderer, "_measure_encoded_variant", return_value=refused),
            ):
                result = renderer.render_facebook_variant(root=root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["state"], "MEDIA_QC_REJECTED")
            self.assertFalse(result["rendered"])
            self.assertEqual(result["failures"], ["single_picture_video:1<6"])
            self.assertEqual(list((root / "facebook/production/variants").glob("*.mp4")), [])
            self.assertFalse((root / "facebook/production/first-post-manifest.json").exists())

    def test_luxury_tier_is_required_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)
            seen = {}

            def fake_measure(path, *, require_luxury):
                seen["require_luxury"] = require_luxury
                return {"ok": False, "failures": ["luxury:too_few_distinct_pictures"]}

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"video")
                return SimpleNamespace(returncode=0, stderr="")

            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer, "_write_brand_overlay", side_effect=lambda p: p.write_bytes(b"overlay")),
                patch.object(renderer.subprocess, "run", side_effect=fake_ffmpeg),
                patch.object(renderer, "_measure_encoded_variant", side_effect=fake_measure),
            ):
                renderer.render_facebook_variant(root=root)
            self.assertIs(seen["require_luxury"], True)


if __name__ == "__main__":
    unittest.main()
