import json
import tempfile
import unittest
from pathlib import Path

from scripts.production_gate import evaluate

ROOT=Path(__file__).resolve().parents[1]


class ProductionGateTests(unittest.TestCase):
    def test_repository_without_receipts_is_pending_not_falsely_ready(self):
        report,failures=evaluate(ROOT)
        self.assertFalse(failures)
        self.assertEqual(report["overall"],"PENDING")
        self.assertFalse(report["release_ready"])
        self.assertEqual(report["counts"],{"verified":0,"pending":6,"blocked":0})
        self.assertFalse(any(report["boundaries"].values()))

    def test_complete_privacy_minimal_receipts_can_pass(self):
        contract=json.loads((ROOT/"toonbaazi/production/receipt-contract.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);contract_path=root/"toonbaazi/production/receipt-contract.json"
            contract_path.parent.mkdir(parents=True);contract_path.write_text(json.dumps(contract),encoding="utf-8")
            evidence=root/contract["evidence_directory"];evidence.mkdir(parents=True)
            for filename,spec in contract["receipts"].items():
                receipt={"schema":1,"episode":"tb-s01e01",**{key:True for key in spec["required_true"]}}
                (evidence/filename).write_text(json.dumps(receipt),encoding="utf-8")
            report,failures=evaluate(root)
        self.assertFalse(failures)
        self.assertTrue(report["release_ready"])
        self.assertEqual(report["counts"]["verified"],6)

    def test_false_or_private_receipt_blocks(self):
        contract=json.loads((ROOT/"toonbaazi/production/receipt-contract.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);contract_path=root/"toonbaazi/production/receipt-contract.json"
            contract_path.parent.mkdir(parents=True);contract_path.write_text(json.dumps(contract),encoding="utf-8")
            evidence=root/contract["evidence_directory"];evidence.mkdir(parents=True)
            (evidence/"owner-approval.json").write_text(json.dumps({
                "schema":1,"episode":"tb-s01e01","story_approved":False,
                "final_render_approved":False,"publish_approved":False,"token":"forbidden"
            }),encoding="utf-8")
            report,failures=evaluate(root)
        self.assertTrue(failures)
        self.assertEqual(report["overall"],"BLOCKED")
        self.assertFalse(report["release_ready"])


if __name__=="__main__":unittest.main()
