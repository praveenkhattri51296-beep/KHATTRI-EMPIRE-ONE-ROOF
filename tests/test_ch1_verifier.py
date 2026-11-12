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
            "bridge.js", "dpapi.ps1", "node-runner.ps1", "install.ps1", "remove.ps1",
            "START-HERE.cmd", "Run-Once.cmd", "Disable-Bridge.cmd", "Remove-Bridge.cmd", "README.md",
        }
        self.assertTrue(expected.issubset({path.name for path in APP.iterdir()}))
        secret_suffixes = {".dpapi", ".json.enc", ".pem", ".key"}
        self.assertFalse([path for path in APP.iterdir() if path.suffix.lower() in secret_suffixes])
        self.assertTrue((APP / "UnfortunatelyHuman-ReadOnly-Verifier-v8.zip").is_file())
        text = "\n".join(path.read_text(encoding="utf-8", errors="ignore") for path in APP.iterdir() if path.is_file())
        self.assertNotIn('client_secret\":', text)
        self.assertNotIn('refresh_token\":', text)

    def test_installer_registers_only_after_setup_and_disables_on_failed_poll(self):
        source = (APP / "install.ps1").read_text(encoding="utf-8")
        self.assertLess(source.index("'setup' $privateOAuthPath"), source.index("Register-ScheduledTask"))
        self.assertIn("Disable-ScheduledTask -TaskName $task", source)
        self.assertIn("-RunLevel Limited", source)

    def test_powershell_scripts_do_not_assign_reserved_home_variable(self):
        for name in ("install.ps1", "remove.ps1", "node-runner.ps1"):
            source = (APP / name).read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"(?im)^\s*\$home\s*=", source),
                f"{name} assigns PowerShell's read-only HOME variable",
            )

    def test_installer_prevalidates_oauth_and_opens_safe_diagnostic_automatically(self):
        source = (APP / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("ConvertFrom-Json -ErrorAction Stop", source)
        self.assertIn("$oauthDocument.installed.client_id", source)
        self.assertIn("UnfortunatelyHumanVerifier-V8-SAFE-ERROR.txt", source)
        self.assertIn("Start-Process -FilePath 'notepad.exe'", source)
        self.assertIn("OAuth tokens included in this report: NO", source)
        self.assertIn("Invoke-NativeCapture $runnerHost", source)
        self.assertNotIn("Invoke-NativeCapture $node", source)
        self.assertNotIn("@(& $node", source)
        self.assertIn("Get-ChildItem -LiteralPath $root -File -Filter 'client_secret*.json'", source)
        self.assertIn("$validCandidates.Count -eq 1", source)

    def test_v8_launcher_keeps_failures_visible_without_a_second_window(self):
        source = (APP / "START-HERE.cmd").read_text(encoding="utf-8")
        self.assertIn("V8 LAUNCHER STARTED", source)
        self.assertIn("powershell.exe -STA -NoProfile", source)
        self.assertNotIn("start \"", source)
        self.assertIn("window is intentionally staying open", source)
        self.assertIn("pause >nul", source)
        self.assertIn("Do not type commands", source)
        self.assertIn("-ExecutionPolicy Bypass", source)
        self.assertIn("if not exist \"%~dp0install.ps1\"", source)

    def test_v8_uses_fresh_state_root_sid_acl_and_automatic_location_fallback(self):
        installer = (APP / "install.ps1").read_text(encoding="utf-8")
        bridge = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("UnfortunatelyHumanVerifierV8-", installer)
        self.assertIn("[Guid]::NewGuid()", installer)
        self.assertIn("@($env:LOCALAPPDATA,$env:USERPROFILE)", installer)
        self.assertIn("$windowsIdentity.User.Value", installer)
        self.assertIn("$aclGrant='*'+$sid+':(OI)(CI)F'", installer)
        self.assertIn(".acl-write-test", installer)
        self.assertIn("$candidatePreflight=Invoke-NativeCapture $runnerHost", installer)
        self.assertLess(installer.index("& icacls.exe $candidate"), installer.index("$candidatePreflight=Invoke-NativeCapture"))
        self.assertLess(installer.index("$candidatePreflight=Invoke-NativeCapture"), installer.index("$script:verifierRoot=$candidate"))
        self.assertIn("throw (Get-SafeNativeFailure", installer)
        self.assertIn("Get-RunnerArguments $runnerPath $bridgePath $verifierRoot 'setup' $privateOAuthPath", installer)
        self.assertIn("-Mode poll", installer)
        self.assertIn("New-ScheduledTaskAction -Execute $runnerHost", installer)
        self.assertIn("SAFE READY V8", installer)
        self.assertIn("runtimeArgs[0] === '--home'", bridge)
        self.assertIn("UnfortunatelyHumanVerifierV8", bridge)
        self.assertNotIn("'UnfortunatelyHumanVerifier');", bridge)

    def test_v8_native_capture_preflight_and_private_oauth_staging_regression(self):
        installer = (APP / "install.ps1").read_text(encoding="utf-8")
        bridge = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("System.Diagnostics.ProcessStartInfo", installer)
        self.assertIn("RedirectStandardOutput=$true", installer)
        self.assertIn("RedirectStandardError=$true", installer)
        self.assertIn("ReadToEndAsync()", installer)
        self.assertIn("Get-SafeNativeFailure", installer)
        self.assertIn("Node.js was denied local file access", installer)
        self.assertIn("$privateOAuthPath=Join-Path $verifierRoot", installer)
        self.assertIn("Remove-Item -LiteralPath $privateOAuthPath", installer)
        self.assertIn("else if (mode === 'probe') probe();", bridge)
        self.assertIn("NODE AND DPAPI PREFLIGHT OK", bridge)
        self.assertIn("dpapi('protect', marker)", bridge)
        self.assertIn("dpapi('unprotect', protectedMarker)", bridge)

    def test_v8_private_stdin_runner_avoids_node_script_file_open(self):
        runner = (APP / "node-runner.ps1").read_text(encoding="utf-8")
        installer = (APP / "install.ps1").read_text(encoding="utf-8")
        bridge = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("$start.RedirectStandardInput=$true", runner)
        self.assertIn("$process.StandardInput.Write($source)", runner)
        self.assertIn("$arguments=@('-','--home',$HomePath,$Mode)", runner)
        self.assertIn("$start.EnvironmentVariables['OWNER_VERIFIER_APP']=$app", runner)
        self.assertNotIn("WriteAllText", runner)
        self.assertNotIn("Start-Process", runner)
        self.assertIn("foreach ($name in @('bridge.js','dpapi.ps1','node-runner.ps1'))", installer)
        self.assertNotIn("Invoke-NativeCapture $node", installer)
        self.assertIn("process.env.OWNER_VERIFIER_APP", bridge)
        self.assertIn("path.join(APP_DIR, 'dpapi.ps1')", bridge)

    def test_v8_home_argument_is_used_for_secret_free_status(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "fresh v8 state"
            root.mkdir()
            (root / "config.json").write_text(json.dumps({
                "version": 1,
                "bridgeCode": "0123456789abcdef",
                "statusFileId": None,
                "channelId": None,
                "expectedHandle": "@unfortunatelyhuman_",
            }), encoding="utf-8")
            result = subprocess.run(
                ["node", str(BRIDGE), "--home", str(root), "status"],
                cwd=ROOT, text=True, capture_output=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["bridgeCode"], "0123456789abcdef")
            self.assertTrue(report["readOnly"])
            self.assertFalse(report["tokenValuesExposed"])

            env = os.environ.copy()
            env["OWNER_VERIFIER_APP"] = str(APP)
            piped = subprocess.run(
                ["node", "-", "--home", str(root), "status"], cwd=APP,
                env=env, input=BRIDGE.read_text(encoding="utf-8"), text=True,
                capture_output=True, timeout=15,
            )
            self.assertEqual(piped.returncode, 0, piped.stderr)
            self.assertEqual(json.loads(piped.stdout)["bridgeCode"], "0123456789abcdef")

    def test_v8_failure_is_token_free_and_does_not_enable_any_task(self):
        source = (APP / "install.ps1").read_text(encoding="utf-8")
        stop = source.index("function Stop-Safely")
        register = source.index("Register-ScheduledTask")
        self.assertLess(stop, register)
        self.assertIn("Unregister-ScheduledTask -TaskName $task", source)
        self.assertIn("OAuth tokens included in this report: NO", source)
        self.assertIn("Failed-attempt cleanup:", source)
        self.assertIn("YouTube writes attempted: NO", source)

    def test_bridge_has_secret_free_console_fallback_when_log_write_fails(self):
        source = BRIDGE.read_text(encoding="utf-8")
        self.assertIn("process.on('uncaughtException'", source)
        self.assertIn("catch { console.error(safeError); }", source)
        self.assertNotIn("JSON.stringify(error", source)


if __name__ == "__main__":
    unittest.main()
