import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import instagram_content_pipeline as engine  # noqa: E402


class TestInstagramContentPipeline(unittest.TestCase):
    def test_refuses_to_build_without_an_existing_persona_strategy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(engine.build_draft(root))

    def test_disclosed_persona_produces_a_caption_with_a_disclosure_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({"persona_type": "x", "disclosed_as_ai": True})
            )
            decision = engine.build_draft(root)
            self.assertTrue(decision["asset"]["disclosed_as_ai"])
            self.assertIn("ai", decision["asset"]["caption"].casefold())
            self.assertTrue(decision["asset"]["draft_placeholder"])
            self.assertFalse(decision["qc"]["ok"], "a planning scaffold is not a production-ready post")
            self.assertTrue(any("placeholder" in failure for failure in decision["qc"]["failures"]))

    def test_undisclosed_persona_strategy_produces_a_caption_that_fails_qc(self):
        # The engine does not quietly fix an unsafe persona decision for the
        # caller; it reflects it honestly and lets the quality gate reject it.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({"persona_type": "x", "disclosed_as_ai": False})
            )
            decision = engine.build_draft(root)
            self.assertFalse(decision["asset"]["disclosed_as_ai"])
            self.assertFalse(decision["qc"]["ok"])

    def test_run_writes_draft_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({"persona_type": "x", "disclosed_as_ai": True})
            )
            exit_code = engine.run(root, "IG-DRAFT-001")
            self.assertEqual(exit_code, 1)
            draft_path = root / "instagram" / "production" / "drafts" / "IG-DRAFT-001.json"
            self.assertTrue(draft_path.is_file())
            self.assertTrue(json.loads(draft_path.read_text())["draft_placeholder"])

    def test_run_returns_nonzero_when_no_strategy_decided(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(engine.run(root), 1)


if __name__ == "__main__":
    unittest.main()

    def test_daily_draft_carries_playbook_goal_and_cta_directive(self):
        # Owner-shared viral-reel playbook (config/ig-reel-playbook.json):
        # every daily reel declares ONE goal and its matching CTA directive.
        built = engine.build_daily_production_draft(engine.ROOT, advance_rotation=False)
        self.assertIsNotNone(built)
        asset = built["asset"]
        self.assertIn(asset["reel_goal"], {"followers", "comments", "saves", "shares", "leads_sales"})
        self.assertTrue(asset["cta_directive"].strip())
        self.assertTrue(built["qc"]["ok"])
