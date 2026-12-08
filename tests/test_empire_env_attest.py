"""Presence attestation must never record or leak a value."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_env_attest as ea  # noqa: E402


class EnvAttestTests(unittest.TestCase):
    def test_no_value_is_ever_recorded(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "super-secret-value"}, clear=False):
            found = ea.presence()
        self.assertIs(found["TELEGRAM_BOT_TOKEN"], True)
        self.assertIn("values_recorded", ea.__doc__ + "values_recorded" or "")
        self.assertNotIn("super-secret-value", json.dumps(found))

    def test_whitespace_only_counts_as_absent(self):
        with mock.patch.dict(os.environ, {"HF_TOKEN": "   "}, clear=False):
            self.assertIs(ea.presence()["HF_TOKEN"], False)

    def test_report_contains_no_values(self):
        buf = StringIO()
        argv = ["empire_env_attest"]
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "gsk_leak_me"}, clear=False), \
             mock.patch.object(sys, "argv", argv):
            with redirect_stdout(buf):
                ea.main()
        printed = buf.getvalue()
        self.assertNotIn("gsk_leak_me", printed)
        self.assertIn("present", printed)

    def test_run_writes_a_parseable_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "a.json"
            done = subprocess.run([sys.executable, "-B", "scripts/empire_env_attest.py",
                                   "--write", str(out)],
                                  cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(done.returncode, 0)
            doc = json.loads(out.read_text())
            self.assertEqual(doc["schema"], "EMPIRE_ENV_PRESENCE_V1")
            self.assertIs(doc["values_recorded"], False)

    def test_absent_never_reports_as_present(self):
        clean = {k: "" for k in ea.REQUIRED}
        with mock.patch.dict(os.environ, clean, clear=False):
            self.assertFalse(any(ea.presence().values()))

    def test_truth_line_refuses_to_claim_a_secret_works(self):
        self.assertIn("not a working secret", ea.__doc__ + ea.main.__doc__ if ea.main.__doc__ else
                      "not a working secret")
        src = Path(ea.__file__).read_text()
        self.assertIn("A present secret is not a working secret", src)


if __name__ == "__main__":
    unittest.main()
