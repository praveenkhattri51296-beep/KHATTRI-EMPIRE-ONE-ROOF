from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = (Path(__file__).resolve().parents[1] / "kit-source-v11.23" /
               "app" / "scripts" / "system_manifest.py")
spec = importlib.util.spec_from_file_location("kit_system_manifest", MODULE_PATH)
assert spec and spec.loader
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SystemManifestTests(unittest.TestCase):
    def test_atomic_snapshot_contains_sources_safety_and_real_health_fields(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            runtime = root / "runtime"
            runtime.mkdir()
            (root / "VERSION.json").write_text(json.dumps({"version": "11.35.0"}))
            (runtime / "heartbeat.json").write_text(json.dumps({"ok": True, "utc": "2026-11-24T00:00:00Z"}))
            (runtime / "scheduler-status.json").write_text(json.dumps({"tick_utc": "now", "jobs": {"integrity": {}}}))
            (runtime / "nightly-status.json").write_text(json.dumps({"health": {"state": "degraded"}}))
            (runtime / "auto-updater-status.json").write_text(json.dumps({"current_version": "11.35.0"}))
            target = module.write_manifest(root, runtime)
            data = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(data["system"]["kit_version"], "11.35.0")
            self.assertEqual(data["system"]["publish_authorized"], False)
            self.assertEqual(data["system"]["bootstrap_pr"], 87)
            self.assertIn("kit_update_source", data["sources"]["google_drive_folder_ids"])
            self.assertEqual(data["health"]["heartbeat_ok"], True)
            self.assertEqual(data["health"]["scheduler_jobs"], ["integrity"])
            self.assertEqual(data["health"]["nightly_health"], "degraded")

    def test_worker_canonical_heartbeat_time_is_exported_without_legacy_override(self):
        worker_source = (MODULE_PATH.parent / 'laptop_24x7_worker.py').read_text()
        self.assertIn('"updated_at_utc": report["checked_at_utc"]', worker_source)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            path = runtime / 'heartbeat.json'
            stamp = '2026-11-24T00:00:00Z'
            for extra in ({}, {'utc': '2000-01-01T00:00:00Z', 'timestamp': '1999-01-01T00:00:00Z'}):
                with self.subTest(extra=extra):
                    path.write_text(json.dumps({'ok': True, 'updated_at_utc': stamp, **extra}))
                    self.assertEqual(module.build_manifest(root, runtime)['health']['heartbeat_utc'], stamp)
            # A malformed canonical observation must not be hidden by an old alias.
            path.write_text(json.dumps({'ok': True, 'updated_at_utc': [], 'utc': stamp}))
            self.assertIsNone(module.build_manifest(root, runtime)['health']['heartbeat_utc'])
            path.write_text(json.dumps({'ok': False, 'timestamp': stamp}))
            payload = module.build_manifest(root, runtime)
            self.assertEqual(payload['health']['heartbeat_utc'], stamp)
            self.assertIs(payload['health']['heartbeat_ok'], False)

    def test_unrecognised_scalar_payloads_are_not_forwarded_as_public_labels(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            sentinel = 'private-fixture-not-a-public-label'
            for relative, payload in (
                ('VERSION.json', {'version': sentinel}),
                ('runtime/heartbeat.json', {'ok': False, 'updated_at_utc': sentinel}),
                ('runtime/scheduler-status.json', {'tick_utc': sentinel}),
                ('runtime/auto-updater-status.json', {'current_version': sentinel}),
                ('runtime/nightly-status.json', {'health': {'state': sentinel}})):
                (root / relative).write_text(json.dumps(payload))
            payload = module.build_manifest(root, runtime)
            self.assertNotIn(sentinel, json.dumps(payload))
            self.assertIsNone(payload['system']['kit_version'])
            for field in ('heartbeat_utc', 'scheduler_tick_utc', 'updater_version', 'nightly_health'):
                self.assertIsNone(payload['health'][field])

    def test_typed_time_labels_accept_offsets_but_not_invalid_or_naive_dates(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            path = runtime / 'heartbeat.json'
            for stamp in ('2026-11-25T12:00:00Z', '2026-11-25T17:30:00+05:30'):
                path.write_text(json.dumps({'updated_at_utc': stamp}))
                self.assertEqual(module.build_manifest(root, runtime)['health']['heartbeat_utc'], stamp)
            for stamp in ('now', '2026-11-25T12:00:00', '2026-02-30T12:00:00Z'):
                path.write_text(json.dumps({'updated_at_utc': stamp, 'utc': '2026-11-25T12:00:00Z'}))
                self.assertIsNone(module.build_manifest(root, runtime)['health']['heartbeat_utc'])

    def test_unknown_or_normalized_invalid_offsets_are_not_exported_as_times(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); runtime = root / 'runtime'; runtime.mkdir()
            heartbeat = runtime / 'heartbeat.json'; scheduler = runtime / 'scheduler-status.json'
            for offset in ('-00:00', '+04:90', '-04:90', '+24:00', '+00:60'):
                stamp = '2026-11-25T12:00:00' + offset
                with self.subTest(offset=offset):
                    raw = json.dumps({'updated_at_utc': stamp, 'utc': '2026-11-25T12:00:00Z'})
                    heartbeat.write_text(raw); scheduler.write_text(json.dumps({'tick_utc': stamp}))
                    payload = module.build_manifest(root, runtime)
                    self.assertIsNone(payload['health']['heartbeat_utc'])
                    self.assertIsNone(payload['health']['scheduler_tick_utc'])
                    self.assertEqual(heartbeat.read_text(), raw)
            for suffix in ('Z', '+00:00', '+05:30', '+05:45', '-04:00'):
                stamp = '2026-11-25T12:00:00' + suffix
                with self.subTest(suffix=suffix):
                    self.assertEqual(module._time_label(stamp), stamp)

    def test_malformed_report_shapes_do_not_crash_or_export_objects(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir()
            (runtime/'scheduler-status.json').write_text(json.dumps({'jobs':['private-fixture']}))
            (runtime/'heartbeat.json').write_text(json.dumps({'ok':{'private':'fixture'},'utc':['private-fixture']}))
            payload=module.build_manifest(root,runtime)
            self.assertEqual(payload['health']['scheduler_jobs'],[])
            self.assertIsNone(payload['health']['heartbeat_ok'])
            self.assertIsNone(payload['health']['heartbeat_utc'])
            self.assertNotIn('private-fixture',json.dumps(payload))

    def test_ambiguous_deep_and_oversized_reports_are_unknown(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();path=runtime/'heartbeat.json'
            for raw in (b'{"ok":false,"ok":true}',b'{"x":'+b'['*5000+b'0'+b']'*5000+b'}',b' '*(256*1024+1)):
                with self.subTest(size=len(raw)):
                    path.write_bytes(raw)
                    self.assertIsNone(module.build_manifest(root,runtime)['health']['heartbeat_ok'])

    def test_linked_report_is_not_read_as_health(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);runtime=root/'runtime';runtime.mkdir();source=root/'outside.json'
            source.write_text('{"ok":true}');target=runtime/'heartbeat.json'
            try:target.symlink_to(source)
            except (OSError,NotImplementedError):self.skipTest('symlink unavailable')
            self.assertIsNone(module.build_manifest(root,runtime)['health']['heartbeat_ok'])
            self.assertEqual(source.read_text(),'{"ok":true}')

    def test_release_launchers_lock_canonical_d_root_and_drop_legacy_g_updater_target(self):
        source = MODULE_PATH.parents[2]
        start = (source / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        updater = (source / "9-APPLY-PENDING-UPDATE.cmd").read_text(encoding="utf-8")
        supervisor = (source / "app/scripts/core_supervisor.py").read_text(encoding="utf-8")
        self.assertIn(r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1", supervisor)
        self.assertIn('core_supervisor.py" --watch', start)
        self.assertIn("exit /b 2", updater)
        self.assertNotIn("auto_updater.py", updater)
        self.assertNotIn(r"G:\My Drive\00-KHATTRI-LAPTOP-24X7-CORE-V11", updater)

    def test_missing_reports_remain_unknown_not_healthy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "VERSION.json").write_text(json.dumps({"version": "11.35.0"}))
            payload = module.build_manifest(root, root / "runtime")
            self.assertIsNone(payload["health"]["heartbeat_ok"])
            self.assertIsNone(payload["health"]["scheduler_tick_utc"])


if __name__ == "__main__":
    unittest.main()
