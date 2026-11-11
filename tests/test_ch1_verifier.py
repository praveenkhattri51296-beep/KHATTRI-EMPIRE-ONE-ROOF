import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bridge" / "ch1-verifier"
BRIDGE = APP / "bridge.js"


class Ch1VerifierTests(unittest.TestCase):
    def run_node(self, script: str):
        with tempfile.TemporaryDirectory() as temp:
            env = os.environ.copy()
            env["LOCALAPPDATA"] = temp
            result = subprocess.run(
                ["node", "-e", script], cwd=ROOT, env=env, text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_exact_handle_is_normalized_and_wrong_identity_fails_closed(self):
        module = json.dumps(str(BRIDGE))
        output = self.run_node(f"""
            const v=require({module});
            const exact='UC'+'a'.repeat(22), other='UC'+'b'.repeat(22);
            const good=v.verifyChannel({{id:exact,snippet:{{customUrl:'@UnfortunatelyHuman_',title:'UH'}}}});
            let wrongHandle=false, drift=false, malformed=false;
            try {{ v.verifyChannel({{id:exact,snippet:{{customUrl:'@someone_else'}}}}); }} catch(e) {{ wrongHandle=true; }}
            try {{ v.verifyChannel({{id:other,snippet:{{customUrl:'@unfortunatelyhuman_'}}}}, exact); }} catch(e) {{ drift=true; }}
            try {{ v.verifyChannel({{id:'UC_short',snippet:{{customUrl:'@unfortunatelyhuman_'}}}}); }} catch(e) {{ malformed=true; }}
            console.log(JSON.stringify({{good,wrongHandle,drift,malformed,normalized:v.normalizedHandle('UnfortunatelyHuman_')}}));
        """)
        self.assertEqual(output["good"]["channelId"], "UC" + "a" * 22)
        self.assertEqual(output["good"]["handle"], "@unfortunatelyhuman_")
        self.assertTrue(output["wrongHandle"] and output["drift"] and output["malformed"])
        self.assertEqual(output["normalized"], "@unfortunatelyhuman_")

    def test_oauth_is_least_privilege_and_tokens_are_dpapi_protected(self):
        source = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("https://www.googleapis.com/auth/youtube.readonly", source)
        self.assertIn("https://www.googleapis.com/auth/drive.file", source)
        self.assertNotIn("https://www.googleapis.com/auth/youtube.upload", source)
        self.assertNotIn("https://www.googleapis.com/auth/youtube.force-ssl", source)
        self.assertIn("ProtectedData]::Protect", (APP / "dpapi.ps1").read_text(encoding="utf-8"))
        self.assertNotIn("access_token", (APP / "README.md").read_text(encoding="utf-8"))

    def test_no_youtube_mutating_call_is_reachable(self):
        source = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("if (method !== 'GET' && base === YT)", source)
        calls = re.findall(r"api\(YT_TOKEN,\s*YT,\s*([^\n;]+)", source)
        self.assertTrue(calls)
        self.assertTrue(all("'POST'" not in call and '\"POST\"' not in call for call in calls))
        self.assertNotIn("youtube/v3", (APP / "install.ps1").read_text(encoding="utf-8"))

    def test_package_contains_kill_switch_and_no_secret_material(self):
        expected = {
            "bridge.js", "dpapi.ps1", "install.ps1", "remove.ps1",
            "START-HERE.cmd", "Run-Once.cmd", "Disable-Bridge.cmd", "Remove-Bridge.cmd", "README.md",
        }
        self.assertTrue(expected.issubset({path.name for path in APP.iterdir()}))
        secret_suffixes = {".dpapi", ".json.enc", ".pem", ".key"}
        self.assertFalse([path for path in APP.iterdir() if path.suffix.lower() in secret_suffixes])
        self.assertTrue((APP / "UnfortunatelyHuman-ReadOnly-Verifier-v4.zip").is_file())
        text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in APP.iterdir() if path.is_file())
        self.assertNotIn('client_secret\":', text)
        self.assertNotIn('refresh_token\":', text)

    def test_installer_registers_only_after_setup_and_disables_on_failed_poll(self):
        source = (APP / "install.ps1").read_text(encoding="utf-8")
        self.assertLess(source.index("bridge.js') setup"), source.index("Register-ScheduledTask"))
        self.assertIn("Disable-ScheduledTask -TaskName $task", source)
        self.assertIn("-RunLevel Limited", source)

    def test_powershell_scripts_do_not_assign_reserved_home_variable(self):
        for name in ("install.ps1", "remove.ps1"):
            source = (APP / name).read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"(?im)^\s*\$home\s*=", source),
                f"{name} assigns PowerShell's read-only HOME variable",
            )

    def test_installer_prevalidates_oauth_and_opens_safe_diagnostic_automatically(self):
        source = (APP / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("ConvertFrom-Json -ErrorAction Stop", source)
        self.assertIn("$oauthDocument.installed.client_id", source)
        self.assertIn("UnfortunatelyHumanVerifier-SAFE-ERROR.txt", source)
        self.assertIn("Start-Process -FilePath 'notepad.exe'", source)
        self.assertIn("OAuth tokens included in this report: NO", source)
        self.assertIn("$nodeOutput=@(& $node", source)
        self.assertIn("Get-ChildItem -LiteralPath $root -File -Filter 'client_secret*.json'", source)
        self.assertIn("$validCandidates.Count -eq 1", source)

    def test_v4_launcher_opens_a_separate_visible_powershell_window(self):
        source = (APP / "START-HERE.cmd").read_text(encoding="utf-8")
        self.assertIn("V4 LAUNCHER STARTED", source)
        self.assertIn("start \"Unfortunately Human Safe Setup V4\" powershell.exe", source)
        self.assertIn("-NoExit", source)
        self.assertIn("-ExecutionPolicy Bypass", source)
        self.assertIn("if not exist \"%~dp0install.ps1\"", source)

    def test_bridge_has_secret_free_console_fallback_when_log_write_fails(self):
        source = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("process.on('uncaughtException'", source)
        self.assertIn("catch { console.error(safeError); }", source)
        self.assertNotIn("JSON.stringify(error", source)


if __name__ == "__main__":
    unittest.main()
