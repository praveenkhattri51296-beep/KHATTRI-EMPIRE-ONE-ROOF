import json
import subprocess
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path

from scripts import owner_doctor

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/owner_doctor.py"

class OwnerDoctorTests(unittest.TestCase):
    def test_status_attestation_requires_fail_closed_same_step_wiring_and_no_upload(self):
        workflow = (ROOT / '.github/workflows/control-plane.yml').read_text(encoding='utf-8')
        self.assertTrue(owner_doctor.status_attestation_safely_gated(workflow))
        changes = (
            ('id: scoped_artifact_scan', 'id: missing_scan'),
            ('MANIFEST_STEP_OUTCOME: ${{ steps.status_manifest.outcome }}', 'MANIFEST_STEP_OUTCOME: success'),
            ('SCANNER_INSTALL_STEP_OUTCOME: ${{ steps.artifact_scanner_install.outcome }}', 'SCANNER_INSTALL_STEP_OUTCOME: success'),
            ("id: scoped_artifact_scan\n        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}", 'id: scoped_artifact_scan\n        if: always()'),
            ("id: status_manifest\n        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}", 'id: status_manifest\n        if: always()'),
            ('id: checkout_authorization', 'id: missing_authorization'),
            ('id: pre_scan_authorization', 'id: missing_pre_scan_authorization'),
            ('python3 scripts/owner_validation_authorization.py --head', 'python3 other.py --head'),
            ('--require-hashes --target', '--target'),
            ('run: python scripts/ci_artifact_secret_gate.py > /dev/null 2>&1', 'run: true'),
            ('--filter=blob:none --depth=1', '--depth=0'),
            ('core.sparseCheckout true', 'core.sparseCheckout false'),
            ('unset auth GH_TOKEN', 'unset auth'),
            ('id: scoped_checkout_authorization', 'id: missing_scoped_authorization'),
            ("if: ${{ always() && steps.scoped_checkout_authorization.outcome == 'success' && steps.scoped_scanner_install.outcome == 'success' }}", 'if: always()'),
            ("github.event_name == 'pull_request_target'", "github.event_name == 'pull_request'"),
            ("SCOPED_RESULT: ${{ needs.scoped_pr.result }}", 'SCOPED_RESULT: success'),
            ('Full main audit paused before checkout', 'Unchecked main checkout'),
            ('env -i PATH=', 'env PATH='),
            ('name: Scan scoped test log offline without publication', 'name: Scan scoped test log offline without publication\n        env:\n          GH_TOKEN: ${{ github.token }}'),
            ('id: scoped_artifact_scan\n', 'id: scoped_artifact_scan\n        continue-on-error: true\n'),
        )
        for before, after in changes:
            with self.subTest(change=before):
                self.assertIn(before, workflow)
                self.assertFalse(owner_doctor.status_attestation_safely_gated(workflow.replace(before, after)))
        upload = workflow + '\n      - uses: actions/upload-artifact@' + 'a' * 40 + '\n'
        self.assertFalse(owner_doctor.status_attestation_safely_gated(upload))
        self.assertFalse(owner_doctor.status_attestation_safely_gated(workflow + '\n        retention-days: 30\n'))

    def test_doctor_regenerates_reports_and_never_mutates(self):
        result=subprocess.run(["python3",str(SCRIPT)],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/owner-doctor.json").read_text(encoding="utf-8"))
        self.assertEqual(report["overall"],"ATTENTION")
        self.assertTrue(all(report["checks"].values()))
        self.assertTrue(report["safe_healing"]["reports_regenerated"])
        self.assertFalse(report["safe_healing"]["destructive_actions_attempted"])
        self.assertFalse(report["safe_healing"]["automatic_upgrade_or_merge"])
        self.assertFalse(any(report["boundaries"].values()))
        self.assertEqual(report["restore_receipt"]["state"],"VERIFIED")
        self.assertFalse(report["restore_receipt"]["full_disaster_recovery_proven"])

    def test_valid_privacy_minimal_restore_receipt_is_accepted(self):
        digest="a"*64
        receipt={
            "schema":1,"tested_at":datetime.now(timezone.utc).isoformat(),
            "source_provider":"google_drive","source_artifact_class":"toonbaazi_longform_blueprint_guidance_backup",
            "provider_metadata_verified_at":datetime.now(timezone.utc).isoformat(),"source_md5":"b"*32,
            "source_owned_by_owner":True,"source_trashed":False,
            "source_sha256":digest,"restored_sha256":digest,"bytes":123,"restore_opened":True,
            "archive_test_passed":True,"expected_entry_count":11,"opened_entry_count":1,
            "scope":"scoped-project-backup-restore-not-full-disaster-recovery",
            "cloud_mutation":False,"personal_data_in_receipt":False,"finance_or_trading_touched":False,
        }
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"receipt.json";path.write_text(json.dumps(receipt),encoding="utf-8")
            result=subprocess.run(["python3",str(SCRIPT),"--restore-receipt",str(path)],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        report=json.loads((ROOT/"reports/owner-doctor.json").read_text(encoding="utf-8"))
        self.assertEqual(report["restore_receipt"]["state"],"VERIFIED")
        self.assertNotIn("source_sha256",report["restore_receipt"])

    def test_invalid_restore_receipt_blocks(self):
        receipt={"schema":1,"tested_at":datetime.now(timezone.utc).isoformat(),"source_sha256":"bad","restored_sha256":"different","bytes":0,"restore_opened":False}
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"receipt.json";path.write_text(json.dumps(receipt),encoding="utf-8")
            result=subprocess.run(["python3",str(SCRIPT),"--restore-receipt",str(path)],cwd=ROOT,capture_output=True,text=True,check=False)
        self.assertNotEqual(result.returncode,0)
        report=json.loads((ROOT/"reports/owner-doctor.json").read_text(encoding="utf-8"))
        self.assertEqual(report["overall"],"BLOCKED")

if __name__=="__main__":unittest.main()
