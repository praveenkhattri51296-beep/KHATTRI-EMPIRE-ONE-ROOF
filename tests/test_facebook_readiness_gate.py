import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import facebook_readiness_gate as gate  # noqa: E402


class TestFacebookReadinessGate(unittest.TestCase):
    def test_current_repo_state_reflects_the_real_milestones_met_so_far(self):
        # As of 2026-11-30 the system autonomously decided Facebook's content
        # strategy (config/facebook-content-strategy.json) and built its
        # automated quality gate (scripts/facebook_quality_gate.py) and its
        # content pipeline (scripts/facebook_content_pipeline.py), but has not
        # yet built the dedicated cross-post integration engine or promoted a
        # draft to the first-post manifest.
        report = gate.evaluate(gate.ROOT)
        self.assertEqual(report["channel"], "Facebook")
        self.assertEqual(report["possible"], 100)
        self.assertEqual(report["earned"], 60)
        self.assertEqual(report["state"], "IN_PROGRESS")
        self.assertEqual(len(report["score_lines"]), 5)
        passed = {line["name"]: line["earned"] for line in report["score_lines"]}
        self.assertEqual(passed["Facebook page_strategy_decided"], 20)
        self.assertEqual(passed["Facebook content_pipeline_engine"], 20)
        self.assertEqual(passed["Facebook crosspost_integration_engine"], 0)
        self.assertEqual(passed["Facebook quality_gate"], 20)
        self.assertEqual(passed["Facebook first_post_ready"], 0)

    def test_score_rises_only_when_real_evidence_files_appear(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({
                    "strategy_type": "crosspost_plus_native",
                    "source_channels": ["CH2", "CH3"],
                    "decided_by": "system_autonomous",
                    "decided_at": "2026-11-30T00:00:00Z",
                })
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 20)
            self.assertEqual(report["state"], "IN_PROGRESS")

    def test_incomplete_json_evidence_does_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({"strategy_type": "x"})
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 0)

    def test_all_milestones_met_reports_god_tier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "facebook-content-strategy.json").write_text(
                json.dumps({
                    "strategy_type": "x", "source_channels": ["CH2"],
                    "decided_by": "system_autonomous", "decided_at": "now",
                })
            )
            (root / "scripts").mkdir()
            (root / "scripts" / "facebook_content_pipeline.py").write_text("x")
            (root / "scripts" / "facebook_crosspost_engine.py").write_text("x")
            (root / "scripts" / "facebook_quality_gate.py").write_text("x")
            (root / "facebook" / "production").mkdir(parents=True)
            (root / "facebook" / "production" / "first-post-manifest.json").write_text(
                json.dumps({"post_id": "p1", "produced_by": "pipeline", "qc_state": "pass"})
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 100)
            self.assertEqual(report["state"], "GOD_TIER_100")


if __name__ == "__main__":
    unittest.main()
