"""The vault CLI must never print a secret and must never accept a traversal."""
from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from autopilot.secret_vault import VaultError  # noqa: E402
from scripts import vault_control as vc  # noqa: E402


class PathTests(unittest.TestCase):
    def test_no_path_falls_back_to_the_default_vault(self):
        self.assertEqual(vc._path(None), vc.DEFAULT_VAULT)
        self.assertEqual(vc._path(""), vc.DEFAULT_VAULT)

    def test_the_default_vault_lives_under_dot_secure(self):
        self.assertIn(".secure", str(vc.DEFAULT_VAULT))

    def test_parent_traversal_is_rejected(self):
        # VaultError is a ValueError, so the outer guard rewraps the message;
        # either wording is a refusal, and refusal is what matters.
        with self.assertRaises(VaultError) as ctx:
            vc._path("../escape.enc")
        self.assertTrue("parent traversal" in str(ctx.exception).lower()
                        or "invalid" in str(ctx.exception).lower())

    def test_an_absolute_path_is_kept_absolute(self):
        self.assertTrue(vc._path("/tmp/v.enc").is_absolute())

    def test_a_relative_path_is_anchored_to_cwd(self):
        self.assertEqual(vc._path("v.enc"), Path.cwd() / "v.enc")


class PassphraseTests(unittest.TestCase):
    def test_plain_bytes_are_untouched(self):
        self.assertEqual(vc._passphrase_file_bytes(b"secret"), b"secret")

    def test_one_lf_is_stripped(self):
        self.assertEqual(vc._passphrase_file_bytes(b"secret\n"), b"secret")

    def test_one_crlf_is_stripped(self):
        self.assertEqual(vc._passphrase_file_bytes(b"secret\r\n"), b"secret")

    def test_inner_newlines_are_preserved(self):
        self.assertEqual(vc._passphrase_file_bytes(b"a\nb"), b"a\nb")

    def test_trailing_spaces_are_preserved(self):
        self.assertEqual(vc._passphrase_file_bytes(b"secret  "), b"secret  ")


class CliTests(unittest.TestCase):
    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = vc.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_consuming_inputs_is_refused_with_exit_2(self):
        code, _, err = self._run(["status", "--consume-inputs"])
        self.assertEqual(code, 2)
        self.assertIn("disabled", json.loads(err)["error"])

    def test_the_refusal_never_exposes_a_secret(self):
        code, out, err = self._run(["status", "--consume-inputs"])
        self.assertFalse(json.loads(err)["secret_values_exposed"])
        self.assertNotIn("secret", out.lower())

    def test_the_input_rejection_happens_before_any_path_work(self):
        # A traversal path is still refused with the input-consumption message,
        # which proves the refusal fires first.
        code, _, err = self._run(["status", "--consume-inputs", "--vault", "../x.enc"])
        self.assertEqual(code, 2)
        self.assertIn("input consumption is disabled", err)

    def test_a_missing_vault_status_fails_closed(self):
        """No vault, no green light: exit 2, and no secret in the payload."""
        code, out, err = self._run(["status", "--vault", "/tmp/definitely-not-a-vault.enc"])
        self.assertEqual(code, 2, "an absent vault must not report success")
        self.assertEqual(out, "")
        doc = json.loads(err)
        self.assertFalse(doc["ok"])
        self.assertIn("missing or unsafe", doc["error"])
        self.assertFalse(doc["secret_values_exposed"])

    def test_a_traversal_path_also_fails_closed_without_output(self):
        code, out, err = self._run(["status", "--vault", "../x.enc"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertFalse(json.loads(err)["secret_values_exposed"])


if __name__ == "__main__":
    unittest.main()
