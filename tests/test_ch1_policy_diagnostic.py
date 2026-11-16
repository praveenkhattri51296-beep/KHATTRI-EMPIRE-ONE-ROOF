import io
import unittest
import zipfile
from pathlib import Path

from scripts import legacy_package_verifier

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bridge" / "ch1-policy-diagnostic"
SCRIPT = APP / "START-DIAGNOSTIC.cmd"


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

    def test_synthetic_package_is_deterministic_and_has_expected_members(self):
        spec = legacy_package_verifier.SPECS['ch1-policy-diagnostic']
        payload = {Path(path).name: ('synthetic fixture ' + Path(path).name).encode() for path in spec['sources']}
        first = legacy_package_verifier.build(spec, payload)
        self.assertEqual(first, legacy_package_verifier.build(spec, payload))
        with zipfile.ZipFile(io.BytesIO(first[0])) as archive:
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


if __name__ == "__main__":
    unittest.main()
