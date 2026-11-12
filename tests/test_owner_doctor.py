import json
import subprocess
import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/owner_doctor.py"

class OwnerDoctorTests(unittest.TestCase):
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

    def test_valid_privacy_minimal_restore_receipt_is_accepted(self):
        digest="a"*64
        receipt={"schema":1,"tested_at":datetime.now(timezone.utc).isoformat(),"source_sha256":digest,"restored_sha256":digest,"bytes":123,"restore_opened":True}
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
