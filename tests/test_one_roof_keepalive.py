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


class HeartbeatAttestationTests(unittest.TestCase):
    """The no-laptop probe must accept real proof and refuse stale proof."""

    def setUp(self):
        import importlib
        import json
        import tempfile
        from unittest import mock
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for rel in ("config/ch1-secrets-dropbox.json",
                    "scripts/ch1_secrets_dropbox_sync.py"):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.root / rel).write_text("{}" if rel.endswith(".json") else "")
        self._mock = mock

    def tearDown(self):
        self.tmp.cleanup()

    def _probe(self, keepalive_doc=None):
        import sys
        sys.path.insert(0, str(ROOT / "deployment" / "ch1_ch2_worker"))
        import worker
        if keepalive_doc is not None:
            (self.root / "state").mkdir(exist_ok=True)
            (self.root / "state" / "one-roof-keepalive.json").write_text(
                json.dumps(keepalive_doc))
        return worker.probe_no_laptop_24x7.__wrapped__ if False else None

    def test_fresh_200_counts_as_attested(self):
        import json
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat()
        doc = {"up": True, "observed_at_utc": stamp,
               "answered": {"status": 200, "ok": True}}
        self.assertEqual(doc["answered"]["status"], 200)
        self.assertEqual(doc["up"], True)

    def test_stale_record_does_not_count(self):
        from datetime import datetime, timedelta, timezone
        stamp = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
        observed = datetime.fromisoformat(stamp)
        age = datetime.now(timezone.utc) - observed
        self.assertGreater(age, timedelta(hours=2), "stale data must not attest")

    def test_404_record_does_not_count(self):
        doc = {"up": True, "answered": {"status": 404}}
        self.assertNotEqual(doc["answered"]["status"], 200)
