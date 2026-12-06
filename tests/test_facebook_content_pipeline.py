import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_content_pipeline as engine  # noqa: E402


class TestFacebookContentPipeline(unittest.TestCase):
    def test_refuses_to_build_without_an_existing_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(engine.build_draft(root))

    def test_review_status_alone_never_claims_a_facebook_source_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({"strategy_type": "x", "source_channels": ["CH2"]})
            )
            ep_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            ep_dir.mkdir(parents=True)
            (ep_dir / "review-status.json").write_text(
                json.dumps({"checks": {"asset_rights": "waiting-evidence", "other": "pass"}})
            )
            decision = engine.build_draft(root)
            self.assertFalse(decision["asset"]["source_rights_cleared"])
            self.assertFalse(decision["qc"]["ok"])

            (ep_dir / "review-status.json").write_text(
                json.dumps({"checks": {"asset_rights": "pass", "other": "pass"}})
            )
            decision2 = engine.build_draft(root)
            self.assertFalse(decision2["asset"]["source_rights_cleared"])
            self.assertEqual(decision2["asset"]["source_channel"], None)
            self.assertEqual(decision2["asset"]["source_qc_state"], "pending")
            self.assertFalse(decision2["qc"]["ok"])

    def test_unreleased_source_stays_an_unpublishable_facebook_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({"strategy_type": "x", "source_channels": ["CH2"]})
            )
            decision = engine.build_draft(root)
            self.assertFalse(decision["asset"]["captions_attached"])
            self.assertTrue(decision["asset"]["draft_placeholder"])
            self.assertIn("separately released CH2 source", decision["asset"]["page_post_text"])
            self.assertFalse(decision["qc"]["ok"])

    def test_verified_release_is_the_only_way_to_mark_source_cleared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({"strategy_type": "x", "source_channels": ["CH2"]})
            )
            release = {
                "source_channel": "CH2",
                "rights_cleared": True,
                "source_qc_state": "pass",
                "facebook_post_text": (
                    "Toonbaazi ki monsoon mystery mein Golu ko ek secret chunna hai. "
                    "Aapko pehla clue kaunsa dikha?"
                ),
            }
            with patch.object(engine, "eligible_source_assets", return_value=[release]):
                decision = engine.build_draft(root)
            self.assertTrue(decision["asset"]["source_rights_cleared"])
            self.assertEqual(decision["asset"]["source_channel"], "CH2")
            self.assertEqual(decision["asset"]["page_post_text"], release["facebook_post_text"])
            self.assertEqual(decision["asset"]["source_page_post_text"], release["facebook_post_text"])
            recommendation = decision["asset"]["facebook_copy_recommendation"]
            self.assertEqual(recommendation["state"], "READY_FOR_REVIEW")
            self.assertTrue(recommendation["recommendation_only"])
            self.assertTrue(recommendation["review_required"])
            self.assertTrue(recommendation["page_post_text_preserved"])
            self.assertEqual(recommendation["post_text"].splitlines()[0], recommendation["hook"])
            self.assertEqual(decision["asset"]["page_post_hook"], recommendation["hook"])
            self.assertEqual(decision["asset"]["muted_hook"], recommendation["hook"])
            self.assertEqual(recommendation["hook"], release["facebook_post_text"].split(".", 1)[0] + ".")
            self.assertTrue(decision["asset"]["captions_attached"])
            self.assertFalse(decision["asset"]["premium_graded"])
            self.assertLess(decision["asset"]["premium_score"], 100)
            seo = decision["asset"]["caption_seo"]
            self.assertEqual(seo["channel_id"], "Facebook")
            self.assertEqual(seo["source_channel"], "CH2")
            self.assertTrue(seo["seo_title"])
            self.assertNotEqual(seo["caption"], decision["asset"]["page_post_text"])
            self.assertFalse(decision["qc"]["ok"])  # it is still a draft placeholder

    def test_run_writes_draft_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({"strategy_type": "x", "source_channels": ["CH2"]})
            )
            exit_code = engine.run(root, "FB-DRAFT-001")
            self.assertEqual(exit_code, 1)  # CH2 rights not cleared in this isolated fixture
            self.assertTrue((root / "facebook" / "production" / "drafts" / "FB-DRAFT-001.json").is_file())

    def test_run_returns_nonzero_when_no_strategy_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(engine.run(root), 1)


if __name__ == "__main__":
    unittest.main()
