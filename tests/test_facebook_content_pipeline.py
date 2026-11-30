import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_content_pipeline as engine  # noqa: E402


class TestFacebookContentPipeline(unittest.TestCase):
    def test_refuses_to_build_without_an_existing_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(engine.build_draft(root))

    def test_source_rights_are_read_from_real_ch2_review_status_not_assumed(self):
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
            self.assertTrue(decision2["asset"]["source_rights_cleared"])
            self.assertEqual(decision2["asset"]["source_qc_state"], "pass")
            self.assertTrue(decision2["qc"]["ok"], decision2["qc"]["failures"])

    def test_captions_are_always_attached_by_this_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({"strategy_type": "x", "source_channels": ["CH2"]})
            )
            decision = engine.build_draft(root)
            self.assertTrue(decision["asset"]["captions_attached"])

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
