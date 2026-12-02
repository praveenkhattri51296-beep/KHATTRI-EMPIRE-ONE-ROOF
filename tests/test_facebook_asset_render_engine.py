import hashlib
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
        (source_dir / "facebook-source-release.json").write_text("{}", encoding="utf-8")
        return {
            "source_channel": "CH2",
            "episode": "tb-s01e01",
            "source_video_path": video_rel,
            "source_video_sha256": hashlib.sha256(video).hexdigest(),
            "captions_srt_path": srt_rel,
            "captions_srt_sha256": hashlib.sha256(captions).hexdigest(),
            "source_release_path": "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json",
            "facebook_post_text": "Toonbaazi ka Facebook-native cut.",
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

    def test_successful_render_is_a_distinct_qc_pass_local_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = self._source(root)

            def write_overlay(path: Path) -> None:
                path.write_bytes(b"facebook-specific transparent overlay")

            def fake_ffmpeg(command, **kwargs):
                Path(command[-1]).write_bytes(b"new Facebook-reframed-captioned-video")
                return SimpleNamespace(returncode=0, stderr="")

            with (
                patch.object(renderer.facebook_crosspost_engine, "eligible_source_assets", return_value=[source]),
                patch.object(renderer, "_ffmpeg_exe", return_value="ffmpeg"),
                patch.object(renderer, "_write_brand_overlay", side_effect=write_overlay),
                patch.object(renderer.subprocess, "run", side_effect=fake_ffmpeg) as mock_run,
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


if __name__ == "__main__":
    unittest.main()
