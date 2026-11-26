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
