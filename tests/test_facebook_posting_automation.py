import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_posting_automation as automation  # noqa: E402
import facebook_quality_gate as qg  # noqa: E402


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestFacebookPostingAutomation(unittest.TestCase):
    def _write_variant(self, root: Path) -> tuple[dict, dict]:
        source_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
        variant_dir = root / automation.VARIANTS_DIR_REL
        source_dir.mkdir(parents=True)
        variant_dir.mkdir(parents=True)
        source_video = b"verified CH2 bytes"
        captions = b"verified captions"
        rendered = b"different facebook native output"
        source_video_rel = "toonbaazi/production/episodes/tb-s01e01/source.mp4"
        captions_rel = "toonbaazi/production/episodes/tb-s01e01/source.srt"
        rendered_rel = "facebook/production/variants/variant-video.mp4"
        (root / source_video_rel).write_bytes(source_video)
        (root / captions_rel).write_bytes(captions)
        (root / rendered_rel).write_bytes(rendered)
        release_rel = "toonbaazi/production/episodes/tb-s01e01/facebook-source-release.json"
        release_bytes = b"{}"
        (root / release_rel).write_bytes(release_bytes)
        source = {
            "source_video_path": source_video_rel,
            "source_video_sha256": _sha(source_video),
            "captions_srt_path": captions_rel,
            "captions_srt_sha256": _sha(captions),
            "source_release_path": release_rel,
            "source_release_sha256": _sha(release_bytes),
            "facebook_post_text": "Toonbaazi ka Facebook cut: EP01 ka native premium variant.",
        }
        variant = {
            "schema": "FACEBOOK_NATIVE_VARIANT_V1",
            "post_id": "FB-tb-s01e01-NATIVE",
            "source_channel": "CH2",
            "source_rights_cleared": True,
            "source_qc_state": "pass",
            "source_release_path": release_rel,
            "source_release_sha256": _sha(release_bytes),
            "source_video_path": source_video_rel,
            "source_video_sha256": _sha(source_video),
            "rendered_video_path": rendered_rel,
            "rendered_video_sha256": _sha(rendered),
            "captions_srt_path": captions_rel,
            "captions_srt_sha256": _sha(captions),
            "visual_text_gate": qg.evaluate_visible_text(
                {"watermark_text": "TOONBAAZI"}, captions_srt_text=captions.decode("utf-8")
            ),
            "presentation_profile": "FACEBOOK_NATIVE_CUT_V1",
            "presentation_differs_from_source": True,
            "edits_applied": [
                "vertical_safe_reframe", "burned_in_native_captions", "facebook_branding_overlay",
            ],
            "captions_attached": True,
            "watermark_text": "TOONBAAZI",
            "draft_placeholder": False,
            "page_post_text": "Toonbaazi ka Facebook cut: EP01 ka native premium variant.",
            "page_post_hook": "Pehle 3 second me hi twist dikh jaata hai.",
            "premium_score": 100,
            "premium_graded": True,
            "source_scene_image_sha256s": [
                # A real CH2 render carries one hash per drawn scene (see
                # ch2_video_assembler's source_variety verdict). A variant that
                # claims a passing source QC must be able to show the pictures.
                "a" * 64,
                "b" * 64,
                "c" * 64,
            ],
        }
        manifest_path = variant_dir / "variant.json"
        manifest_path.write_text(json.dumps(variant), encoding="utf-8")
        self.assertTrue(qg.evaluate_asset(variant)["ok"])
        return source, variant

    def test_no_variants_returns_empty_eligible_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(automation.eligible_variants(Path(tmp)), [])

    def test_symlinked_variants_directory_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            outside = Path(tmp) / "outside"
            outside.mkdir(parents=True)
            (outside / "external.json").write_text("{}", encoding="utf-8")
            variants = root / automation.VARIANTS_DIR_REL
            variants.parent.mkdir(parents=True)
            try:
                variants.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            self.assertEqual(automation.eligible_variants(root), [])

    def test_default_mode_never_queues_or_posts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                result = automation.schedule(root)
            self.assertEqual(result["state"], "DEFERRED_LOCAL_QUEUE_NOT_REQUESTED")
            self.assertEqual(result["eligible_found"], 1)
            self.assertEqual(result["scheduled"], 0)
            self.assertEqual(result["external_network_calls"], 0)
            self.assertFalse((root / automation.QUEUE_DIR_REL).exists())

    def test_explicit_local_queue_is_idempotent_and_never_posts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                first = automation.schedule(root, queue_local_only=True)
                second = automation.schedule(root, queue_local_only=True)
            self.assertEqual(first["scheduled"], 1)
            self.assertEqual(second["scheduled"], 0)
            self.assertEqual(len(second["already_queued"]), 1)
            self.assertEqual(first["external_network_calls"], 0)
            self.assertFalse(first["publishing_performed"])

    def test_only_boolean_true_requests_a_local_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                for value in (1, "true", None):
                    with self.subTest(value=value):
                        result = automation.schedule(root, queue_local_only=value)
                        self.assertEqual(result["state"], "DEFERRED_LOCAL_QUEUE_NOT_REQUESTED")
                        self.assertEqual(result["scheduled"], 0)
            self.assertFalse((root / automation.QUEUE_DIR_REL).exists())

    def test_rendered_video_must_live_in_facebook_variant_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            manifest_path = next((root / automation.VARIANTS_DIR_REL).glob("*.json"))
            variant = json.loads(manifest_path.read_text())
            other_path = root / "facebook/production/rendered/variant.mp4"
            other_path.parent.mkdir(parents=True)
            other_path.write_bytes(b"different facebook native output")
            variant["rendered_video_path"] = "facebook/production/rendered/variant.mp4"
            variant["rendered_video_sha256"] = _sha(other_path.read_bytes())
            manifest_path.write_text(json.dumps(variant))
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                result = automation.schedule(root, queue_local_only=True)
            self.assertEqual(result["eligible_found"], 0)
            self.assertEqual(result["scheduled"], 0)

    def test_variant_must_bind_the_exact_release_receipt_hash_and_post_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            manifest_path = next((root / automation.VARIANTS_DIR_REL).glob("*.json"))
            variant = json.loads(manifest_path.read_text())
            variant["source_release_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(variant))
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                self.assertEqual(automation.eligible_variants(root), [])

            variant["source_release_sha256"] = source["source_release_sha256"]
            variant["page_post_text"] = "Copy no longer present in the released receipt."
            manifest_path.write_text(json.dumps(variant))
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                self.assertEqual(automation.eligible_variants(root), [])

    def test_variant_caption_path_must_match_the_ch2_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            manifest_path = next((root / automation.VARIANTS_DIR_REL).glob("*.json"))
            variant = json.loads(manifest_path.read_text())
            other_caption = root / "toonbaazi/production/episodes/tb-s01e01/other.srt"
            other_caption.write_bytes(b"another caption track")
            variant["captions_srt_path"] = "toonbaazi/production/episodes/tb-s01e01/other.srt"
            variant["captions_srt_sha256"] = _sha(other_caption.read_bytes())
            manifest_path.write_text(json.dumps(variant))
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                result = automation.schedule(root, queue_local_only=True)
            self.assertEqual(result["eligible_found"], 0)
            self.assertEqual(result["scheduled"], 0)

    def test_symlinked_queue_directory_is_rejected_without_writing_outside(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            outside = Path(tmp) / "outside"
            outside.mkdir()
            source, _ = self._write_variant(root)
            queue_dir = root / automation.QUEUE_DIR_REL
            queue_dir.parent.mkdir(parents=True, exist_ok=True)
            try:
                queue_dir.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                result = automation.schedule(root, queue_local_only=True)
            self.assertEqual(result["state"], "BLOCKED_UNSAFE_QUEUE_PATH")
            self.assertFalse(list(outside.iterdir()))

    def test_caption_ai_text_blocks_local_queue_even_with_a_passing_stored_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            captions_path = root / source["captions_srt_path"]
            captions_path.write_text("1\n00:00:00,000 --> 00:00:01,000\nAI-generated label\n", encoding="utf-8")
            captions_hash = _sha(captions_path.read_bytes())
            source["captions_srt_sha256"] = captions_hash
            manifest_path = next((root / automation.VARIANTS_DIR_REL).glob("*.json"))
            variant = json.loads(manifest_path.read_text(encoding="utf-8"))
            variant["captions_srt_sha256"] = captions_hash
            # The manifest receipt is stale-but-passing; the local queue must
            # rescan the hash-bound SRT rather than trust that stored claim.
            manifest_path.write_text(json.dumps(variant), encoding="utf-8")
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                result = automation.schedule(root, queue_local_only=True)
            self.assertEqual(result["eligible_found"], 0)
            self.assertEqual(result["scheduled"], 0)
            self.assertFalse((root / automation.QUEUE_DIR_REL).exists())

    def test_hash_mismatch_prevents_queueing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, _ = self._write_variant(root)
            manifest_path = next((root / automation.VARIANTS_DIR_REL).glob("*.json"))
            variant = json.loads(manifest_path.read_text())
            variant["rendered_video_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(variant))
            with patch.object(automation, "eligible_source_assets", return_value=[source]):
                result = automation.schedule(root, queue_local_only=True)
            self.assertEqual(result["eligible_found"], 0)
            self.assertEqual(result["scheduled"], 0)
            self.assertFalse((root / automation.QUEUE_DIR_REL).exists())


if __name__ == "__main__":
    unittest.main()
