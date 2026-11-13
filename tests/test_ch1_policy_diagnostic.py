import hashlib
import subprocess
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bridge" / "ch1-policy-diagnostic"
SCRIPT = APP / "START-DIAGNOSTIC.cmd"
PACKAGE = APP / "UnfortunatelyHuman-Policy-Diagnostic-v1.zip"


class Ch1PolicyDiagnosticTests(unittest.TestCase):
    def test_cmd_diagnostic_has_no_powershell_oauth_network_or_mutation_path(self):
        source = SCRIPT.read_text(encoding="utf-8").lower()
        executable_lines = [line.strip() for line in source.splitlines() if line.strip() and not line.strip().startswith("rem ")]
        self.assertIn("where powershell.exe >nul 2>nul && set \"ps_present=yes\"", executable_lines)
        self.assertEqual(sum("powershell.exe" in line for line in executable_lines), 1)
        active = "\n".join(line for line in executable_lines if not line.startswith("echo "))
        for forbidden in (
            "executionpolicy", "start-scheduledtask", "register-scheduledtask",
            "schtasks", "curl ", "bitsadmin", "invoke-webrequest", "oauth",
            "youtube.googleapis.com", "drive.googleapis.com", "runas", "reg add",
            "reg delete", "sc start", "sc stop", "copy ", "move ", "del ",
        ):
            self.assertNotIn(forbidden, active, forbidden)
        self.assertIn("files_written=no", source)
        self.assertIn("channel_writes=no", source)
        self.assertIn("admin_required=no", source)

    def test_queries_are_coarse_and_do_not_print_policy_contents(self):
        source = SCRIPT.read_text(encoding="utf-8").lower()
        reg_queries = [line for line in source.splitlines() if line.strip().startswith("reg query")]
        self.assertEqual(len(reg_queries), 2)
        self.assertTrue(all(">nul 2>nul" in line for line in reg_queries))
        self.assertIn("do not share usernames, paths, policy contents, tokens, or screenshots", source)
        self.assertIn("does not prove why windows blocked v9", source)

    def test_package_is_secret_free_deterministic_and_hash_bound(self):
        subprocess.run(["python3", str(APP / "build_package.py")], cwd=ROOT, check=True)
        first = PACKAGE.read_bytes()
        subprocess.run(["python3", str(APP / "build_package.py")], cwd=ROOT, check=True)
        self.assertEqual(first, PACKAGE.read_bytes())
        with zipfile.ZipFile(PACKAGE) as archive:
            names = archive.namelist()
            self.assertEqual(
                names,
                [
                    "UnfortunatelyHuman-Policy-Diagnostic-v1/START-DIAGNOSTIC.cmd",
                    "UnfortunatelyHuman-Policy-Diagnostic-v1/README.md",
                    "UnfortunatelyHuman-Policy-Diagnostic-v1/SHA256SUMS.txt",
                ],
            )
            text = "\n".join(archive.read(name).decode("utf-8") for name in names).lower()
            for secret in ('"access_token"', '"refresh_token"', '"client_secret"'):
                self.assertNotIn(secret, text)
        expected = (APP / "PACKAGE-SHA256.txt").read_text(encoding="utf-8").split()[0]
        self.assertEqual(expected, hashlib.sha256(PACKAGE.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
