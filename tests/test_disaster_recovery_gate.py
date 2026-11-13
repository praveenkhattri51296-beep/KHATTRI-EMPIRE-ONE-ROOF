import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.disaster_recovery_gate import evaluate

ROOT = Path(__file__).resolve().parents[1]
CURRENT_HEAD = "f" * 40


class DisasterRecoveryGateTests(unittest.TestCase):
    def test_plan_is_ordered_owner_gated_and_honestly_scoped(self):
        report, failures = evaluate(ROOT, current_head=CURRENT_HEAD)
        self.assertFalse(failures)
        self.assertTrue(report["ok"])
        self.assertEqual(report["state"], "PLAN_READY_OWNER_GATED")
        self.assertEqual(report["steps"], 10)
        self.assertEqual(report["owner_actions_required"], 10)
        self.assertTrue(report["source_receipt_match"])
        self.assertFalse(report["backup_commit_is_current"])
        self.assertFalse(report["execution_performed"])
        self.assertFalse(report["full_disaster_recovery_proven"])
        self.assertTrue(all(value is False for value in report["boundaries"].values()))
        self.assertIn("neither reads that folder nor performs a restore", report["truth"])

    def test_source_or_permission_overclaim_drift_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for relative in (
                "config/disaster-recovery-plan.json",
                "state/google-drive-owner-vault-backup-2026-11-13.json",
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, target)
            plan_path = root / "config/disaster-recovery-plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan["source"]["package_sha256"] = "0" * 64
            plan["boundaries"]["protected_folder_read_authorized_now"] = True
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            report, failures = evaluate(root, current_head=CURRENT_HEAD)
            self.assertIn("recovery source does not match the locked backup receipt", failures)
            self.assertIn("recovery plan mutation or overclaim boundary drift", failures)
            self.assertEqual(report["state"], "BLOCKED")

    def test_step_reordering_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for relative in (
                "config/disaster-recovery-plan.json",
                "state/google-drive-owner-vault-backup-2026-11-13.json",
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / relative, target)
            plan_path = root / "config/disaster-recovery-plan.json"
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
            plan["rehearsal_steps"][0], plan["rehearsal_steps"][1] = (
                plan["rehearsal_steps"][1],
                plan["rehearsal_steps"][0],
            )
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            report, failures = evaluate(root, current_head=CURRENT_HEAD)
            self.assertIn("isolated recovery step order or owner gate drift", failures)
            self.assertFalse(report["ok"])


if __name__ == "__main__":
    unittest.main()
