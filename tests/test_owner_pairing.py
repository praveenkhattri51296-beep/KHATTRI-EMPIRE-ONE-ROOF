"""Owner-only one-time pairing (bridge/owner-pairing/bridge_pair.py).

Every test runs the real tool end to end with the real OpenSSL binary against
a throwaway Owner key that is patched in as the trust anchor *inside the test
process only*.  The tool has no CLI switch for the trust anchor on purpose:
a public key that arrives with a request is never authority.
"""
import base64
import hashlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOL_PATH = ROOT / "bridge" / "owner-pairing" / "bridge_pair.py"
SPEC = importlib.util.spec_from_file_location("owner_pairing_tool", TOOL_PATH)
PAIR = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(PAIR)

OPENSSL = shutil.which("openssl")


def _run_tool(*argv: str) -> tuple[int, dict]:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        rc = PAIR.main(list(argv))
    text = buffer.getvalue().strip()
    try:
        return rc, json.loads(text)
    except ValueError:
        return rc, {"raw": text}


@unittest.skipUnless(OPENSSL, "openssl binary not available")
class OwnerPairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="owner-pairing-test-"))
        self.home = self.tmp / "STATE"
        self.kit = self.tmp / "KIT"
        self.kit.mkdir()
        # Throwaway Owner identity for this test only.
        self.owner_priv = self.tmp / "owner-priv.pem"
        self.owner_pub = self.tmp / "owner-pub.pem"
        subprocess.run([OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(self.owner_priv)],
                       check=True, capture_output=True, timeout=20)
        subprocess.run([OPENSSL, "pkey", "-in", str(self.owner_priv), "-pubout", "-out", str(self.owner_pub)],
                       check=True, capture_output=True, timeout=20)
        self._saved = (PAIR.TRUSTED_OWNER_ED25519_SPKI, PAIR.TRUSTED_OWNER_FINGERPRINT_SHA256)
        der = PAIR.pem_public_ed25519_spki(self.owner_pub.read_bytes())
        assert der is not None
        PAIR.TRUSTED_OWNER_ED25519_SPKI = der
        PAIR.TRUSTED_OWNER_FINGERPRINT_SHA256 = hashlib.sha256(der).hexdigest()
        # An unrelated key that must never be accepted.
        self.other_priv = self.tmp / "other-priv.pem"
        subprocess.run([OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(self.other_priv)],
                       check=True, capture_output=True, timeout=20)

    def tearDown(self):
        PAIR.TRUSTED_OWNER_ED25519_SPKI, PAIR.TRUSTED_OWNER_FINGERPRINT_SHA256 = self._saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers -----------------------------------------------------------
    def init_device(self) -> dict:
        rc, out = _run_tool("--init", "--home", str(self.home))
        self.assertEqual(rc, 0, out)
        return json.loads((self.home / "device.json").read_text(encoding="utf-8"))

    def request(self) -> dict:
        rc, out = _run_tool("--request", "--home", str(self.home), "--kit-root", str(self.kit))
        self.assertEqual(rc, 0, out)
        return json.loads((self.home / "pairing-request.json").read_text(encoding="utf-8"))

    def approve(self, device, *, owner_priv=None, fingerprint=None) -> tuple[int, dict]:
        return _run_tool(
            "--approve", "--home", str(self.home), "--kit-root", str(self.kit),
            "--owner-priv", str(owner_priv or self.owner_priv),
            "--device-fingerprint", fingerprint or device["device_fingerprint_sha256"],
        )

    def confirm(self, *, approval=None) -> tuple[int, dict]:
        argv = ["--confirm", "--home", str(self.home), "--kit-root", str(self.kit)]
        if approval is not None:
            argv += ["--approval", str(approval)]
        return _run_tool(*argv)

    def pair_fully(self) -> dict:
        device = self.init_device()
        self.request()
        rc, out = self.approve(device)
        self.assertEqual(rc, 0, out)
        rc, out = self.confirm()
        self.assertEqual(rc, 0, out)
        return device

    # -- source-level guarantees ------------------------------------------
    def test_source_opens_no_socket_and_calls_only_openssl(self):
        source = TOOL_PATH.read_text(encoding="utf-8")
        for module in ("socket", "urllib", "http.client", "requests", "http.server", "asyncio", "ssl"):
            self.assertNotRegex(source, rf"^\s*import\s+{re.escape(module)}\b", module)
            self.assertNotRegex(source, rf"^\s*from\s+{re.escape(module)}\s+import", module)
        self.assertNotIn("START-PAIRING", source)
        # Every subprocess the tool runs must be the openssl binary.
        calls: list[list[str]] = []
        real_which = shutil.which

        def fake_run(argv, *args, **kwargs):  # noqa: ANN001, ANN002, ANN003
            calls.append(list(argv))
            raise PAIR.Refused("stop-after-argv")

        with mock.patch.object(PAIR.shutil, "which", side_effect=lambda name: real_which(name)), \
                mock.patch.object(PAIR.subprocess, "run", side_effect=fake_run):
            with self.assertRaises(PAIR.Refused):
                PAIR.generate_device_keypair(self.tmp / "unused")
            with self.assertRaises(PAIR.Refused):
                PAIR.sign_with_owner_key(self.owner_priv, b"{}")
            with self.assertRaises(PAIR.Refused):
                PAIR.owner_public_from_private(self.owner_priv)
            with self.assertRaises(PAIR.Refused):
                PAIR.verify_ed25519(PAIR.TRUSTED_OWNER_ED25519_SPKI, b"{}", b"\0" * 64)
        self.assertTrue(calls)
        for argv in calls:
            self.assertTrue(argv[0].endswith("openssl"), argv)

    def test_canonical_json_is_sorted_compact_and_ascii(self):
        body = PAIR.canonical_json({"b": "x", "a": ["y", "z"], "n": None, "t": True, "i": 3})
        self.assertEqual(body, b'{"a":["y","z"],"b":"x","i":3,"n":null,"t":true}')
        with self.assertRaises(PAIR.Refused):
            PAIR.canonical_json({"a": "não"})
        with self.assertRaises(PAIR.Refused):
            PAIR.canonical_json({"a": 1.5})

    # -- init --------------------------------------------------------------
    def test_init_generates_a_self_consistent_ed25519_device_identity(self):
        device = self.init_device()
        self.assertRegex(device["device_id"], PAIR.DEVICE_ID_RE)
        der = PAIR.pem_public_ed25519_spki((self.home / ".secure" / "device-pub.pem").read_bytes())
        self.assertIsNotNone(der)
        self.assertEqual(hashlib.sha256(der).hexdigest(), device["device_fingerprint_sha256"])
        self.assertEqual(device["device_id"], "bridge-" + device["device_fingerprint_sha256"][:16])
        self.assertIs(device["private_key_printed_or_copied"], False)
        priv = self.home / ".secure" / "device-priv.pem"
        self.assertIn(b"PRIVATE KEY", priv.read_bytes())
        if sys.platform != "win32":
            self.assertEqual(priv.stat().st_mode & 0o777, 0o600)
            self.assertEqual((self.home / ".secure").stat().st_mode & 0o777, 0o700)

    def test_init_never_prints_key_bytes_and_refuses_silent_overwrite(self):
        rc, out = _run_tool("--init", "--home", str(self.home))
        self.assertEqual(rc, 0)
        rendered = json.dumps(out)
        self.assertNotIn("PRIVATE KEY", rendered)
        self.assertNotIn("device-priv", rendered)
        rc, out = _run_tool("--init", "--home", str(self.home))
        self.assertEqual(rc, 2)
        self.assertIn("already initialised", out["blocked"])

    def test_rotate_requires_the_exact_current_fingerprint(self):
        device = self.init_device()
        rc, out = _run_tool("--rotate", "--home", str(self.home),
                            "--confirm-device-fingerprint", "0" * 64)
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads((self.home / "device.json").read_text())["device_fingerprint_sha256"],
                         device["device_fingerprint_sha256"])
        rc, out = _run_tool("--rotate", "--home", str(self.home),
                            "--confirm-device-fingerprint", device["device_fingerprint_sha256"])
        self.assertEqual(rc, 0)
        new = json.loads((self.home / "device.json").read_text())
        self.assertNotEqual(new["device_fingerprint_sha256"], device["device_fingerprint_sha256"])
        self.assertIs(new["rotated"], True)

    def test_dpapi_is_refused_rather_than_pretended(self):
        rc, out = _run_tool("--init", "--home", str(self.home), "--dpapi")
        self.assertEqual(rc, 2)
        self.assertIn("not implemented", out["blocked"])

    # -- request -----------------------------------------------------------
    def test_request_is_bounded_and_shows_no_code_or_key(self):
        device = self.init_device()
        rc, out = _run_tool("--request", "--home", str(self.home), "--kit-root", str(self.kit))
        self.assertEqual(rc, 0, out)
        rendered = json.dumps(out)
        self.assertNotIn("pairing_code", rendered)
        self.assertNotIn("PRIVATE KEY", rendered)
        request = json.loads((self.home / "pairing-request.json").read_text())
        self.assertTrue(request["pairing_code_present"])
        self.assertIs(request["consumed"], False)
        self.assertEqual(request["device_id"], device["device_id"])
        self.assertEqual(request["contract_sha256"], PAIR.PINNED_CONTRACT_SHA256)
        self.assertEqual(request["owner_trust_anchor_fingerprint_sha256"], PAIR.TRUSTED_OWNER_FINGERPRINT_SHA256)
        issued = PAIR.parse_iso_z(request["issued_at"], "issued_at")
        expires = PAIR.parse_iso_z(request["expires_at"], "expires_at")
        self.assertEqual((expires - issued).total_seconds(), PAIR.DEFAULT_REQUEST_TTL_SECONDS)
        self.assertIn(PAIR.format_fingerprint(device["device_fingerprint_sha256"]), out["device_fingerprint"])

    def test_request_rejects_out_of_range_ttl(self):
        self.init_device()
        for ttl in ("30", "3601"):
            rc, out = _run_tool("--request", "--home", str(self.home), "--ttl-seconds", ttl)
            self.assertEqual(rc, 2, ttl)
            self.assertIn("ttl", out["blocked"].lower())

    # -- approve -----------------------------------------------------------
    def test_approve_requires_the_owner_to_echo_the_device_fingerprint(self):
        device = self.init_device()
        self.request()
        rc, out = self.approve(device, fingerprint="f" * 64)
        self.assertEqual(rc, 2)
        self.assertIn("does not match", out["blocked"])
        self.assertFalse((self.home / "pairing-approval.json").exists())

    def test_approve_refuses_a_key_that_is_not_the_pinned_trust_anchor(self):
        device = self.init_device()
        self.request()
        rc, out = self.approve(device, owner_priv=self.other_priv)
        self.assertEqual(rc, 2)
        self.assertIn("not the pinned trust anchor", out["blocked"])
        self.assertFalse((self.home / "pairing-approval.json").exists())

    def test_approve_refuses_a_mismatching_owner_pub_argument(self):
        device = self.init_device()
        self.request()
        other_pub = self.tmp / "other-pub.pem"
        subprocess.run([OPENSSL, "pkey", "-in", str(self.other_priv), "-pubout", "-out", str(other_pub)],
                       check=True, capture_output=True, timeout=20)
        rc, out = _run_tool("--approve", "--home", str(self.home), "--owner-priv", str(self.owner_priv),
                            "--owner-pub", str(other_pub),
                            "--device-fingerprint", device["device_fingerprint_sha256"])
        self.assertEqual(rc, 2)
        self.assertIn("does not match the pinned trust anchor", out["blocked"])

    def test_approve_refuses_a_key_inside_the_tool_or_state_directory(self):
        device = self.init_device()
        self.request()
        inside = self.home / "owner-priv.pem"
        shutil.copy2(self.owner_priv, inside)
        rc, out = self.approve(device, owner_priv=inside)
        self.assertEqual(rc, 2)
        self.assertIn("must not live inside", out["blocked"])

    def test_approval_is_owner_signed_bound_and_capped_at_300_seconds(self):
        device = self.init_device()
        request = self.request()
        rc, out = self.approve(device)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("PRIVATE KEY", json.dumps(out))
        approval = json.loads((self.home / "pairing-approval.json").read_text())
        payload = approval["payload"]
        self.assertEqual(payload["action"], "PAIR_DEVICE")
        self.assertEqual(payload["device_id"], device["device_id"])
        self.assertEqual(payload["device_fingerprint_sha256"], device["device_fingerprint_sha256"])
        self.assertEqual(payload["nonce"], hashlib.sha256(request["pairing_code"].encode()).hexdigest())
        self.assertEqual(payload["contract_sha256"], PAIR.PINNED_CONTRACT_SHA256)
        self.assertEqual(payload["scope"], "READ_ONLY")
        self.assertIs(payload["inbound_listener"], False)
        self.assertIs(payload["remote_shell"], False)
        self.assertIs(payload["unattended_permanent_session"], False)
        issued = PAIR.parse_iso_z(payload["issued_at"], "issued_at")
        expires = PAIR.parse_iso_z(payload["expires_at"], "expires_at")
        self.assertLessEqual((expires - issued).total_seconds(), 300)
        # Independent verification with the OpenSSL CLI against the Owner key.
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / "body.json"
            sig = Path(tmp) / "sig.bin"
            body.write_bytes(base64.b64decode(approval["payload_canonical_b64"]))
            sig.write_bytes(base64.b64decode(approval["signature_b64"]))
            result = subprocess.run([OPENSSL, "pkeyutl", "-verify", "-pubin", "-inkey", str(self.owner_pub),
                                     "-rawin", "-in", str(body), "-sigfile", str(sig)],
                                    capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)

    # -- confirm -----------------------------------------------------------
    def test_confirm_without_an_approval_is_refused(self):
        self.init_device()
        self.request()
        rc, out = self.confirm()
        self.assertEqual(rc, 2)
        self.assertFalse((self.home / "pairing-receipt.json").exists())

    def test_confirm_rejects_a_tampered_signature(self):
        device = self.init_device()
        self.request()
        self.assertEqual(self.approve(device)[0], 0)
        path = self.home / "pairing-approval.json"
        approval = json.loads(path.read_text())
        raw = bytearray(base64.b64decode(approval["signature_b64"]))
        raw[0] ^= 0x01
        approval["signature_b64"] = base64.b64encode(bytes(raw)).decode()
        path.write_text(json.dumps(approval), encoding="utf-8")
        rc, out = self.confirm()
        self.assertEqual(rc, 2)
        self.assertIn("signature invalid", out["blocked"])
        self.assertFalse((self.home / "pairing-receipt.json").exists())

    def test_confirm_rejects_a_rewritten_payload(self):
        device = self.init_device()
        self.request()
        self.assertEqual(self.approve(device)[0], 0)
        path = self.home / "pairing-approval.json"
        approval = json.loads(path.read_text())
        approval["payload"]["allowed_actions"].append("REMOTE_SHELL")
        path.write_text(json.dumps(approval), encoding="utf-8")
        rc, out = self.confirm()
        self.assertEqual(rc, 2)
        self.assertIn("canonical bytes", out["blocked"])

    def test_confirm_rejects_an_approval_for_another_device(self):
        device = self.init_device()
        self.request()
        self.assertEqual(self.approve(device)[0], 0)
        # Rotate to a different device identity; the old approval must not pair it.
        rc, _ = _run_tool("--rotate", "--home", str(self.home),
                          "--confirm-device-fingerprint", device["device_fingerprint_sha256"])
        self.assertEqual(rc, 0)
        rc, out = self.confirm()
        self.assertEqual(rc, 2)
        self.assertFalse((self.home / "pairing-receipt.json").exists())

    def test_confirm_consumes_the_one_time_code_and_refuses_replay(self):
        device = self.init_device()
        self.request()
        self.assertEqual(self.approve(device)[0], 0)
        rc, out = self.confirm()
        self.assertEqual(rc, 0, out)
        self.assertIs(out["paired"], True)
        self.assertIs(out["remote_access_live"], False)
        self.assertEqual(out["transport"], "NONE_PAIRING_ONLY")
        request = json.loads((self.home / "pairing-request.json").read_text())
        self.assertIsNone(request["pairing_code"])
        self.assertIs(request["pairing_code_present"], False)
        self.assertIs(request["consumed"], True)
        receipt = json.loads((self.home / "pairing-receipt.json").read_text())
        self.assertIs(receipt["owner_signature_verified"], True)
        self.assertIs(receipt["secret_material_in_receipt"], False)
        rc, out = self.confirm()
        self.assertEqual(rc, 2)
        self.assertIn("already paired", out["blocked"])

    def test_receipt_and_status_never_carry_secret_material(self):
        self.pair_fully()
        for path in self.home.glob("*.json"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE KEY", text, path.name)
        device_priv = (self.home / ".secure" / "device-priv.pem").read_text(encoding="utf-8")
        key_body = "".join(device_priv.splitlines()[1:-1])
        for path in self.home.glob("*.json"):
            self.assertNotIn(key_body[:32], path.read_text(encoding="utf-8"), path.name)
        rc, out = _run_tool("--status", "--home", str(self.home), "--kit-root", str(self.kit))
        self.assertEqual(rc, 0)
        self.assertIs(out["paired"], True)
        self.assertIs(out["remote_access_live"], False)
        self.assertNotIn("PRIVATE KEY", json.dumps(out))
        self.assertNotIn(key_body[:32], json.dumps(out))

    # -- kill switch -------------------------------------------------------
    def test_kill_switch_blocks_request_confirm_and_session_but_never_revoke(self):
        device = self.init_device()
        self.request()
        self.assertEqual(self.approve(device)[0], 0)
        (self.kit / "STOP").write_text("", encoding="utf-8")
        rc, out = self.confirm()
        self.assertEqual(rc, 2)
        self.assertIn("kill switch", out["blocked"])
        (self.kit / "STOP").unlink()
        rc, out = self.confirm()
        self.assertEqual(rc, 0, out)
        (self.kit / "runtime").mkdir()
        (self.kit / "runtime" / "SECURITY-HALT.flag").write_text("", encoding="utf-8")
        rc, out = _run_tool("--session", "--home", str(self.home), "--kit-root", str(self.kit))
        self.assertEqual(rc, 2)
        self.assertIn("kill switch", out["blocked"])
        rc, out = _run_tool("--status", "--home", str(self.home), "--kit-root", str(self.kit))
        self.assertEqual(rc, 0)
        self.assertEqual(len(out["kill_switch"]["tripped"]), 1)
        rc, out = _run_tool("--revoke", "--home", str(self.home), "--kit-root", str(self.kit),
                            "--confirm-device-fingerprint", device["device_fingerprint_sha256"])
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.home / ".secure" / "device-priv.pem").exists())
        self.assertFalse((self.home / "pairing-receipt.json").exists())

    def test_kill_switch_is_honest_when_no_kit_root_exists(self):
        self.init_device()
        rc, out = _run_tool("--status", "--home", str(self.home))
        self.assertEqual(rc, 0)
        self.assertIs(out["kill_switch"]["checked"], False)

    # -- session -----------------------------------------------------------
    def test_session_token_is_short_lived_hashed_at_rest_and_expires(self):
        self.pair_fully()
        rc, out = _run_tool("--session", "--home", str(self.home), "--ttl-seconds", "30")
        self.assertEqual(rc, 0, out)
        token = out["token_shown_once"]
        self.assertGreaterEqual(len(token), 40)
        stored = json.loads((self.home / "session.json").read_text())
        self.assertEqual(stored["token_sha256"], hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn(token, json.dumps(stored))
        self.assertNotIn(token, json.dumps(json.loads((self.home / "pairing-receipt.json").read_text())))
        rc, out = _run_tool("--verify-session", token, "--home", str(self.home))
        self.assertEqual(rc, 0, out)
        self.assertIs(out["valid"], True)
        rc, out = _run_tool("--verify-session", token[:-1] + ("A" if token[-1] != "A" else "B"),
                            "--home", str(self.home))
        self.assertEqual(rc, 2)
        self.assertIn("mismatch", out["blocked"])
        rc, out = _run_tool("--session", "--home", str(self.home), "--ttl-seconds", "901")
        self.assertEqual(rc, 2)
        self.assertIn("ttl", out["blocked"].lower())
        # Expire the stored session without sleeping: shorten it on disk.
        stored["expires_at"] = PAIR.iso_z(PAIR.now_utc() - timedelta(seconds=1))
        (self.home / "session.json").write_text(json.dumps(stored), encoding="utf-8")
        rc, out = _run_tool("--verify-session", token, "--home", str(self.home))
        self.assertEqual(rc, 2)
        self.assertIn("expired", out["blocked"])

    def test_session_requires_a_valid_pairing(self):
        self.init_device()
        rc, out = _run_tool("--session", "--home", str(self.home))
        self.assertEqual(rc, 2)
        self.assertIn("not paired", out["blocked"])

    # -- revoke ------------------------------------------------------------
    def test_revoke_requires_the_device_fingerprint(self):
        device = self.init_device()
        rc, out = _run_tool("--revoke", "--home", str(self.home))
        self.assertEqual(rc, 2)
        self.assertTrue((self.home / ".secure" / "device-priv.pem").exists())
        rc, out = _run_tool("--revoke", "--home", str(self.home),
                            "--confirm-device-fingerprint", device["device_fingerprint_sha256"])
        self.assertEqual(rc, 0, out)
        self.assertFalse((self.home / ".secure").exists())
        revoked = json.loads((self.home / "pairing-revoked.json").read_text())
        self.assertIs(revoked["revoked"], True)
        self.assertIn("device-priv.pem", revoked["removed"])

    # -- argument hygiene --------------------------------------------------
    def test_exactly_one_action_is_required(self):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            PAIR.main([])
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            PAIR.main(["--init", "--status", "--home", str(self.home)])

    def test_state_refuses_to_live_inside_a_git_work_tree(self):
        fake_repo = self.tmp / "repo"
        (fake_repo / ".git").mkdir(parents=True)
        rc, out = _run_tool("--init", "--home", str(fake_repo / "pairing-state"))
        self.assertEqual(rc, 2)
        self.assertIn("Git repository", out["blocked"])
        self.assertFalse((fake_repo / "pairing-state").exists())

    def test_clean_path_arg_strips_cmd_quote_artifacts(self):
        self.assertEqual(PAIR.clean_path_arg('"D:\\kit"'), "D:\\kit")
        self.assertEqual(PAIR.clean_path_arg("  'C:\\x'  "), "C:\\x")
        # the cmd.exe trailing-backslash artifact keeps the backslash, never the quotes
        self.assertEqual(PAIR.clean_path_arg('"D:\\kit\\"'), "D:\\kit\\")


class OwnerPairingStaticTests(unittest.TestCase):
    """Checks that need no OpenSSL and no key material."""

    def test_pins_match_the_repository_contract_and_the_ch1_gate_anchor(self):
        contract = ROOT / "config" / "laptop-owner-approval-bridge-contract.json"
        self.assertEqual(PAIR.sha256_file(contract), PAIR.PINNED_CONTRACT_SHA256)
        kit_mirror = ROOT / "kit-source-v11.23" / "app" / "config" / "laptop-owner-approval-bridge-contract.json"
        self.assertEqual(PAIR.sha256_file(kit_mirror), PAIR.PINNED_CONTRACT_SHA256)
        gate = (ROOT / "scripts" / "ch1_launch_schedule_gate.py").read_text(encoding="utf-8")
        self.assertIn("3cba7df65fe16b5ac880ed9bcd4deceb", gate)
        self.assertIn("6bf65e9df3686cb0ebe481575f398c30", gate)
        self.assertEqual(
            PAIR.TRUSTED_OWNER_FINGERPRINT_SHA256,
            "ee12470236469167776609715b84f9f696f962db0ad0613b04628b3b34c00a94",
        )
        self.assertEqual(PAIR.MAX_APPROVAL_LIFETIME_SECONDS, 300)
        self.assertEqual(PAIR.MAX_SESSION_TTL_SECONDS, 900)
        self.assertEqual(
            set(PAIR.ALLOWED_ACTIONS),
            {"READ_ONLY_INVENTORY", "STATUS_ATTESTATION", "PREPARE_MUTATION_PLAN"},
        )


    def test_tool_refuses_to_be_run_from_inside_a_kit_root_integrity_set(self):
        # The kit's integrity guard treats unlisted files inside the kit root as
        # planted; the README must therefore tell the Owner to keep this tool
        # OUTSIDE the installed kit and point --kit-root at it instead.
        readme = (ROOT / "bridge" / "owner-pairing" / "README.md").read_text(encoding="utf-8")
        self.assertIn("--kit-root", readme)
        self.assertIn("OUTSIDE", readme)
        self.assertNotIn("BEGIN PRIVATE KEY", readme)
        self.assertNotIn("BEGIN OPENSSH PRIVATE KEY", readme)
        self.assertIn("NONE_PAIRING_ONLY", readme)

    def test_launcher_is_cmd_only_and_requests_no_privilege(self):
        launcher = (ROOT / "bridge" / "owner-pairing" / "START-PAIRING.cmd").read_bytes()
        self.assertNotIn(b"powershell", launcher.lower())
        self.assertNotIn(b"executionpolicy", launcher.lower())
        self.assertNotIn(b"runas", launcher.lower())
        self.assertNotIn(b"schtasks", launcher.lower())
        self.assertIn(b"bridge_pair.py", launcher)
        # kit convention: CRLF launchers, no bare LF lines
        self.assertNotRegex(launcher, rb"(?<!\r)\n")

    def test_time_helpers_reject_naive_or_malformed_timestamps(self):
        with self.assertRaises(PAIR.Refused):
            PAIR.parse_iso_z("2026-11-30T10:00:00", "issued_at")
        with self.assertRaises(PAIR.Refused):
            PAIR.parse_iso_z("yesterday", "issued_at")
        self.assertEqual(PAIR.iso_z(PAIR.parse_iso_z("2026-11-30T10:00:00+00:00", "x")),
                         "2026-11-30T10:00:00Z")

    def test_status_without_state_directory_is_read_only_and_safe(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "STATE"
            rc, out = _run_tool("--status", "--home", str(home))
            self.assertEqual(rc, 0)
            self.assertIs(out["device_initialised"], False)
            self.assertIs(out["paired"], False)
            self.assertIs(out["remote_access_live"], False)
            self.assertFalse(home.exists(), "status must not create state")


if __name__ == "__main__":
    unittest.main()
