import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ch3_readiness_gate as gate  # noqa: E402


class TestCh3ReadinessGate(unittest.TestCase):
    def test_current_repo_state_reflects_the_real_milestones_met_so_far(self):
        # DELIBERATE CHANGE (2026-12-08): this test previously asserted
        # ``earned == 100`` and ``GOD_TIER_100``. That was wrong. The committed
        # ch3/production/first-asset-manifest.json declares
        # ``video_path: ch3/production/rendered/CH3-DRAFT-001.mp4`` and that file
        # does not exist (``ch3/production/rendered/`` is not even present), so
        # the gate was awarding 20 points to a paper-only claim.
        #
        # The gate now verifies that a declared ``video_path`` resolves to a
        # real, non-empty file inside the repository. The four engine/decision
        # milestones still stand (40 + 20 + 20 = the same 80 they always
        # legitimately earned); only the unproven one is withheld.
        #
        # The protection this test was written for -- catching silent score
        # drift in either direction -- is unchanged: the expected numbers are
        # still exact and still fail if the roster of met milestones moves.
        # test_declared_video_path_must_exist_or_the_milestone_is_withheld
        # below pins the specific lie this gate used to accept.
        report = gate.evaluate(gate.ROOT)
        self.assertEqual(report["channel"], "CH3")
        self.assertFalse(report["ok"], "CH3 cannot be 100 while its declared render is absent")
        self.assertEqual(report["possible"], 100)
        self.assertEqual(report["earned"], 80)
        self.assertEqual(report["state"], "IN_PROGRESS")
        self.assertEqual(len(report["score_lines"]), 5)
        passed = {line["name"]: line["earned"] for line in report["score_lines"]}
        self.assertEqual(passed["CH3 content_direction_decided"], 20)
        self.assertEqual(passed["CH3 trend_research_engine"], 20)
        self.assertEqual(passed["CH3 decision_engine"], 20)
        self.assertEqual(passed["CH3 quality_gate"], 20)
        self.assertEqual(passed["CH3 first_asset_produced"], 0)

    def test_declared_video_path_must_exist_or_the_milestone_is_withheld(self):
        """A manifest naming a render that was never produced is not evidence."""
        for case, expected_image in (("missing", 0), ("present", 20)):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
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
                declared = "ch3/production/rendered/CH3-DRAFT-001.mp4"
                if case == "present":
                    (root / "ch3" / "production" / "rendered").mkdir()
                    (root / declared).write_bytes(b"\x00\x00\x00\x18ftypmp42")
                (root / "ch3" / "production" / "first-asset-manifest.json").write_text(
                    json.dumps({
                        "asset_id": "a1", "produced_by": "pipeline",
                        "qc_state": "pass", "video_path": declared,
                    })
                )
                report = gate.evaluate(root)
                line = next(
                    row for row in report["score_lines"]
                    if row["name"] == "CH3 first_asset_produced"
                )
                self.assertEqual(line["earned"], expected_image)
                # The older-style manifest with no video_path claim still counts,
                # so this guard cannot retroactively void legitimate evidence.
                self.assertEqual(report["earned"], 80 + expected_image)

    def test_declared_video_path_outside_repository_is_rejected(self):
        """A path escaping the repo must not be accepted as proof."""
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
                json.dumps({
                    "asset_id": "a1", "produced_by": "pipeline",
                    "qc_state": "pass", "video_path": "../../etc/passwd",
                })
            )
            report = gate.evaluate(root)
            line = next(
                row for row in report["score_lines"]
                if row["name"] == "CH3 first_asset_produced"
            )
            self.assertEqual(line["earned"], 0)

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
