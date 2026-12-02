import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_decision_engine as engine  # noqa: E402


def _write_direction(root: Path, **overrides) -> None:
    (root / "config").mkdir(exist_ok=True)
    doc = {"niche": "test niche", "style": "test style", "disclosed_as_ai": True}
    doc.update(overrides)
    (root / "config" / "ch3-content-direction.json").write_text(json.dumps(doc))


def _write_voice_identity(root: Path, **overrides) -> None:
    doc = {
        "host_name": "CH3 RESEARCH DESK",
        "voice_id": "voice-09",
        "identity_state": "SYSTEM_SELECTED",
    }
    doc.update(overrides)
    (root / "config" / "ch3-voice-identity.json").write_text(json.dumps(doc))


def _write_rights_ledger(root: Path, **overrides) -> None:
    doc = {
        "sources": [{"asset_type": "narration_voice", "cleared": True}],
        "all_sources_cleared": True,
    }
    doc.update(overrides)
    (root / "config" / "ch3-asset-rights-ledger.json").write_text(json.dumps(doc))


class TestCh3DecisionEngine(unittest.TestCase):
    def test_refuses_to_decide_without_an_existing_content_direction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(engine.decide_next_draft(root))

    def test_draft_uses_ch3s_own_voice_identity_not_ch2s_cast(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            _write_voice_identity(root)
            decision = engine.decide_next_draft(root)
            self.assertIsNotNone(decision)
            self.assertEqual(decision["asset"]["voice_roles"], ["CH3 RESEARCH DESK"])

    def test_unselected_voice_identity_yields_no_voice_roles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            _write_voice_identity(root, identity_state="PENDING")
            decision = engine.decide_next_draft(root)
            self.assertEqual(decision["asset"]["voice_roles"], [])
            self.assertFalse(decision["qc"]["ok"])

    def test_rights_cleared_is_read_from_real_ch3_ledger_not_assumed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            _write_voice_identity(root)
            _write_rights_ledger(root, all_sources_cleared=False)
            decision = engine.decide_next_draft(root)
            self.assertFalse(decision["asset"]["rights_cleared"])
            self.assertFalse(decision["qc"]["ok"])

            _write_rights_ledger(root, all_sources_cleared=True)
            decision2 = engine.decide_next_draft(root)
            self.assertTrue(decision2["asset"]["rights_cleared"])

    def test_rights_ledger_with_any_uncleared_source_fails_even_if_flag_true(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            _write_voice_identity(root)
            _write_rights_ledger(
                root,
                sources=[{"asset_type": "narration_voice", "cleared": True},
                         {"asset_type": "music", "cleared": False}],
                all_sources_cleared=True,
            )
            decision = engine.decide_next_draft(root)
            self.assertFalse(decision["asset"]["rights_cleared"])

    def test_hook_passes_ch1_style_you_addressing_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root, niche="mystery shorts", style="fast-cut")
            decision = engine.decide_next_draft(root)
            self.assertIn("you", decision["asset"]["hook"].casefold())

    def test_run_writes_draft_file_and_exits_nonzero_when_qc_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            exit_code = engine.run(root, "CH3-DRAFT-001")
            self.assertEqual(exit_code, 1)
            self.assertTrue((root / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json").is_file())

    def test_run_passes_and_exits_zero_when_ch3_fully_decoupled_from_ch2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            _write_voice_identity(root)
            _write_rights_ledger(root)
            exit_code = engine.run(root, "CH3-DRAFT-001")
            self.assertEqual(exit_code, 0)

    def test_run_returns_nonzero_when_no_direction_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(engine.run(root), 1)


if __name__ == "__main__":
    unittest.main()
