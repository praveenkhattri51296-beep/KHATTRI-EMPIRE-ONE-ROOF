"""v11.40: bounded heartbeat-age check that makes KeepAlive resurrect a stale worker."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts.heartbeat_watchdog import check, main

ROOT = Path(__file__).resolve().parents[1]


class HeartbeatWatchdogTests(unittest.TestCase):
    def _write(self, root: Path, age_seconds: int, ok: bool = True) -> Path:
        path = root / "heartbeat.json"
        stamp = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
        path.write_text(json.dumps({
            "ok": ok,
            "cycle": 7,
            "updated_at_utc": stamp.isoformat().replace("+00:00", "Z"),
        }), encoding="utf-8")
        return path

    def test_fresh_heartbeat_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh, detail = check(self._write(Path(tmp), 15), 120)
            self.assertTrue(fresh)
            self.assertIn("fresh", detail)

    def test_stale_missing_and_ok_false_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fresh, detail = check(self._write(root, 400), 120)
            self.assertFalse(fresh)
            self.assertIn("stale", detail)
            fresh, _ = check(self._write(root, 15, ok=False), 120)
            self.assertFalse(fresh)
            fresh, _ = check(root / "absent.json", 120)
            self.assertFalse(fresh)
            symlink = root / "link.json"
            symlink.symlink_to(self._write(root, 15))
            self.assertFalse(check(root / "link.json", 120)[0])

    def test_cli_exit_codes_and_keepalive_wiring(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(Path(tmp), 10)
            self.assertEqual(main(["--path", str(path), "--max-age", "120"]), 0)
            self.assertEqual(main(["--path", str(path), "--max-age", "1"]), 1)
        # The repo script is the single source copied into the released kit.
        source = (ROOT / "scripts" / "heartbeat_watchdog.py").read_text(encoding="utf-8")
        self.assertIn("HEARTBEAT_WATCHDOG_", source)
        self.assertIn("'STALE'", source)
        self.assertIn("never writes", source)
        kit_source = ROOT / "kit-source-v11.23"
        self.assertTrue((kit_source / "heartbeat_watchdog.py").is_file())
        self.assertEqual((kit_source / "heartbeat_watchdog.py").read_bytes(),
                         (ROOT / "scripts" / "heartbeat_watchdog.py").read_bytes())
        keepalive = (kit_source / "10-KEEPALIVE.cmd").read_text(encoding="utf-8")
        self.assertIn("heartbeat_watchdog.py", keepalive)
        self.assertIn("--max-age 300", keepalive)
        self.assertIn("STALE_HB", keepalive)
        self.assertIn("1-START-LIVE-24X7-CORE-V11.cmd", keepalive)
        self.assertIn("replace(b'\\r\\n',b'\\n').replace(b'\\n',b'\\r\\n')", keepalive)


if __name__ == "__main__":
    unittest.main()
