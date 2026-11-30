import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_crosspost_engine as engine  # noqa: E402


class TestFacebookCrosspostEngine(unittest.TestCase):
    def test_no_evidence_files_means_honestly_empty_eligible_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = engine.build_manifest(Path(tmp))
            self.assertEqual(result["eligible_count"], 0)
            self.assertEqual(result["eligible"], [])

    def test_ch2_not_rights_cleared_is_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ep_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            ep_dir.mkdir(parents=True)
            (ep_dir / "review-status.json").write_text(json.dumps({
                "episode": "tb-s01e01", "checks": {"asset_rights": "waiting-evidence"},
            }))
            result = engine.build_manifest(root)
            self.assertEqual(result["eligible_count"], 0)

    def test_ch2_rights_cleared_is_included(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ep_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            ep_dir.mkdir(parents=True)
            (ep_dir / "review-status.json").write_text(json.dumps({
                "episode": "tb-s01e01", "checks": {"asset_rights": "pass"},
            }))
            result = engine.build_manifest(root)
            self.assertEqual(result["eligible_count"], 1)
            self.assertEqual(result["eligible"][0]["source_channel"], "CH2")

    def test_ch3_draft_self_claim_of_rights_cleared_is_trusted_only_from_the_file_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drafts_dir = root / "ch3" / "production" / "drafts"
            drafts_dir.mkdir(parents=True)
            (drafts_dir / "CH3-DRAFT-001.json").write_text(json.dumps({
                "slot_id": "CH3-DRAFT-001", "rights_cleared": False,
            }))
            (drafts_dir / "CH3-DRAFT-002.json").write_text(json.dumps({
                "slot_id": "CH3-DRAFT-002", "rights_cleared": True,
            }))
            result = engine.build_manifest(root)
            self.assertEqual(result["eligible_count"], 1)
            self.assertEqual(result["eligible"][0]["slot_id"], "CH3-DRAFT-002")

    def test_current_repo_state_has_nothing_eligible_yet(self):
        # As of 2026-11-30 CH2's asset_rights is still waiting-evidence and
        # the one real CH3 draft is honestly marked rights_cleared: false.
        result = engine.build_manifest(engine.ROOT)
        self.assertEqual(result["eligible_count"], 0)


if __name__ == "__main__":
    unittest.main()
