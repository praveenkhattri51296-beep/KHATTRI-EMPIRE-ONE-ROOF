"""Static checks only: no Windows script, package or personal data is executed."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "guardian": ROOT / "owner-guardian/guardian.ps1",
    "install": ROOT / "owner-guardian/install.ps1",
    "remove": ROOT / "owner-guardian/remove.ps1",
    "control": ROOT / "owner-control-center/control-center.ps1",
}


class WindowsSourceSafetyHoldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = {name: path.read_text(encoding="utf-8") for name, path in SOURCES.items()}

    def test_execution_holds_precede_operations(self):
        for name, message, first_operation in (
            ("guardian", "throw 'Owner Guardian source is on safety hold", "$ErrorActionPreference"),
            ("install", "throw 'Owner Guardian installation source is on safety hold", "$ErrorActionPreference"),
            ("control", "throw 'Owner Control Center source is on safety hold", "$ErrorActionPreference"),
        ):
            with self.subTest(source=name):
                source = self.text[name]
                self.assertLess(source.index(message), source.index(first_operation))
                line = next(line.strip() for line in source.splitlines() if message in line)
                self.assertTrue(line.startswith("throw '"))
        remove_lines = [line.strip() for line in self.text["remove"].splitlines()
                        if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(len(remove_lines), 2)
        self.assertTrue(remove_lines[0].startswith("Write-Error "))
        self.assertEqual(remove_lines[1], "exit 1")

    def test_no_destructive_removal_commands_in_the_four_sources(self):
        pattern = re.compile(r"\b(?:Remove-Item|Clear-RecycleBin)\b|\[IO\.(?:File|Directory)\]::Delete", re.I)
        for name, source in self.text.items():
            with self.subTest(source=name):
                self.assertIsNone(pattern.search(source))

    def test_guardian_cleanup_is_explicit_noop_and_lock_is_not_unlinked(self):
        source = self.text["guardian"]
        cleanup = source[source.index("function Remove-GuardianOwnedJunk"):source.index("function Write-Atomic")]
        self.assertNotIn("Get-ChildItem", cleanup)
        self.assertIn("$script:CleanedBytes=[int64]0", cleanup)
        self.assertIn("automatic cleanup is disabled", cleanup)
        self.assertIn("[IO.FileMode]::OpenOrCreate", source)
        self.assertIn("catch{exit 2}", source)
        self.assertIn("automatic cleanup disabled; history and staging retained", source)

    def test_installer_does_not_retire_or_delete_existing_tasks(self):
        source = self.text["install"]
        self.assertNotIn("Unregister-ScheduledTask", source)
        self.assertNotIn("Disable-ScheduledTask", source)
        registration = next(line for line in source.splitlines() if "Register-ScheduledTask -TaskName" in line)
        self.assertNotIn("-Force", registration)
        self.assertIn("existing Guardian task was retained", source)
        self.assertIn("Scheduled task state: NOT VERIFIED", source)

    def test_control_center_retains_staging_on_failure_and_success(self):
        source = self.text["control"]
        self.assertIn("A failed creation or ACL check does not prove ownership", source)
        self.assertIn("Preserve the entire attempt", source)
        self.assertIn("Automatic staging cleanup is disabled; staging was retained", source)
        self.assertIn("[IO.FileMode]::CreateNew", source)


if __name__ == "__main__":
    unittest.main()
