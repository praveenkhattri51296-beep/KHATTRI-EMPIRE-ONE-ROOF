"""The watchdog is what makes 24/7 honest: a stale beat must fail."""
from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import heartbeat_watchdog as hb  # noqa: E402


class ParseTests(unittest.TestCase):
    def test_iso_with_z_parses(self):
        got = hb._parse_utc("2026-12-08T00:00:00Z")
        self.assertEqual(got.year, 2026)

    def test_naive_timestamp_is_rejected_not_assumed(self):
        self.assertIsNone(hb._parse_utc("2026-12-08T00:00:00"))

    def test_garbage_is_none(self):
        for raw in ("", "yesterday", None, 12, [], {}):
            with self.subTest(raw=raw):
                self.assertIsNone(hb._parse_utc(raw))

    def test_non_finite_floats_are_refused(self):
        for raw in ("NaN", "Infinity", "-Infinity", float("nan"), float("inf")):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    hb._finite_float(raw)

    def test_real_floats_survive(self):
        self.assertEqual(hb._finite_float("1.5"), 1.5)
        self.assertEqual(hb._finite_float(2), 2.0)

    def test_unknown_local_offset_is_not_utc_evidence(self):
        self.assertIsNone(hb._parse_utc("2026-12-08T00:00:00-00:00"))

    def test_compact_date_is_rejected(self):
        self.assertIsNone(hb._parse_utc("20261208T000000Z"))


class CheckTests(unittest.TestCase):
    def _write(self, payload: dict) -> Path:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        import json
        json.dump(payload, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink, missing_ok=True)
        return Path(tmp.name)

    # The watchdog requires ok:true AND a timestamp in one of its own fields.
    def test_fresh_beat_passes(self):
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        path = self._write({"ok": True,
                            "updated_at_utc": (now - timedelta(minutes=1)).isoformat()})
        ok, reason = hb.check(path, 3600, now=now)
        self.assertTrue(ok, reason)

    def test_stale_beat_fails(self):
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        path = self._write({"ok": True,
                            "updated_at_utc": (now - timedelta(hours=3)).isoformat()})
        ok, reason = hb.check(path, 3600, now=now)
        self.assertFalse(ok)
        self.assertIn("stale", reason)

    def test_ok_false_fails(self):
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        path = self._write({"ok": False, "updated_at_utc": now.isoformat()})
        self.assertFalse(hb.check(path, 3600, now=now)[0])

    def test_two_disagreeing_timestamps_fail(self):
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        path = self._write({"ok": True, "updated_at_utc": now.isoformat(),
                            "timestamp": (now - timedelta(hours=1)).isoformat()})
        ok, reason = hb.check(path, 3600, now=now)
        self.assertFalse(ok)
        self.assertIn("content_time", reason)

    def test_missing_file_fails(self):
        ok, reason = hb.check(ROOT / "no-beat.json", 60)
        self.assertFalse(ok)
        self.assertTrue(reason)

    def test_invalid_max_age_is_refused(self):
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        path = self._write({"ok": True, "updated_at_utc": now.isoformat()})
        for bad in (0, -1, "60"):
            with self.subTest(bad=bad):
                self.assertFalse(hb.check(path, bad, now=now)[0])

    def test_beat_from_the_future_fails(self):
        now = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
        path = self._write({"ok": True,
                            "updated_at_utc": (now + timedelta(hours=2)).isoformat()})
        ok, reason = hb.check(path, 3600, now=now)
        self.assertFalse(ok)
        self.assertIn("future", reason)

    def test_duplicate_json_keys_are_detected(self):
        with self.assertRaises(ValueError):
            hb._unique([("a", 1), ("a", 2)])


if __name__ == "__main__":
    unittest.main()
