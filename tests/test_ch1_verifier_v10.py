import contextlib
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "bridge/ch1-verifier-v10"
ZIP = APP / "UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip"


class Ch1VerifierV10Tests(unittest.TestCase):
    def test_package_is_hash_bound_and_contains_no_powershell_or_credentials(self):
        expected = (APP / "PACKAGE-SHA256.txt").read_text().split()[0]
        self.assertEqual(hashlib.sha256(ZIP.read_bytes()).hexdigest(), expected)
        with zipfile.ZipFile(ZIP) as archive:
            names = archive.namelist()
            self.assertFalse(any(name.lower().endswith((".ps1", ".pfx", ".pem", ".key")) for name in names))
            self.assertEqual(len(names), 6)
            payload = "\n".join(archive.read(name).decode(errors="ignore") for name in names)
            manifest_name = next(name for name in names if name.endswith("/PACKAGE-CONTENTS-SHA256.json"))
            manifest = json.loads(archive.read(manifest_name))
            prefix = manifest_name.rsplit("/", 1)[0] + "/"
            self.assertEqual(
                manifest["files"],
                {
                    name.removeprefix(prefix): hashlib.sha256(archive.read(name)).hexdigest()
                    for name in names
                    if name != manifest_name
                },
            )
        self.assertNotRegex(payload, re.compile(r"client_secret\s*[=:]\s*[\"'][^\"']+", re.I))
        self.assertNotIn("ExecutionPolicy Bypass", payload)

    def test_preflight_is_offline_no_write_and_names_exact_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            before = list(Path(temp).iterdir())
            result = subprocess.run(
                ["python3", str(APP / "verifier.py"), "--preflight"],
                cwd=temp,
                capture_output=True,
                text=True,
                env={"PYTHONDONTWRITEBYTECODE": "1"},
            )
            after = list(Path(temp).iterdir())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before, after)
        self.assertIn("POWERSHELL_USED=NO", result.stdout)
        self.assertIn("ADMIN_REQUIRED=NO", result.stdout)
        self.assertIn("INSTALLATION_REQUIRED=NO", result.stdout)
        self.assertIn("OAUTH_SCOPE=https://www.googleapis.com/auth/youtube.readonly", result.stdout)
        self.assertIn("TOKEN_PERSISTENCE=NO", result.stdout)

    def test_unsupported_python_fails_before_package_or_network_activity(self):
        verifier = self.load_verifier()
        output = io.StringIO()
        with (
            mock.patch.object(verifier.sys, "version_info", (3, 10, 0)),
            mock.patch.object(verifier.sys, "argv", ["verifier.py", "--preflight"]),
            mock.patch.object(verifier, "verify_package_integrity") as integrity,
            contextlib.redirect_stdout(output),
        ):
            result = verifier.main()
        self.assertEqual(result, 1)
        self.assertIn("Python 3.11 or newer is required", output.getvalue())
        integrity.assert_not_called()

    def test_preflight_fails_closed_when_extracted_content_is_modified(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            for name in (
                "APPROVE-READONLY.cmd",
                "README.md",
                "RUN-READONLY.cmd",
                "START-HERE.cmd",
                "verifier.py",
                "PACKAGE-CONTENTS-SHA256.json",
            ):
                shutil.copy2(APP / name, temp / name)
            (temp / "README.md").write_text("modified\n")
            result = subprocess.run(
                ["python3", str(temp / "verifier.py"), "--preflight"],
                cwd=temp,
                capture_output=True,
                text=True,
                env={"PYTHONDONTWRITEBYTECODE": "1"},
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("BLOCKED=ValueError: package integrity check failed: README.md", result.stdout)
        self.assertNotIn("POWERSHELL_USED=NO", result.stdout)

    def test_verifier_has_pkce_state_exact_handle_readback_and_revocation(self):
        source = (APP / "verifier.py").read_text()
        self.assertRegex(source, r'["\']code_challenge_method["\']:\s*["\']S256["\']')
        self.assertRegex(source, r'result\.get\(["\']state["\']\)\s*!=\s*state')
        self.assertRegex(source, r'["\']mine["\']:\s*["\']true["\']')
        self.assertRegex(source, r'granted\s*!=\s*\{SCOPE\}')
        self.assertIn('token_type.casefold() != "bearer"', source)
        self.assertIn("revoked = revoke(revocation_target)", source)
        self.assertRegex(source, r"if not revoked:\s*\n\s*raise ValueError")
        self.assertIn("filedialog.askopenfilename", source)
        self.assertRegex(source, r"args\.client_config,\s*args\.output\s*=\s*guided_paths\(\)")
        self.assertNotIn("videos.insert", source)
        self.assertNotIn("channels.update", source)

    def test_installed_app_config_requires_official_google_identity_and_endpoints(self):
        verifier = self.load_verifier()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "client.json"
            valid = {
                "installed": {
                    "client_id": "123-example.apps.googleusercontent.com",
                    "client_secret": "public-installed-app-secret",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": verifier.TOKEN,
                }
            }
            path.write_text(json.dumps(valid))
            self.assertEqual(
                verifier.load_installed_config(path),
                (valid["installed"]["client_id"], valid["installed"]["client_secret"]),
            )
            valid["installed"]["client_id"] = "attacker.example"
            path.write_text(json.dumps(valid))
            with self.assertRaisesRegex(ValueError, "official Google client ID"):
                verifier.load_installed_config(path)

    def test_api_redirects_and_oversized_responses_fail_closed(self):
        verifier = self.load_verifier()
        handler = verifier.NoRedirectHandler()
        self.assertIsNone(handler.redirect_request(None, None, 302, "Found", {}, "https://unexpected.example"))
        with self.assertRaisesRegex(ValueError, "safe size limit"):
            verifier.read_limited(io.BytesIO(b"x" * (verifier.MAX_RESPONSE_BYTES + 1)))
        source = (APP / "verifier.py").read_text()
        self.assertIn("API_OPENER.open(request, timeout=30)", source)
        self.assertNotIn("urllib.request.urlopen", source)

    def test_receipt_time_comes_from_official_api_header_not_laptop_clock(self):
        verifier = self.load_verifier()
        observed = verifier.parse_official_response_time("Wed, 11 Nov 2026 12:34:56 GMT")
        self.assertEqual(observed.isoformat(), "2026-11-11T12:34:56+00:00")
        with self.assertRaisesRegex(ValueError, "missing"):
            verifier.parse_official_response_time(None)
        with self.assertRaisesRegex(ValueError, "invalid"):
            verifier.parse_official_response_time("not-a-date")
        source = (APP / "verifier.py").read_text()
        self.assertIn('response.headers.get("Date")', source)
        self.assertIn('"observed_at": official_observed_at.isoformat()', source)

    def test_callback_query_is_bounded_minimized_and_rejects_duplicates(self):
        verifier = self.load_verifier()
        parsed = verifier.parse_callback_query("code=one&state=two&scope=ignored&authuser=ignored")
        self.assertEqual(parsed, {"code": "one", "state": "two"})
        with self.assertRaisesRegex(ValueError, "duplicated"):
            verifier.parse_callback_query("state=one&state=two&code=three")
        with self.assertRaisesRegex(ValueError, "too large"):
            verifier.parse_callback_query("x=" + "a" * (16 * 1024))

    def test_callback_and_receipt_are_hardened(self):
        source = (APP / "verifier.py").read_text()
        self.assertIn('callback_path = "/oauth2callback/" + secrets.token_urlsafe', source)
        self.assertIn('self.send_header("Cache-Control", "no-store")', source)
        self.assertIn('self.send_header("Content-Security-Policy", "default-src \'none\'")', source)
        self.assertIn('self.send_header("Referrer-Policy", "no-referrer")', source)
        self.assertIn('self.send_header("X-Content-Type-Options", "nosniff")', source)
        self.assertIn('server_version = "LocalReadOnlyVerifier"', source)
        self.assertIn('max_num_fields=16', source)
        self.assertNotIn("self.send_error", source)
        self.assertIn("temporary.replace(output)", source)
        self.assertIn("json.loads(output.read_text", source)
        self.assertIn("archive_existing_receipt(output)", source)
        self.assertIn('if "web" in document', source)
        self.assertIn('revocation_target = refresh if isinstance(refresh, str) and refresh else access', source)
        self.assertLess(source.index("if granted != {SCOPE}"), source.index("revoked = revoke(revocation_target)"))
        self.assertLess(source.index("revoked = revoke(revocation_target)"), source.index("if verification_error is not None"))
        self.assertIn("CHANNEL_ID_PATTERN.fullmatch(channel_id) is None", source)

    def test_guided_failures_are_visible_without_success_confirmation(self):
        source = (APP / "verifier.py").read_text()
        self.assertIn("show_guided_error(message)", source)
        self.assertIn("messagebox.showerror", source)
        self.assertNotIn("messagebox.showinfo", source)

    def test_start_here_keeps_diagnostic_visible_and_names_next_launcher(self):
        source = (APP / "START-HERE.cmd").read_text()
        self.assertIn("pause >nul", source)
        self.assertIn("READY=Offline safety diagnostic passed", source)
        self.assertIn("APPROVE-READONLY.cmd", source)
        self.assertIn("Python 3.11 or newer", source)

    def test_cmd_launchers_preserve_verifier_exit_status(self):
        for name in ("APPROVE-READONLY.cmd", "RUN-READONLY.cmd", "START-HERE.cmd"):
            source = (APP / name).read_text()
            self.assertIn('if not exist "%~dp0verifier.py"', source)
            self.assertIn("Extract the entire ZIP", source)
            self.assertNotRegex(source, r"\([^\r\n]*verifier\.py[^\r\n]*%errorlevel%\)")
            if name == "RUN-READONLY.cmd":
                self.assertIn("exit /b %errorlevel%", source)
            else:
                self.assertIn("exit /b %result%", source)

    def load_verifier(self):
        spec = importlib.util.spec_from_file_location("ch1_v10_verifier", APP / "verifier.py")
        verifier = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(verifier)
        return verifier

    def test_receipt_write_readback_preserves_prior_evidence(self):
        verifier = self.load_verifier()
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / "ch1-owner-control-receipt.json"
            output.write_text('{"prior": true}\n')
            verifier.write_receipt(output, {"current": True})
            archives = list(Path(temp).glob("ch1-owner-control-receipt.previous-*.json"))
            self.assertEqual(json.loads(output.read_text()), {"current": True})
            self.assertEqual(len(archives), 1)
            self.assertEqual(json.loads(archives[0].read_text()), {"prior": True})
            self.assertFalse(list(Path(temp).glob("*.tmp-*")))

    def test_wrong_scope_token_is_revoked_before_failure(self):
        verifier = self.load_verifier()
        server = mock.Mock(server_port=49152)
        with (
            mock.patch.object(verifier, "load_installed_config", return_value=("client", None)),
            mock.patch.object(verifier.http.server, "HTTPServer", return_value=server),
            mock.patch.object(verifier.webbrowser, "open"),
            mock.patch.object(verifier, "receive_callback", return_value={"state": "replaced", "code": "code"}),
            mock.patch.object(verifier.secrets, "token_urlsafe", side_effect=["replaced", "path-token"]),
            mock.patch.object(verifier, "post", return_value={"access_token": "ephemeral", "token_type": "Bearer", "scope": "unexpected.scope"}),
            mock.patch.object(verifier, "revoke", return_value=True) as revoke,
        ):
            with self.assertRaisesRegex(ValueError, "granted scope"):
                verifier.run(Path("unused.json"), Path("unused-receipt.json"))
        revoke.assert_called_once_with("ephemeral")

    def test_build_is_deterministic(self):
        before = hashlib.sha256(ZIP.read_bytes()).hexdigest()
        result = subprocess.run(
            ["python3", str(APP / "build_package.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            env={"PYTHONDONTWRITEBYTECODE": "1"},
        )
        after = hashlib.sha256(ZIP.read_bytes()).hexdigest()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
