import json
import subprocess
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/evidence_readiness.py"
PLAN=ROOT/"toonbaazi/production/episodes/tb-s01e01/active-evidence-readiness.json"


class EvidenceReadinessTests(unittest.TestCase):
    def test_exact_packets_are_prepared_without_manufacturing_receipts(self):
        result=subprocess.run(["python3",str(SCRIPT)],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/evidence-readiness.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["prepared_packets"],7)
        self.assertEqual(report["verified_receipts"],0)
        self.assertFalse(report["owner_actionable_now"])
        self.assertTrue(report["source_hashes_match"])
        self.assertTrue(report["cue_manifest_match"])
        self.assertTrue(report["scene_board_match"])
        self.assertTrue(report["animatic_blueprint_match"])
        self.assertTrue(report["language_pass_match"])
        self.assertEqual((report["runtime_seconds"],report["scene_count"],report["shot_count"],report["cue_count"],report["asset_count"]),(510,14,42,47,63))
        self.assertTrue(report["prior_versions_preserved"])
        self.assertTrue(report["receipt_contract_match"])
        self.assertTrue(report["boundaries_safe"])

    def test_plan_keeps_every_external_gate_pending_and_fail_closed(self):
        plan=json.loads(PLAN.read_text(encoding="utf-8"))
        contract=json.loads((ROOT/"toonbaazi/production/receipt-contract.json").read_text(encoding="utf-8"))
        readiness=plan["receipt_readiness"]
        self.assertEqual(set(readiness),set(contract["receipts"]))
        self.assertTrue(all(row["external_receipt_state"]=="pending" for row in readiness.values()))
        self.assertTrue(all(row["cannot_be_self_attested"] for row in readiness.values()))
        self.assertFalse(readiness["owner-approval.json"]["owner_actionable_now"])
        self.assertTrue(all(value is False for value in plan["boundaries"].values()))
        self.assertEqual(plan["sources"]["dialogue_cues"]["speaker_counts"],{"KHATTRI":16,"GOLU":16,"ROCKY":14,"PROFESSOR":1})

    def test_gate_step_is_legacy_pr64_only(self):
        workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
        audit=workflow.split("\n  audit:\n",1)[1].split("\n  scoped_pr:\n",1)[0]
        self.assertIn("if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}",audit)
        self.assertIn("python scripts/evidence_readiness.py",audit)


if __name__=="__main__":
    unittest.main()
