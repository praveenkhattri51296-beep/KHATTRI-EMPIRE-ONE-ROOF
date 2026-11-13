import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "dashboard/index.html"


class DashboardCh1QuickStartTests(unittest.TestCase):
    def test_temporary_button_downloads_exact_verified_package(self):
        page = DASHBOARD.read_text(encoding="utf-8")
        self.assertIn('id="ch1QuickStart"', page)
        self.assertIn('id="downloadCh1V10"', page)
        self.assertIn('id="floatingCh1Download"', page)
        self.assertIn("ch1-float", page)
        self.assertIn("CH1 V10 DOWNLOAD", page)
        self.assertIn('href="/downloads/ch1-verifier-v10.zip"', page)
        self.assertIn('id="downloadOwnerSafeArchive"', page)
        self.assertIn('href="/downloads/owner-safe-archive-v1.zip"', page)
        self.assertIn("27de0bf9c83b6d72f2f3073781ada46140e4d9f78c6c13edb7ad611dfeea4860", page)

    def test_server_exposes_only_explicit_safe_package_downloads(self):
        source = (ROOT / "autopilot/server.py").read_text(encoding="utf-8")
        self.assertIn('"/downloads/ch1-verifier-v10.zip"', source)
        self.assertIn('"/downloads/owner-safe-archive-v1.zip"', source)
        self.assertIn('Content-Disposition', source)
        self.assertIn('Content-Type", "application/zip', source)

    def test_button_does_not_claim_browser_can_bypass_local_approval(self):
        page = DASHBOARD.read_text(encoding="utf-8")
        self.assertIn("local CMD launch aur Google consent owner ko hi karna hoga", page)
        self.assertIn("youtube.readonly", page)
        self.assertIn("No admin, PowerShell, install, publish, delete or token persistence", page)
        self.assertNotIn("file://", page)


if __name__ == "__main__":
    unittest.main()
