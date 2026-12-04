from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts import ch2_automated_animatic_qc as animatic_qc

ROOT = Path(__file__).resolve().parents[1]
EP01_DIR = ROOT / "toonbaazi" / "production" / "episodes" / "tb-s01e01"


class Ch2AutomatedAnimaticQcTests(unittest.TestCase):
    def test_ep01_animatic_qc_passes_with_honest_boundaries(self) -> None:
        report = animatic_qc.evaluate_animatic_qc(EP01_DIR)
        self.assertTrue(report["ok"], report.get("failures"))
        self.assertEqual(report["verdict"], "PASS_DETERMINISTIC_BLUEPRINT_QC")
        self.assertEqual(report["metrics"]["shot_count"], 42)
        self.assertEqual(report["metrics"]["runtime_seconds"], 510)
        self.assertEqual(report["metrics"]["timeline_covered_seconds"], 510)
        self.assertEqual(report["metrics"]["dialogue_cues_mapped"], 47)
        self.assertEqual(report["metrics"]["dialogue_cues_total"], 47)
        self.assertEqual(report["metrics"]["retention_watchpoints_count"], 25)
        bounds = report["honesty_boundaries"]
        self.assertIs(bounds["claims_human_observation"], False)
        self.assertIs(bounds["claims_rendered_animatic"], False)
        self.assertIs(bounds["claims_final_render_qc"], False)
        self.assertIs(bounds["authorizes_publish"], False)

    def test_committed_report_matches_live_evaluation(self) -> None:
        report_path = EP01_DIR / "automated-animatic-qc-report.json"
        self.assertTrue(report_path.is_file(), "automated-animatic-qc-report.json must exist")
        committed = json.loads(report_path.read_text(encoding="utf-8"))
        live = animatic_qc.evaluate_animatic_qc(EP01_DIR)
        self.assertEqual(committed, live)

    def test_detects_timeline_gap_and_unmapped_cue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_copy = Path(tmp) / "tb-s01e01"
            shutil.copytree(EP01_DIR, ep_copy)
            plan_path = ep_copy / "active-animatic-plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan["shots"][0]["end"] = 10
            plan["shots"][0]["cues"] = []
            plan_path.write_text(json.dumps(plan), encoding="utf-8")

            report = animatic_qc.evaluate_animatic_qc(ep_copy)
            self.assertFalse(report["ok"])
            self.assertEqual(report["verdict"], "FAIL")
            joined = "\n".join(report["failures"])
            self.assertIn("timeline_gap_or_overlap", joined)
            self.assertIn("unmapped_dialogue_cues", joined)


if __name__ == "__main__":
    unittest.main()
