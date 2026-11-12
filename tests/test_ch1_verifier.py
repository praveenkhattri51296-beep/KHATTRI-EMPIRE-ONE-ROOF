import hashlib
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bridge" / "ch1-verifier"
VERIFIER = APP / "verifier.ps1"
INSTALLER = APP / "install.ps1"


class Ch1VerifierTests(unittest.TestCase):
    def test_v9_is_powershell_only_and_contains_no_node_runtime(self):
        verifier = VERIFIER.read_text(encoding="utf-8")
        installer = INSTALLER.read_text(encoding="utf-8")
        builder = (APP / "build_package.py").read_text(encoding="utf-8")
        expected = {"verifier.ps1", "install.ps1", "remove.ps1", "README.md", "START-HERE.cmd", "Run-Once.cmd", "Disable-Bridge.cmd", "Remove-Bridge.cmd"}
        self.assertTrue(expected.issubset({p.name for p in APP.iterdir()}))
        self.assertFalse((APP / "bridge.js").exists())
        self.assertFalse((APP / "node-runner.ps1").exists())
        self.assertFalse((APP / "dpapi.ps1").exists())
        self.assertNotRegex(verifier + installer, r"(?i)(node\.exe|\bnode\s+-|bridge\.js|node-runner)")
        self.assertNotIn("bridge.js", builder)
        self.assertIn("PowerShell-only", installer)

    def test_oauth_is_exact_least_privilege_and_dpapi_current_user(self):
        source = VERIFIER.read_text(encoding="utf-8")
        self.assertIn("https://www.googleapis.com/auth/youtube.readonly", source)
        self.assertIn("https://www.googleapis.com/auth/drive.file", source)
        self.assertNotIn("youtube.upload", source)
        self.assertNotIn("youtube.force-ssl", source)
        self.assertIn("ProtectedData]::Protect", source)
        self.assertIn("ProtectedData]::Unprotect", source)
        self.assertIn("DataProtectionScope]::CurrentUser", source)
        self.assertIn("$granted.Count -ne 1", source)
        self.assertIn("$granted[0] -ne $Scope", source)

    def test_youtube_paths_are_get_only_and_exact_identity_fails_closed(self):
        source = VERIFIER.read_text(encoding="utf-8")
        self.assertIn("function Invoke-GoogleGet", source)
        self.assertIn("function Get-Channel", source)
        self.assertIn("function Confirm-Channel", source)
        self.assertRegex(source, r"\^UC\[A-Za-z0-9_-\]\{22\}\$")
        self.assertIn("$handle -ne $ExpectedHandle", source)
        self.assertIn("Channel identity changed; verifier is held", source)
        youtube_calls = [line for line in source.splitlines() if "$YouTubeApi+" in line]
        self.assertGreaterEqual(len(youtube_calls), 3)
        self.assertTrue(all("Invoke-GoogleGet" in line for line in youtube_calls))
        self.assertNotRegex(source, r"Invoke-DriveJson[^\n]*YouTube")

    def test_oauth_uses_loopback_pkce_state_timeout_and_no_manual_code(self):
        source = VERIFIER.read_text(encoding="utf-8")
        self.assertIn("code_challenge_method='S256'", source)
        self.assertIn("$parameters['state'] -ne $state", source)
        self.assertIn("WaitOne(300000)", source)
        self.assertIn("127.0.0.1", source)
        self.assertIn("TcpListener", source)
        self.assertIn("IPAddress]::Loopback", source)
        self.assertNotIn("HttpListener", source)
        self.assertIn("access_type='offline'", source)
        self.assertNotIn("Read-Host", source)
        self.assertNotIn("paste", source.lower())

    def test_installer_preflights_copied_script_and_dpapi_before_oauth(self):
        source = INSTALLER.read_text(encoding="utf-8")
        preflight = source.index("@('-Mode','probe','-StatePath',$candidate)")
        oauth = source.index("$oauthStarted=$true")
        register = source.index("Register-ScheduledTask")
        self.assertLess(preflight, oauth)
        self.assertLess(oauth, register)
        self.assertIn("'/inheritance:r' '/grant:r'", source)
        self.assertIn("$identity.User.Value", source)
        self.assertIn("UnfortunatelyHumanVerifierV9-", source)
        self.assertIn("@($env:LOCALAPPDATA,$env:USERPROFILE)", source)
        self.assertIn("PowerShell/DPAPI preflight failed before OAuth", source)

    def test_scheduled_task_is_limited_polls_same_script_and_fails_closed(self):
        source = INSTALLER.read_text(encoding="utf-8")
        self.assertIn("-RunLevel Limited", source)
        self.assertIn("-Mode poll -StatePath", source)
        self.assertIn("New-ScheduledTaskAction -Execute (Get-Command powershell.exe).Source", source)
        self.assertIn("Disable-ScheduledTask -TaskName $task", source)
        self.assertIn("Unregister-ScheduledTask -TaskName $task", source)
        self.assertIn("-MultipleInstances IgnoreNew", source)
        self.assertIn("SAFE READY V9", source)

    def test_failure_report_is_token_free_and_no_task_claim(self):
        source = INSTALLER.read_text(encoding="utf-8")
        self.assertIn("YouTube writes attempted: NO", source)
        self.assertIn("Scheduled task enabled: NO", source)
        self.assertIn("OAuth tokens included in this report: NO", source)
        self.assertIn("UnfortunatelyHumanVerifier-V9-SAFE-ERROR.txt", source)
        report_block = source[source.index("$report=@("):source.index(") -join [Environment]::NewLine")]
        self.assertNotIn("access_token", report_block)
        self.assertNotIn("refresh_token", report_block)
        self.assertNotIn("client_secret", report_block)

    def test_private_status_exposes_no_token_and_has_no_write_capability(self):
        source = VERIFIER.read_text(encoding="utf-8")
        status_line = next(line for line in source.splitlines() if "$status=[ordered]" in line)
        self.assertIn("writesSupported=@()", status_line)
        self.assertNotIn("access_token", status_line)
        self.assertNotIn("refresh_token", status_line)
        self.assertIn("tokenValuesExposed=$false", source)

    def test_kill_switch_and_removal_cover_v5_through_v9(self):
        disable = (APP / "Disable-Bridge.cmd").read_text(encoding="utf-8")
        remove = (APP / "remove.ps1").read_text(encoding="utf-8")
        for version in (5, 6, 7, 8, 9):
            self.assertIn(f"UnfortunatelyHumanReadOnlyVerifierV{version}", disable + remove)
            self.assertIn(f"UnfortunatelyHumanVerifierV{version}-*", remove)

    def test_package_is_secret_free_deterministic_and_manifest_matches(self):
        subprocess.run(["python3", str(APP / "build_package.py")], cwd=ROOT, check=True)
        package = APP / "UnfortunatelyHuman-ReadOnly-Verifier-v9.zip"
        first = package.read_bytes()
        subprocess.run(["python3", str(APP / "build_package.py")], cwd=ROOT, check=True)
        self.assertEqual(first, package.read_bytes())
        with zipfile.ZipFile(package) as archive:
            names = archive.namelist()
            self.assertTrue(all(name.startswith("UnfortunatelyHuman-ReadOnly-Verifier-v9/") for name in names))
            self.assertFalse(any(name.endswith((".js", "node-runner.ps1", "dpapi.ps1")) for name in names))
            self.assertTrue(any(name.endswith("verifier.ps1") for name in names))
            text = "\n".join(archive.read(name).decode("utf-8", "ignore") for name in names)
            self.assertNotIn('"refresh_token":', text)
            self.assertNotIn('"client_secret":', text)
        listed = (APP / "PACKAGE-SHA256.txt").read_text().split()[0]
        self.assertEqual(listed, hashlib.sha256(package.read_bytes()).hexdigest())

    def test_powershell_scripts_do_not_assign_reserved_home(self):
        for path in APP.glob("*.ps1"):
            self.assertIsNone(re.search(r"(?im)^\s*\$home\s*=", path.read_text(encoding="utf-8")), path.name)

    def test_launcher_keeps_failures_visible(self):
        source = (APP / "START-HERE.cmd").read_text(encoding="utf-8")
        self.assertIn("V9 LAUNCHER STARTED", source)
        self.assertIn("powershell.exe -STA -NoProfile", source)
        self.assertIn("window is intentionally staying open", source)
        self.assertIn("pause >nul", source)
        self.assertNotIn('start "', source)


if __name__ == "__main__":
    unittest.main()
