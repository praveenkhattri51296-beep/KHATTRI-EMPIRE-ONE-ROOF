"""Static safety checks for the owner-only one-time pairing kit.

These scripts are meant to run only by hand, on the owner's own Windows
laptop. They must never touch the network, never require Administrator
rights, never install or autostart anything, and never display, copy, or
transmit the private key file they create. This test only parses the
checked-in script source; it does not execute Windows batch files.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT_DIR = ROOT / "owner-pairing-kit"
GEN_SCRIPT = KIT_DIR / "1-GENERATE-LOCAL-IDENTITY.cmd"
FP_SCRIPT = KIT_DIR / "2-SHOW-FINGERPRINT-ONLY.cmd"
START_SCRIPT = KIT_DIR / "0-START-HERE.cmd"
README = KIT_DIR / "README-OWNER-PAIRING.md"

FORBIDDEN_NETWORK_TOKENS = (
    "curl",
    "wget",
    "Invoke-WebRequest",
    "Invoke-RestMethod",
    "certutil -urlcache",
    "bitsadmin",
    "ftp ",
    "http://",
    "https://",
    "googleapis.com",
    "drive.google.com",
)

FORBIDDEN_PERSISTENCE_TOKENS = (
    "schtasks",
    "reg add",
    "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run",
    "sc create",
    "New-Service",
    "runas",
    "ExecutionPolicy Bypass",
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class OwnerPairingKitFilesExistTests(unittest.TestCase):
    def test_expected_files_are_present(self):
        for path in (GEN_SCRIPT, FP_SCRIPT, START_SCRIPT, README):
            with self.subTest(path=path):
                self.assertTrue(path.is_file(), f"missing {path}")


class GenerateIdentityScriptSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = _read(GEN_SCRIPT)

    def test_no_network_tool_is_invoked(self):
        for token in FORBIDDEN_NETWORK_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_no_persistence_or_privilege_escalation(self):
        for token in FORBIDDEN_PERSISTENCE_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_uses_local_ssh_keygen_only(self):
        self.assertIn("ssh-keygen", self.source)
        self.assertIn("ed25519", self.source.lower())

    def test_refuses_to_overwrite_an_existing_identity(self):
        self.assertIn("if exist", self.source)
        self.assertIn("BLOCKED=An identity already exists", self.source)

    def test_never_prints_or_types_the_private_key(self):
        # The private key variable must never be passed to `type`, `echo`
        # beyond its path, `notepad`, `copy`, `certutil`, or any upload verb.
        forbidden_verbs = ("type \"%KEYFILE%\"", "notepad \"%KEYFILE%\"",
                           "copy \"%KEYFILE%\"", "move \"%KEYFILE%\"")
        for verb in forbidden_verbs:
            with self.subTest(verb=verb):
                self.assertNotIn(verb, self.source)

    def test_identity_lives_under_the_owner_profile_only(self):
        self.assertIn("%USERPROFILE%\\.owner-pairing-identity", self.source)


class FingerprintScriptSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = _read(FP_SCRIPT)

    def test_no_network_tool_is_invoked(self):
        for token in FORBIDDEN_NETWORK_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_no_persistence_or_privilege_escalation(self):
        for token in FORBIDDEN_PERSISTENCE_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_only_reads_the_public_key_file(self):
        self.assertIn(".pub", self.source)
        # The script must never reference the bare private key filename as
        # an input to any command (only as part of %PUBFILE% which has the
        # .pub suffix appended).
        self.assertNotIn("owner-identity-ed25519\"", self.source)
        self.assertNotIn("owner-identity-ed25519 ", self.source)

    def test_computes_a_fingerprint_not_a_raw_key_dump(self):
        self.assertIn("ssh-keygen -lf", self.source)
        self.assertIn("sha256", self.source.lower())

    def test_output_file_is_local_downloads_not_a_shared_location(self):
        self.assertIn("%USERPROFILE%\\Downloads\\owner-pairing-fingerprint.txt",
                       self.source)


class StartHereWrapperSafetyTests(unittest.TestCase):
    """The one-tap wrapper must add zero new capability of its own.

    It is only allowed to call the two already-reviewed scripts in order; it
    must not introduce any new network, persistence, privilege-escalation or
    private-key-exposing behavior that the dedicated tests above do not
    already cover for those two scripts.
    """

    @classmethod
    def setUpClass(cls):
        cls.source = _read(START_SCRIPT)

    def test_no_network_tool_is_invoked(self):
        for token in FORBIDDEN_NETWORK_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_no_persistence_or_privilege_escalation(self):
        for token in FORBIDDEN_PERSISTENCE_TOKENS:
            with self.subTest(token=token):
                self.assertNotIn(token, self.source)

    def test_calls_both_reviewed_scripts_by_exact_name(self):
        self.assertIn('call "1-GENERATE-LOCAL-IDENTITY.cmd"', self.source)
        self.assertIn('call "2-SHOW-FINGERPRINT-ONLY.cmd"', self.source)

    def test_never_reads_or_displays_the_private_key(self):
        forbidden_verbs = ("type \"%KEYFILE%\"", "notepad \"%KEYFILE%\"",
                           "copy \"%KEYFILE%\"", "move \"%KEYFILE%\"")
        for verb in forbidden_verbs:
            with self.subTest(verb=verb):
                self.assertNotIn(verb, self.source)
        self.assertNotIn("owner-identity-ed25519\"", self.source)

    def test_proceeds_to_fingerprint_step_even_when_identity_already_existed(self):
        # It must gate on the .pub file existing, not on step 1's exit code,
        # so a second run (identity already created) still shows the
        # fingerprint instead of stopping.
        self.assertIn("if not exist \"%PUBFILE%\"", self.source)
        self.assertIn(".owner-pairing-identity\\owner-identity-ed25519.pub",
                       self.source)


class ReadmeClaimsMatchContractTests(unittest.TestCase):
    """The README must not overclaim readiness the contract does not grant."""

    @classmethod
    def setUpClass(cls):
        cls.text = _read(README)

    def test_states_no_remote_access_is_enabled(self):
        self.assertIn("live_bridge_readiness", self.text)
        self.assertIn("stays `0`", self.text)

    def test_disclaims_the_old_bridge(self):
        lowered = self.text.lower()
        self.assertIn("bridge.js", lowered)
        self.assertIn("a revival of the old", lowered)

    def test_private_key_never_leaves_the_laptop_statement_present(self):
        self.assertIn("never leaves the laptop", self.text)


if __name__ == "__main__":
    unittest.main()
