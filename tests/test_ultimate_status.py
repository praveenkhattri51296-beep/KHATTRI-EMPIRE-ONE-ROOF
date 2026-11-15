import json
import unittest

from test_ultimate_status_safety import invoke_synthetic, synthetic_doctor


class UltimateStatusTests(unittest.TestCase):
    def test_report_is_honest_complete_and_fail_closed(self):
        # Legacy orchestration may read protected data; use only mocked children
        # and a disposable, explicitly synthetic input tree in this test.
        code, report, _ = invoke_synthetic((True, json.dumps(synthetic_doctor())))
        self.assertEqual(code, 0)
        self.assertEqual(report["name"],"ULTIMATE EXTREME GOD-TIER")
        self.assertLess(report["system_integrity_score"],100)
        self.assertEqual(report["mission_score_version"],3)
        self.assertEqual(sum(group["possible"] for group in report["mission_breakdown"].values()),100)
        local_gate_passed = report["ch1"]["control_checks"]["owner_identity_receipt"]["state"] == "PASS"
        self.assertEqual(report["mission_completion_score"],32)
        self.assertEqual(report["mission_breakdown"],{
            "backend":{"earned":0,"possible":10},"ch1":{"earned":14,"possible":30},
            "toonbaazi":{"earned":18,"possible":50},"recovery":{"earned":0,"possible":10},
        })
        self.assertFalse(report["recovery"]["scoped_restore_verified"])
        self.assertIsNone(report["recovery"]["archive_test_passed"])
        self.assertFalse(report["recovery"]["full_disaster_recovery_proven"])
        self.assertLess(report["mission_completion_score"],100)
        self.assertFalse(report["ch1"]["owner_control_verified"])
        self.assertEqual(report["ch1"]["local_readonly_receipt_gate_passed"],local_gate_passed)
        self.assertFalse(report["ch1"]["activation_ready"])
        self.assertFalse(report["ch1"]["external_publish_authorized"])
        self.assertEqual(report["toonbaazi"]["name"],"TOONBAAZI ULTIMATE EXTREME GOD TIER")
        self.assertEqual(report["toonbaazi"]["public_brand_name"],"Toonbaazi")
        self.assertFalse(report["toonbaazi"]["release_ready"])
        self.assertTrue(report["toonbaazi"]["animatic_blueprint"]["preflight_ok"])
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["shots"],30)
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["dialogue_cues"],53)
        self.assertTrue(report["toonbaazi"]["animatic_blueprint"]["scratch_dialogue_timing_valid"])
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["timing_pressure_shots"],0)
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["asset_requirements"],52)
        self.assertTrue(report["toonbaazi"]["animatic_blueprint"]["asset_production_board_valid"])
        self.assertTrue(report["toonbaazi"]["selected_version_b_active"]["preflight_ok"])
        self.assertEqual((report["toonbaazi"]["selected_version_b_active"]["runtime_seconds"],report["toonbaazi"]["selected_version_b_active"]["scenes"],report["toonbaazi"]["selected_version_b_active"]["shots"],report["toonbaazi"]["selected_version_b_active"]["dialogue_cues"]),(510,14,42,47))
        self.assertEqual(report["toonbaazi"]["selected_version_b_active"]["timing_pressure_shots"],0)
        self.assertTrue(report["toonbaazi"]["selected_version_b_active"]["prior_versions_preserved"])
        self.assertFalse(report["toonbaazi"]["selected_version_b_active"]["final_story_approved"])
        self.assertFalse(report["toonbaazi"]["selected_version_b_active"]["release_ready"])
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["asset_priority_counts"],{"P0":21,"P1":15,"P2":16})
        self.assertTrue(report["toonbaazi"]["animatic_blueprint"]["p0_design_briefs_valid"])
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["p0_design_briefs"],21)
        self.assertFalse(report["toonbaazi"]["animatic_blueprint"]["p0_assets_created"])
        self.assertTrue(report["toonbaazi"]["animatic_blueprint"]["scratch_subtitles_valid"])
        self.assertEqual(report["toonbaazi"]["animatic_blueprint"]["scratch_subtitle_events"],62)
        self.assertFalse(report["toonbaazi"]["animatic_blueprint"]["animatic_exists"])
        self.assertTrue(report["toonbaazi"]["packaging_tournament"]["preflight_ok"])
        self.assertEqual(report["toonbaazi"]["packaging_tournament"]["title_candidates"],6)
        self.assertEqual(report["toonbaazi"]["packaging_tournament"]["thumbnail_candidates"],4)
        self.assertFalse(report["toonbaazi"]["packaging_tournament"]["audience_sample_exists"])
        self.assertFalse(report["toonbaazi"]["packaging_tournament"]["owner_approved"])
        self.assertEqual(report["toonbaazi"]["reality_check_board"]["governance_readiness_score"],100)
        self.assertIsNone(report["toonbaazi"]["reality_check_board"]["team_execution_score"])
        self.assertIsNone(report["toonbaazi"]["reality_check_board"]["final_readiness_score"])
        self.assertEqual(report["toonbaazi"]["reality_check_board"]["maximum"],100)
        self.assertFalse(report["toonbaazi"]["reality_check_board"]["release_ready"])
        self.assertIsNone(report["toonbaazi"]["originals_protected"])
        self.assertFalse(report["toonbaazi"]["source_retirement_authorized"])
        self.assertTrue(report["blockers"])
        self.assertTrue(all(value is None for value in report["privacy"].values()))

    def test_text_report_has_name_scores_and_backend_footer(self):
        code, _, text = invoke_synthetic((True, json.dumps(synthetic_doctor())))
        self.assertEqual(code, 0)
        self.assertIn("🏆 ULTIMATE EXTREME GOD-TIER",text)
        self.assertIn("🛡️ System integrity:",text)
        self.assertIn("🎯 Mission completion:",text)
        self.assertIn("⚙️ Backend sudhar:",text)
        self.assertIn("audit execution UNVERIFIED",text)


if __name__=="__main__":unittest.main()
