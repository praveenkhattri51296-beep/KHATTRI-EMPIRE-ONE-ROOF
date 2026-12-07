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
        "voice_id": "kokoro_onnx:am_michael",
        "identity_state": "OWNER_CONFIRMED_LOCKED",
    }
    doc.update(overrides)
    (root / "config" / "ch3-voice-identity.json").write_text(json.dumps(doc))


def _write_rights_ledger(root: Path, **overrides) -> None:
    doc = {
        "schema": "CH3_ASSET_RIGHTS_LEDGER_V1",
        "channel": "CH3",
        "sources": [
            {
                "asset_type": "narration_voice",
                "source": "Synthetic CH3 narration fixture",
                "rights_basis": "synthetic test fixture only",
                "cleared": True,
            },
            {
                "asset_type": "on_screen_visuals_and_captions",
                "source": "Synthetic CH3 visual fixture",
                "rights_basis": "synthetic test fixture only",
                "cleared": True,
            },
        ],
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
                sources=[
                    {"asset_type": "narration_voice", "source": "voice", "rights_basis": "synthetic", "cleared": True},
                    {"asset_type": "music", "source": "music", "rights_basis": "test", "cleared": False},
                ],
                all_sources_cleared=True,
            )
            decision = engine.decide_next_draft(root)
            self.assertFalse(decision["asset"]["rights_cleared"])

    def test_hook_is_specific_curiosity_led_and_first_in_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root, niche="mystery shorts", style="fast-cut")
            decision = engine.decide_next_draft(root)
            hook = decision["asset"]["hook"]
            self.assertIn("you", hook.casefold())
            self.assertIn("signal a trend", hook)
            self.assertIn("source", hook)
            self.assertEqual(decision["asset"]["caption"].splitlines()[0], hook)
            self.assertNotIn("what can you verify about this topic", hook.casefold())

    def test_run_writes_draft_file_and_exits_nonzero_when_qc_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            exit_code = engine.run(root, "CH3-DRAFT-001")
            self.assertEqual(exit_code, 1)
            self.assertTrue((root / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json").is_file())

    def test_structural_placeholder_stays_blocked_even_when_voice_and_rights_are_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_direction(root)
            _write_voice_identity(root)
            _write_rights_ledger(root)
            exit_code = engine.run(root, "CH3-DRAFT-001")
            self.assertEqual(exit_code, 1)
            draft = json.loads((root / "ch3" / "production" / "drafts" / "CH3-DRAFT-001.json").read_text())
            self.assertTrue(draft["draft_placeholder"])

    def test_run_returns_nonzero_when_no_direction_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(engine.run(root), 1)


if __name__ == "__main__":
    unittest.main()
