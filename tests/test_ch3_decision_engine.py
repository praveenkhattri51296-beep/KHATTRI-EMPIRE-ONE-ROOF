import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_decision_engine as engine  # noqa: E402


class TestCh3DecisionEngine(unittest.TestCase):
    def test_refuses_to_decide_without_an_existing_content_direction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(engine.decide_next_draft(root))

    def test_draft_uses_only_owner_confirmed_locked_voices_not_all_cast_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({"niche": "test niche", "style": "test style"})
            )
            voice_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            voice_dir.mkdir(parents=True)
            (voice_dir / "voice-casting-lock.json").write_text(json.dumps({
                "cast": {
                    "ROCKY": {"identity_state": "OWNER_CONFIRMED_LOCKED"},
                    "KHATTRI": {"identity_state": "OWNER_CONFIRMED_LOCKED"},
                    "GOLU": {"identity_state": "NO_USABLE_SAMPLE_IN_DRIVE"},
                }
            }))
            decision = engine.decide_next_draft(root)
            self.assertIsNotNone(decision)
            self.assertEqual(decision["asset"]["voice_roles"], ["KHATTRI", "ROCKY"])

    def test_rights_cleared_is_read_from_real_ch2_review_status_not_assumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({"niche": "x", "style": "y"})
            )
            ep_dir = root / "toonbaazi" / "production" / "episodes" / "tb-s01e01"
            ep_dir.mkdir(parents=True)
            (ep_dir / "review-status.json").write_text(
                json.dumps({"checks": {"asset_rights": "waiting-evidence"}})
            )
            decision = engine.decide_next_draft(root)
            self.assertFalse(decision["asset"]["rights_cleared"])
            self.assertFalse(decision["qc"]["ok"])

            (ep_dir / "review-status.json").write_text(
                json.dumps({"checks": {"asset_rights": "pass"}})
            )
            decision2 = engine.decide_next_draft(root)
            self.assertTrue(decision2["asset"]["rights_cleared"])

    def test_hook_passes_ch1_style_you_addressing_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({"niche": "mystery shorts", "style": "fast-cut"})
            )
            decision = engine.decide_next_draft(root)
            self.assertIn("you", decision["asset"]["hook"].casefold())

    def test_run_writes_draft_file_and_exits_nonzero_when_qc_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({"niche": "x", "style": "y"})
            )
            exit_code = engine.run(root, "CH3-DRAFT-001")
            self.assertEqual(exit_code, 1)
            self.assertTrue((root / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json").is_file())

    def test_run_returns_nonzero_when_no_direction_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(engine.run(root), 1)


if __name__ == "__main__":
    unittest.main()
