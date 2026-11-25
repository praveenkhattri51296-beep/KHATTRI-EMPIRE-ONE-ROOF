"""Core V1 continuous supervisor: alias repair, auto-start, live watchers."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUP_PATH = (ROOT / "kit-source-v11.23" / "app" / "scripts"
            / "core_supervisor.py")
_spec = importlib.util.spec_from_file_location("_core_supervisor", SUP_PATH)
SUP = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(SUP)

MIRROR_PATH = (ROOT / "kit-source-v11.23" / "app" / "scripts"
               / "laptop_runtime_mirror.py")
_mspec = importlib.util.spec_from_file_location("_core_mirror", MIRROR_PATH)
MIRROR = importlib.util.module_from_spec(_mspec)
assert _mspec and _mspec.loader
_mspec.loader.exec_module(MIRROR)

KIT_SOURCE = ROOT / "kit-source-v11.23"


class CoreSupervisorTests(unittest.TestCase):
    def test_canonical_alias_repairs_empty_placeholder_without_copying(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "Khattri-Sovereign-Core-v11"
            canonical = root / "KHATTRI-SUPREME-V1"
            legacy.mkdir()
            (legacy / "VERSION.json").write_text('{"version":"11.42.0"}')
            canonical.mkdir()  # stale empty placeholder from a failed first start
            calls = []

            def fake_runner(argv):
                calls.append(argv)
                # Simulate mklink /J: the alias now resolves to the real kit.
                canonical.mkdir()
                (canonical / "VERSION.json").write_text(
                    '{"version":"11.42.0"}')
                return True, "junction created"

            result = SUP.ensure_canonical_alias(canonical, legacy,
                                                runner=fake_runner,
                                                os_name="nt")
            self.assertEqual(result["state"], "junction_created")
            self.assertTrue(result["changed"])
            self.assertEqual(calls[0][:4], ["cmd", "/c", "mklink", "/J"])
            self.assertEqual((canonical / "VERSION.json").read_text(),
                             (legacy / "VERSION.json").read_text())
            self.assertTrue(list(legacy.iterdir()))

    def test_canonical_alias_refuses_foreign_nonempty_directory(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "legacy"
            canonical = root / "canonical"
            for folder in (legacy, canonical):
                folder.mkdir()
            (legacy / "VERSION.json").write_text("{}")
            (canonical / "FOREIGN.txt").write_text("human inspection")
            result = SUP.ensure_canonical_alias(canonical, legacy,
                                                runner=lambda _: (True, ""),
                                                os_name="nt")
            self.assertEqual(result["state"], "refused_canonical_nonempty")
            self.assertTrue((canonical / "FOREIGN.txt").is_file())

    def test_autostart_tasks_are_self_registered(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "1-START-LIVE-24X7-CORE-V11.cmd").write_text("x")
            (root / "10-KEEPALIVE.cmd").write_text("x")
            original = SUP.CANONICAL_ROOT
            SUP.CANONICAL_ROOT = root
            calls = []
            try:
                out = SUP.ensure_autostart(
                    runner=lambda argv: (calls.append(argv) or True, ""),
                    os_name="nt")
            finally:
                SUP.CANONICAL_ROOT = original
            self.assertEqual(out["state"], "checked")
            self.assertEqual(set(out["tasks"].values()), {"registered"})
            names = [argv[argv.index("/TN") + 1] for argv in calls]
            self.assertEqual(names, [SUP.LOGON_TASK, SUP.KEEPALIVE_TASK])
            self.assertIn("/SC", calls[0])
            self.assertIn("ONLOGON", calls[0])
            self.assertIn("5", calls[1])

    def test_run_once_writes_truthful_receipt_and_refreshes_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            legacy = root / "legacy"
            kit = root / "KHATTRI-SUPREME-V1"
            runtime = kit / "runtime"
            (kit / "app" / "scripts").mkdir(parents=True)
            runtime.mkdir(parents=True)
            (legacy).mkdir()
            (legacy / "VERSION.json").write_text('{"version":"11.42.0"}')
            (kit / "VERSION.json").write_text('{"version":"11.42.0"}')
            for name in ("1-START-LIVE-24X7-CORE-V11.cmd", "10-KEEPALIVE.cmd"):
                (kit / name).write_text("x")
            worker_body = '''from pathlib import Path
CALLS = []
def supervise_sidecars(ledger, *, _runner=None, _platform=None, _now=None):
    CALLS.append(("supervise", str(ledger), _platform))
    return {"schema":"KHATTRI_SIDECAR_SUPERVISOR_V1","state":"degraded",
            "sidecars":{"KHATTRI-AUTO-UPDATER":{"proof":"stale","action":"respawned"}},
            "respawns_total":1}
def _default_sidecar_runner(op, payload):
    return True, "fake"
def _write_system_manifest(root, runtime):
    CALLS.append(("manifest", str(root), str(runtime)))
    (Path(runtime) / "SYSTEM-MANIFEST.json").write_text("{}\\n")
    return True
'''
            (kit / "app" / "scripts" / "laptop_24x7_worker.py").write_text(
                worker_body)

            original_canonical, original_legacy = SUP.CANONICAL_ROOT, SUP.LEGACY_ROOT
            SUP.CANONICAL_ROOT, SUP.LEGACY_ROOT = kit, legacy
            seen = []

            def command_runner(argv):
                seen.append(argv)
                return True, "ok"

            def sidecar_runner(op, payload):
                seen.append((op, payload))
                return True, "ok"

            try:
                receipt = SUP.run_once(kit, runtime, runner=command_runner,
                                       sidecar_runner=sidecar_runner,
                                       platform="nt")
            finally:
                SUP.CANONICAL_ROOT, SUP.LEGACY_ROOT = original_canonical, original_legacy

            self.assertEqual(receipt["supervisor_state"], "degraded")
            self.assertEqual(receipt["respawns_total"], 1)
            self.assertEqual(receipt["loop"], "watch")
            self.assertIs(receipt["publish_authorized"], False)
            self.assertIs(receipt["real_money_access"], False)
            self.assertIs(receipt["ch2_unlock"], False)
            self.assertEqual(receipt["network_calls"], 0)
            self.assertTrue(receipt["manifest_written"])
            saved = json.loads((runtime / SUP.STATUS_NAME).read_text())
            self.assertEqual(saved["alias"]["state"], "canonical_present")
            self.assertTrue((runtime / "SYSTEM-MANIFEST.json").is_file())

    def test_halt_flags_are_observed_never_overridden(self):
        with tempfile.TemporaryDirectory() as td:
            kit = Path(td)
            runtime = kit / "runtime"
            (kit / "app").mkdir(parents=True)
            runtime.mkdir()
            self.assertIsNone(SUP.halt_reason(kit, runtime))
            (kit / "app" / "PAUSE.flag").write_text("")
            self.assertEqual(SUP.halt_reason(kit, runtime), "pause")
            (kit / "app" / "PAUSE.flag").unlink()
            (runtime / "SECURITY-HALT.flag").write_text("ledger_integrity_tamper_detected")
            self.assertEqual(SUP.halt_reason(kit, runtime), "security_halt")


class ContinuousLoopWiringTests(unittest.TestCase):
    def test_shipped_cmd_files_launch_watchers_not_manual_reruns(self):
        start = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        keepalive = (KIT_SOURCE / "10-KEEPALIVE.cmd").read_bytes()
        apply_once = (KIT_SOURCE / "9-APPLY-PENDING-UPDATE.cmd").read_bytes()
        self.assertIn(b"auto_updater.py\" --watch --interval 10", start)
        self.assertIn(b"KHATTRI-CORE-SUPERVISOR", start)
        self.assertIn(b"core_supervisor.py\" --alias-only", start)
        self.assertIn(b"core_supervisor.py\" --autostart-only", start)
        self.assertIn(b"core_supervisor.py\" --once", keepalive)
        self.assertIn(b"core_supervisor.py\" --watch", apply_once)
        self.assertNotIn(b"double-click", apply_once)
        for raw in (start, keepalive, apply_once):
            self.assertFalse([line for line in raw.splitlines(keepends=True)
                              if line.endswith(b"\n") and not line.endswith(b"\r\n")])

    def test_mirror_carries_supervisor_receipt_but_no_secrets(self):
        self.assertIn("core-supervisor-status.json", MIRROR.MIRRORABLE)
        self.assertIn("core-supervisor-crash.log", MIRROR.MIRRORABLE_OPTIONAL)
        self.assertNotIn("core-supervisor-status.json", MIRROR.FORBIDDEN_NAMES)

    def test_new_supervisor_is_version_pinned_in_kit_manifest(self):
        spec = importlib.util.spec_from_file_location(
            "_kit_version_for_supervisor",
            KIT_SOURCE / "app" / "scripts" / "kit_version.py")
        kv = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(kv)
        self.assertIn("app/scripts/core_supervisor.py", kv.APP_FILES)
        self.assertEqual(len(kv.APP_FILES), 43)


if __name__ == "__main__":
    unittest.main()
