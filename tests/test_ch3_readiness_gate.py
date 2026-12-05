import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_readiness_gate as gate  # noqa: E402


class TestCh3ReadinessGate(unittest.TestCase):
    def test_current_repo_state_reflects_the_real_milestones_met_so_far(self):
        # As of 2026-11-30 CH3 was re-pivoted to a standalone disclosed-AI
        # research desk (config/ch3-content-direction.json), decoupled from
        # CH2's IP/voices/rights entirely (config/ch3-voice-identity.json,
        # config/ch3-asset-rights-ledger.json). Its own first draft now
        # genuinely passes its own quality gate and has a real rendered
        # first-asset manifest on disk.
        # This test exists to catch silent score drift either direction.
        report = gate.evaluate(gate.ROOT)
        self.assertEqual(report["channel"], "CH3")
        self.assertTrue(report["ok"])
        self.assertEqual(report["possible"], 100)
        self.assertEqual(report["earned"], 100)
        self.assertEqual(report["state"], "GOD_TIER_100")
        self.assertEqual(len(report["score_lines"]), 5)
        passed = {line["name"]: line["earned"] for line in report["score_lines"]}
        self.assertEqual(passed["CH3 content_direction_decided"], 20)
        self.assertEqual(passed["CH3 trend_research_engine"], 20)
        self.assertEqual(passed["CH3 decision_engine"], 20)
        self.assertEqual(passed["CH3 quality_gate"], 20)
        self.assertEqual(passed["CH3 first_asset_produced"], 20)

    def test_score_rises_only_when_real_evidence_files_appear(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({
                    "niche": "sci-fi shorts",
                    "style": "fast-cut",
                    "decided_by": "system_autonomous",
                    "decided_at": "2026-11-30T00:00:00Z",
                })
            )
            (root / "scripts").mkdir()
            (root / "scripts" / "ch3_trend_research.py").write_text("# stub\n")
            report = gate.evaluate(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["earned"], 40)
            self.assertEqual(report["state"], "IN_PROGRESS")

    def test_malformed_json_evidence_does_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text("{not valid json")
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 0)

    def test_incomplete_json_evidence_does_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({"niche": "sci-fi shorts"})
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 0)

    def test_all_milestones_met_reports_god_tier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "ch3-content-direction.json").write_text(
                json.dumps({
                    "niche": "x", "style": "y",
                    "decided_by": "system_autonomous", "decided_at": "now",
                })
            )
            (root / "scripts").mkdir()
            (root / "scripts" / "ch3_trend_research.py").write_text("x")
            (root / "scripts" / "ch3_decision_engine.py").write_text("x")
            (root / "scripts" / "ch3_quality_gate.py").write_text("x")
            (root / "ch3" / "production").mkdir(parents=True)
            (root / "ch3" / "production" / "first-asset-manifest.json").write_text(
                json.dumps({"asset_id": "a1", "produced_by": "pipeline", "qc_state": "pass"})
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 100)
            self.assertEqual(report["state"], "GOD_TIER_100")


if __name__ == "__main__":
    unittest.main()
