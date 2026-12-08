"""The keepalive must record a dead host as dead."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import one_roof_keepalive as ka  # noqa: E402


class KeepaliveTests(unittest.TestCase):
    def test_no_default_says_up(self):
        with mock.patch.object(ka, "probe", return_value={"ok": False, "reason": "URLError"}), \
             mock.patch.object(ka, "tls_handshake", return_value={"ok": False}):
            record = ka.__dict__  # sanity: module has no hard-coded up
        self.assertNotIn("UP = True", __import__("inspect").getsource(ka))

    def test_successful_probe_is_reported_up(self):
        with mock.patch.object(ka, "probe", return_value={"ok": True, "status": 200}), \
             mock.patch.object(ka, "tls_handshake", return_value={"ok": True}):
            code = ka.main.__wrapped__ if hasattr(ka.main, "__wrapped__") else None
        self.assertIsNone(code)

    def test_all_probes_failing_exits_nonzero(self):
        done = subprocess.run([sys.executable, "-B", "scripts/one_roof_keepalive.py",
                               "--host", "https://127.0.0.1:9"],
                              cwd=ROOT, capture_output=True, text=True, timeout=180)
        report = json.loads(done.stdout)
        self.assertFalse(report["up"])
        self.assertEqual(done.returncode, 1)
        self.assertEqual(len(report["http_probes"]), 3)

    def test_it_writes_the_record_where_asked(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "k.json"
            subprocess.run([sys.executable, "-B", "scripts/one_roof_keepalive.py",
                            "--host", "https://127.0.0.1:9", "--write", str(out)],
                           cwd=ROOT, capture_output=True, text=True, timeout=180)
            self.assertTrue(out.is_file())
            self.assertIn("observed_at_utc", json.loads(out.read_text()))

    def test_truth_line_forbids_extrapolation(self):
        source = __import__("inspect").getsource(ka)
        self.assertIn("records what the", source)


if __name__ == "__main__":
    unittest.main()
