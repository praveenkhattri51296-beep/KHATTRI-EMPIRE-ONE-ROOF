import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ToonbaaziChannelLockTests(unittest.TestCase):
    def test_channel_and_protected_folder_lock_verify(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/toonbaazi_channel_lock.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertTrue(report["identity_locked"])
        self.assertTrue(report["production_work_allowed"])
        self.assertFalse(report["external_publish_authorized"])
        self.assertTrue(report["protected_folder"]["metadata_verified"])
        self.assertFalse(report["protected_folder"]["contents_read"])
        self.assertFalse(report["protected_folder"]["mutation_performed"])

    def test_dashboard_exposes_read_only_protected_status_button(self):
        html = (ROOT / "dashboard/index.html").read_text(encoding="utf-8")
        self.assertIn('id="viewKhattriVault"', html)
        self.assertIn("KHATTRI VAULT — PROTECTED", html)
        self.assertIn("protected_folder_lock", (ROOT / "autopilot/server.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
