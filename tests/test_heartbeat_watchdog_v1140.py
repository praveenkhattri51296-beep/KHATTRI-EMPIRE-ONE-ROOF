"""Legacy read-only heartbeat probe remains available; it cannot launch V1."""
import json
import os
import tempfile
from unittest import mock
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

    def test_replaced_heartbeat_between_stat_and_open_is_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self._write(root, 15)
            replacement = root / 'replacement.json'
            replacement.write_bytes(path.read_bytes())
            real_path_open, real_os_open = Path.open, os.open
            swapped = []
            def swap():
                if not swapped:
                    replacement.replace(path)
                    swapped.append(True)
            def path_open(target, *args, **kwargs):
                if target == path:
                    swap()
                return real_path_open(target, *args, **kwargs)
            def os_open(target, *args, **kwargs):
                if os.fspath(target) == str(path):
                    swap()
                return real_os_open(target, *args, **kwargs)
            with mock.patch.object(Path, 'open', path_open), mock.patch.object(os, 'open', os_open):
                fresh, _ = check(path, 120)
            self.assertTrue(swapped)
            self.assertFalse(fresh)
            self.assertTrue(path.is_file())

    def test_replacement_during_bounded_read_is_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self._write(root, 15)
            replacement = root / 'replacement.json'
            replacement.write_bytes(path.read_bytes())
            real_fdopen = os.fdopen
            class ReplacingReader:
                def __init__(self, stream): self.stream = stream
                def __enter__(self): return self
                def __exit__(self, *args): return self.stream.__exit__(*args)
                def fileno(self): return self.stream.fileno()
                def read(self, count):
                    raw = self.stream.read(count)
                    replacement.replace(path)
                    return raw
            with mock.patch.object(os, 'fdopen', side_effect=lambda *a, **kw: ReplacingReader(real_fdopen(*a, **kw))):
                fresh, detail = check(path, 120)
            self.assertFalse(fresh)
            self.assertEqual(detail, 'file_changed')

    def test_ambiguous_timestamp_syntax_cannot_establish_freshness(self):
        now = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)
        invalid = ('2026-01-02T12:00:00-00:00', '2026-01-02 12:00:00+00:00',
                   '20260102T120000Z', '2026-01-02T12:00:00+00:00:01',
                   '2026-01-02T12:00:00+00:60', '2026-01-02T12:00:00.0000001Z',
                   ' 2026-01-02T12:00:00Z ')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'heartbeat.json'
            for stamp in invalid:
                raw = json.dumps({'ok': True, 'updated_at_utc': stamp}).encode()
                path.write_bytes(raw)
                with self.subTest(stamp=stamp):
                    self.assertEqual(check(path, 120, now), (False, 'content_time_unconfirmed'))
                    self.assertEqual(path.read_bytes(), raw)
            for stamp in ('2026-01-02T12:00:00Z', '2026-01-02T17:30:00+05:30',
                          '2026-01-02T06:30:00-05:30', '2026-01-02T12:00:00.000000+00:00'):
                path.write_text(json.dumps({'ok': True, 'updated_at_utc': stamp}))
                with self.subTest(valid=stamp):
                    self.assertTrue(check(path, 120, now)[0])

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

    def test_mtime_missing_ok_and_truthy_values_never_prove_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'heartbeat.json'
            stamp = datetime.now(timezone.utc).isoformat()
            for doc in ({}, {'ok':True}, {'updated_at_utc':stamp},
                        {'ok':'false','updated_at_utc':stamp}, {'ok':1,'updated_at_utc':stamp}):
                with self.subTest(doc=doc):
                    path.write_text(json.dumps(doc))
                    self.assertFalse(check(path,120)[0])

    def test_naive_future_and_conflicting_timestamps_are_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'heartbeat.json'
            now = datetime.now(timezone.utc)
            docs = [ {'ok':True,'updated_at_utc':now.replace(tzinfo=None).isoformat()},
                     {'ok':True,'updated_at_utc':(now+timedelta(seconds=1)).isoformat()},
                     {'ok':True,'updated_at_utc':now.isoformat(),'generated_utc':(now-timedelta(seconds=1)).isoformat()},
                     {'ok':True,'updated_at_utc':'invalid','generated_utc':now.isoformat()} ]
            for doc in docs:
                with self.subTest(doc=doc):
                    path.write_text(json.dumps(doc));self.assertFalse(check(path,120,now)[0])

    def test_ambiguous_and_deep_json_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'heartbeat.json'
            stamp = datetime.now(timezone.utc).isoformat()
            raws = ['{"ok":false,"ok":true,"updated_at_utc":"'+stamp+'"}',
                    '{"ok":true,"updated_at_utc":"'+stamp+'","extra":NaN}',
                    '{"x":'+ '['*5000+'0'+']'*5000+'}']
            for raw in raws:
                with self.subTest(size=len(raw)):
                    path.write_text(raw);self.assertFalse(check(path,120)[0])

    def test_invalid_age_and_naive_review_time_are_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(Path(tmp),1)
            for age in (True,0,-1,'120'):
                with self.subTest(age=age):self.assertFalse(check(path,age)[0])
            self.assertFalse(check(path,120,datetime.now())[0])

    def test_cli_exit_codes_and_no_keepalive_takeover(self):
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
        self.assertIn('core_supervisor.py" --watch', keepalive)
        self.assertNotIn("heartbeat_watchdog.py", keepalive)
        self.assertNotIn("STALE_HB", keepalive)
        self.assertNotIn("netstat", keepalive)


if __name__ == "__main__":
    unittest.main()
