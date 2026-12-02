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

    def test_ch3_drafts_are_never_eligible_even_if_self_claimed_rights_cleared(self):
        # CH3 was pivoted (2026-11-30) to a standalone disclosed-AI identity,
        # independent of CH2/Facebook. Facebook's own strategy no longer
        # lists CH3 as a source channel, so CH3 drafts must never surface
        # here even if CH3's own rights_cleared is honestly true.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            drafts_dir = root / "ch3" / "production" / "drafts"
            drafts_dir.mkdir(parents=True)
            (drafts_dir / "CH3-DRAFT-001.json").write_text(json.dumps({
                "slot_id": "CH3-DRAFT-001", "rights_cleared": True,
            }))
            result = engine.build_manifest(root)
            self.assertEqual(result["eligible_count"], 0)

    def test_current_repo_state_has_nothing_eligible_yet(self):
        # As of 2026-11-30 CH2's asset_rights is still waiting-evidence, and
        # CH3 (now a standalone identity) is never a Facebook source channel
        # regardless of its own state.
        result = engine.build_manifest(engine.ROOT)
        self.assertEqual(result["eligible_count"], 0)


if __name__ == "__main__":
    unittest.main()
