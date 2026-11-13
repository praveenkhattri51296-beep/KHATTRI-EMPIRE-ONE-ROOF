import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EP01Stage3PreflightTests(unittest.TestCase):
    def test_internal_scan_passes_without_promoting_external_gate(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/ep01_stage3_preflight.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["internal_preflight_pass"])
        self.assertEqual(report["named_reference_mentions"], [])
        self.assertFalse(report["external_current_platform_policy_verified"])
        self.assertFalse(report["independent_originality_review_verified"])
        self.assertFalse(report["stage_3_promotion_allowed"])
        self.assertEqual(report["status"], "INTERNAL_PREFLIGHT_PASS_EXTERNAL_EVIDENCE_BLOCKED")
        self.assertTrue(report["policy_risk_checks"]["public_photo_context_present"])
        self.assertFalse(report["policy_risk_checks"]["actionable_hacking_instructions_found"])

    def test_scan_is_bound_to_active_script_hash(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/ep01_stage3_preflight.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        report = json.loads(result.stdout)
        truth = json.loads((ROOT / "toonbaazi/truth.json").read_text(encoding="utf-8"))
        selection = json.loads((ROOT / truth["active_episode"]["selection_path"]).read_text(encoding="utf-8"))
        self.assertEqual(report["candidate_sha256"], selection["active_script_sha256"])


if __name__ == "__main__":
    unittest.main()
