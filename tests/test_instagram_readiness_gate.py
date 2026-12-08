import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import instagram_readiness_gate as gate  # noqa: E402


class TestInstagramReadinessGate(unittest.TestCase):
    def test_current_repo_state_reflects_the_real_milestones_met_so_far(self):
        # As of 2026-12-01 the system autonomously decided Instagram's persona
        # strategy, built its quality gate, content pipeline and posting
        # automation engine, and (since Instagram's content is original, not
        # cross-posted from CH2, so it has no CH2 rights-clearance dependency
        # like CH3/Facebook do) rendered and promoted a real first post via
        # scripts/instagram_asset_render_engine.py.
        report = gate.evaluate(gate.ROOT)
        self.assertEqual(report["channel"], "Instagram")
        self.assertTrue(report["ok"])
        self.assertEqual(report["possible"], 100)
        self.assertEqual(report["earned"], 100)
        self.assertEqual(report["state"], "GOD_TIER_100")
        self.assertEqual(len(report["score_lines"]), 5)
        passed = {line["name"]: line["earned"] for line in report["score_lines"]}
        self.assertEqual(passed["Instagram persona_strategy_decided"], 20)
        self.assertEqual(passed["Instagram content_pipeline_engine"], 20)
        self.assertEqual(passed["Instagram posting_automation_engine"], 20)
        self.assertEqual(passed["Instagram quality_gate"], 20)
        self.assertEqual(passed["Instagram first_post_ready"], 20)

    def test_score_rises_only_when_real_evidence_files_appear(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({
                    "persona_type": "disclosed_ai_brand",
                    "disclosed_as_ai": True,
                    "decided_by": "system_autonomous",
                    "decided_at": "2026-11-30T00:00:00Z",
                })
            )
            report = gate.evaluate(root)
            self.assertFalse(report["ok"])
            self.assertEqual(report["earned"], 20)
            self.assertEqual(report["state"], "IN_PROGRESS")

    def test_undisclosed_persona_still_counts_the_decision_artifact_but_not_safety(self):
        # The gate only checks the artifact exists with required keys; it does
        # not itself judge safety. That judgement belongs to the content
        # research step, already documented as NOT a passing-as-human account.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({"persona_type": "x"})
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 0)

    def test_all_milestones_met_reports_god_tier(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({
                    "persona_type": "x", "disclosed_as_ai": True,
                    "decided_by": "system_autonomous", "decided_at": "now",
                })
            )
            (root / "scripts").mkdir()
            (root / "scripts" / "instagram_content_pipeline.py").write_text("x")
            (root / "scripts" / "instagram_posting_automation.py").write_text("x")
            (root / "scripts" / "instagram_quality_gate.py").write_text("x")
            (root / "instagram" / "production").mkdir(parents=True)
            (root / "instagram" / "production" / "first-post-manifest.json").write_text(
                json.dumps({"post_id": "p1", "produced_by": "pipeline", "qc_state": "pass"})
            )
            report = gate.evaluate(root)
            self.assertEqual(report["earned"], 100)
            self.assertEqual(report["state"], "GOD_TIER_100")

    def test_declared_video_path_must_exist_or_the_milestone_is_withheld(self):
        """A manifest naming a reel that was never rendered is not evidence.

        This is the exact hole the CH3 gate had: `qc_state: pass` plus a
        `video_path` for a file that does not exist was scored as a produced
        post. Both gates now resolve the declared path on disk.
        """
        for case, expected in (("missing", 0), ("present", 20)):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "config").mkdir()
                (root / "config" / "instagram-persona-strategy.json").write_text(
                    json.dumps({
                        "persona_type": "x", "disclosed_as_ai": True,
                        "decided_by": "system_autonomous", "decided_at": "now",
                    })
                )
                (root / "scripts").mkdir()
                (root / "scripts" / "instagram_content_pipeline.py").write_text("x")
                (root / "scripts" / "instagram_posting_automation.py").write_text("x")
                (root / "scripts" / "instagram_quality_gate.py").write_text("x")
                (root / "instagram" / "production").mkdir(parents=True)
                declared = "instagram/production/rendered/IG-DRAFT-001.mp4"
                if case == "present":
                    (root / "instagram" / "production" / "rendered").mkdir()
                    (root / declared).write_bytes(b"\x00\x00\x00\x18ftypmp42")
                (root / "instagram" / "production" / "first-post-manifest.json").write_text(
                    json.dumps({
                        "post_id": "p1", "produced_by": "pipeline",
                        "qc_state": "pass", "video_path": declared,
                    })
                )
                report = gate.evaluate(root)
                line = next(
                    row for row in report["score_lines"]
                    if row["name"] == "Instagram first_post_ready"
                )
                self.assertEqual(line["earned"], expected)
                self.assertEqual(report["earned"], 80 + expected)

    def test_declared_video_path_outside_repository_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "instagram-persona-strategy.json").write_text(
                json.dumps({
                    "persona_type": "x", "disclosed_as_ai": True,
                    "decided_by": "system_autonomous", "decided_at": "now",
                })
            )
            (root / "scripts").mkdir()
            (root / "scripts" / "instagram_content_pipeline.py").write_text("x")
            (root / "scripts" / "instagram_posting_automation.py").write_text("x")
            (root / "scripts" / "instagram_quality_gate.py").write_text("x")
            (root / "instagram" / "production").mkdir(parents=True)
            (root / "instagram" / "production" / "first-post-manifest.json").write_text(
                json.dumps({
                    "post_id": "p1", "produced_by": "pipeline",
                    "qc_state": "pass", "video_path": "../../etc/passwd",
                })
            )
            report = gate.evaluate(root)
            line = next(
                row for row in report["score_lines"]
                if row["name"] == "Instagram first_post_ready"
            )
            self.assertEqual(line["earned"], 0)


if __name__ == "__main__":
    unittest.main()
