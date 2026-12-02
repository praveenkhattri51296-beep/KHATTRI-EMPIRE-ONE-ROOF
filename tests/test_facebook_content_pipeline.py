import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_content_pipeline as pipeline  # noqa: E402


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestFacebookContentPipeline(unittest.TestCase):
    def _strategy(self, root: Path) -> None:
        config = root / "config"
        config.mkdir(exist_ok=True)
        (config / "facebook-content-strategy.json").write_text(json.dumps({
            "strategy_type": "crosspost_plus_native_sound_off_captions",
            "source_channels": ["CH2"],
            "native_presentation": {"profile_id": "FACEBOOK_NATIVE_CUT_V1"},
        }), encoding="utf-8")
        contract = pipeline.facebook_crosspost_engine.ROOT / pipeline.facebook_crosspost_engine.SOURCE_RELEASE_CONTRACT_REL
        (config / "facebook-source-release-contract.json").write_bytes(contract.read_bytes())

    def test_refuses_to_build_without_an_existing_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(pipeline.build_draft(Path(tmp)))

    def test_review_status_alone_never_self_clears_facebook_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._strategy(root)
            ep_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            ep_dir.mkdir(parents=True)
            (ep_dir / "review-status.json").write_text(json.dumps({
                "episode": "tb-s01e01", "checks": {"asset_rights": "pass", "other": "pass"},
            }), encoding="utf-8")
            decision = pipeline.build_draft(root)
            self.assertFalse(decision["asset"]["source_rights_cleared"])
            self.assertEqual(decision["asset"]["source_qc_state"], "pending")
            self.assertTrue(decision["asset"]["draft_placeholder"])
            self.assertFalse(decision["qc"]["ok"])

    def test_exact_ch2_release_can_clear_source_but_not_the_final_facebook_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._strategy(root)
            ep_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            ep_dir.mkdir(parents=True)
            video_rel = "toonbaazi/production/episodes/tb-s01e01/final.mp4"
            srt_rel = "toonbaazi/production/episodes/tb-s01e01/final.srt"
            video_bytes = b"video"
            srt_bytes = b"caption"
            (root / video_rel).write_bytes(video_bytes)
            (root / srt_rel).write_bytes(srt_bytes)
            review_bytes = json.dumps({
                "episode": "tb-s01e01",
                "checks": {name: "pass" for name in sorted(pipeline.facebook_crosspost_engine.REQUIRED_REVIEW_CHECKS)},
            }, sort_keys=True).encode()
            review_path = ep_dir / "review-status.json"
            review_path.write_bytes(review_bytes)
            release = {
                "schema": "CH2_FACEBOOK_SOURCE_RELEASE_V1",
                "source_channel": "CH2",
                "episode": "tb-s01e01",
                "release_state": "READY",
                "source_video_path": video_rel,
                "source_video_sha256": _sha(video_bytes),
                "captions_srt_path": srt_rel,
                "captions_srt_sha256": _sha(srt_bytes),
                "review_status_sha256": _sha(review_bytes),
                "facebook_post_text": "Facebook-native caption copy.",
                "draft_placeholder": False,
            }
            (ep_dir / "facebook-source-release.json").write_text(json.dumps(release), encoding="utf-8")
            with patch.object(
                pipeline.facebook_crosspost_engine.rights_clearance_gate,
                "evaluate",
                return_value=({"state": "VERIFIED", "full_rights_cleared": True}, []),
            ):
                decision = pipeline.build_draft(root)
            self.assertTrue(decision["asset"]["source_rights_cleared"])
            self.assertEqual(decision["asset"]["source_qc_state"], "pass")
            self.assertTrue(decision["asset"]["draft_placeholder"])
            self.assertFalse(decision["qc"]["ok"], "a cleared source is not yet a rendered Facebook variant")

    def test_captions_are_not_claimed_until_native_render_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._strategy(root)
            decision = pipeline.build_draft(root)
            self.assertFalse(decision["asset"]["captions_attached"])
            self.assertEqual(decision["asset"]["state"], "EDITORIAL_DRAFT_NOT_A_RENDERED_OR_PUBLISHABLE_POST")

    def test_run_writes_nonpublishable_editorial_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._strategy(root)
            exit_code = pipeline.run(root, "FB-DRAFT-001")
            self.assertEqual(exit_code, 1)
            draft_path = root / "facebook" / "production" / "drafts" / "FB-DRAFT-001.json"
            self.assertTrue(draft_path.is_file())
            self.assertTrue(json.loads(draft_path.read_text())["draft_placeholder"])

    def test_run_returns_nonzero_when_no_strategy_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(pipeline.run(Path(tmp)), 1)


if __name__ == "__main__":
    unittest.main()
