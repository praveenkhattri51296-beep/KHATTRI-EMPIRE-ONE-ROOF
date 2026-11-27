"""v11.23 laptop-kit tests: storage pool, pagefile watch, low-RAM stagger.

Plus zero-regression pins for the v11.15 sidecar epoch-restart and the
standing locks (RULE 10 no-pem, no wipe semantics, no trading hooks).
unittest-compatible (run_bounded_tests) and pytest-compatible.
"""
import sys

sys.dont_write_bytecode = True

from contextlib import ExitStack, contextmanager
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
KIT_SOURCE = REPO_ROOT / "kit-source-v11.23"
SCRIPTS = KIT_SOURCE / "app" / "scripts"

from test_ch1_launch_schedule_gate import bind_dispatch_fixture  # noqa: E402
from deployment.ch1_ch2_worker import worker as W  # noqa: E402


def load_kit_module(name, tag="t1123"):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(f"_{tag}_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def backdate(path, days):
    past = time.time() - days * 86400.0
    os.utime(path, (past, past))


class V1123PoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = load_kit_module("storage_pool.py")

    def test_device_probe_only_uses_known_fixed_drive_roots(self):
        types = {"C:\\": 3, "D:\\": 3, "E:\\": 4, "F:\\": 2, "G:\\": 1}
        get_type = mock.Mock(side_effect=types.__getitem__)
        self.assertEqual(self.pool._fixed_windows_roots(get_type), ["C:\\", "D:\\"])
        self.assertEqual([call.args[0] for call in get_type.call_args_list], list(types))

    def test_pick_freest(self):
        drives = [{"device": "C:", "free_bytes": 5},
                  {"device": "G:", "free_bytes": 9},
                  {"device": "D:", "free_bytes": 9},
                  {"device": "Z:", "free_bytes": 99}]
        pick = self.pool.pick_freest(drives, "C:")
        self.assertEqual(pick["device"], "D:")  # tie G:/D: breaks by name
        self.assertIsNone(self.pool.pick_freest([{"device": "C:", "free_bytes": 5}], "C:"))
        self.assertIsNone(self.pool.pick_freest([{"device": "Z:", "free_bytes": 99}], "C:"))

    def test_storage_pass_preserves_old_logs_archives_versions_and_vaults(self):
        with tempfile.TemporaryDirectory(prefix="t1123-preserve-") as tmp:
            kit = Path(tmp).resolve()
            runtime = kit / "runtime"
            old = {
                "watchdog-errors.log": b"same old log bytes\n",
                "duplicate.log": b"same old log bytes\n",
                "old.log.gz": b"prior gzip payload",
                "ledger_archive/khattri-archived-20261101-10.jsonl": b"prior ledger",
                "archive/V1.39-Laptop-Kit.zip": b"prior release",
                "backup-old/app/x.log": b"backup log bytes",
                "sealed-vault/opaque.payload": b"synthetic vault marker",
                "khattri_v11_ledger.jsonl": b"current ledger",
            }
            for name, body in old.items():
                item = runtime / name
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(body)
                backdate(item, 30)
            stamps = {name: (runtime / name).stat().st_mtime_ns for name in old}
            for _ in range(2):
                self.assertEqual(self.pool.main(["--kit-root", str(kit)]), 0)
            self.assertEqual({p.relative_to(runtime).as_posix() for p in runtime.rglob("*") if p.is_file()},
                             set(old) | {self.pool.REPORT_NAME})
            for name, body in old.items():
                item = runtime / name
                self.assertEqual(item.read_bytes(), body)
                self.assertEqual(item.stat().st_mtime_ns, stamps[name])
            report = json.loads((runtime / self.pool.REPORT_NAME).read_text())
            self.assertEqual(report["mode"], "capacity_only")
            self.assertEqual(report["retention"]["compressed"], 0)
            self.assertEqual(report["retention"]["deduped"], 0)
            self.assertEqual(report["routing"]["moved"], 0)
            self.assertIsNone(report["cold_target"])
            self.assertIs(report["publish_authorized"], False)
            self.assertTrue(report["generated_utc"].endswith("+00:00"))

    def test_missing_capacity_is_a_fresh_nonzero_hold(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(self.pool, "scan_drives", return_value=[]):
            kit = Path(tmp).resolve()
            self.assertEqual(self.pool.main(["--kit-root", str(kit)]), 2)
            report = json.loads((kit / "runtime" / self.pool.REPORT_NAME).read_text())
            self.assertEqual(report["state"], "capacity_unavailable")
            self.assertEqual(report["drives"], [])
            self.assertIsNone(report["freest_pool_drive"])

    def test_old_mutating_route_argument_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp).resolve()
            with self.assertRaises(SystemExit) as ctx:
                self.pool.main(["--kit-root", str(kit), "--cold-target", str(kit / "cold")])
            self.assertEqual(ctx.exception.code, 2)
            self.assertEqual(list(kit.iterdir()), [])

    def test_out_of_kit_runtime_and_linked_receipt_are_not_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp).resolve()
            kit = fixture / "kit"
            kit.mkdir()
            outside = fixture / "runtime"
            outside.mkdir()
            self.assertEqual(self.pool.main(["--kit-root", str(kit), "--runtime", str(outside)]), 2)
            self.assertEqual(list(outside.iterdir()), [])
            runtime = kit / "runtime"
            runtime.mkdir()
            original = outside / self.pool.REPORT_NAME
            original.write_text("preserve original")
            os.link(original, runtime / self.pool.REPORT_NAME)
            self.assertEqual(self.pool.main(["--kit-root", str(kit)]), 2)
            self.assertEqual(original.read_text(), "preserve original")
            self.assertEqual((runtime / self.pool.REPORT_NAME).read_text(), "preserve original")


class V1123PagefileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tg = load_kit_module("thermal_guard.py")

    def test_parse_wmic_pagefile_canned(self):
        canned = ("Name=C:\\pagefile.sys\r\nCurrentUsage=120\r\nPeakUsage=400\r\n\r\n"
                  "Name=D:\\pagefile.sys\r\nCurrentUsage=0\r\nPeakUsage=10\r\n\r\n")
        rows = self.tg.parse_wmic_pagefile(canned)
        self.assertEqual(rows, [{"name": "C:\\pagefile.sys", "used_mb": 120, "peak_mb": 400},
                                {"name": "D:\\pagefile.sys", "used_mb": 0, "peak_mb": 10}])

    def test_sample_pagefile_shape(self):
        pf = self.tg._sample_pagefile()
        self.assertIn("present", pf)
        self.assertIn("source", pf)
        self.assertIsInstance(pf["present"], bool)

    def test_report_carries_pagefile_and_note_key(self):
        with tempfile.TemporaryDirectory(prefix="t1123-pf-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            report = self.tg.build_report(runtime, SCRIPTS)
            self.assertIn("pagefile", report["sample"])
            self.assertIn("pagefile_note", report)

    def test_thermal_pass_does_not_inspect_or_prune_old_scratch(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            scratch = runtime / "scratch"
            scratch.mkdir()
            old = scratch / "kept.log.gz"
            with old.open("wb") as stream:
                stream.write(b"old-log-header")
                stream.truncate(1025)
            reading = {"cpu_percent": 5, "mem_percent": 5, "disk_percent": 5, "temp_c": None}
            with mock.patch.object(self.tg, "sample", return_value=reading), \
                 mock.patch.object(self.tg, "top_processes_by_memory", return_value=[]), \
                 mock.patch.object(self.tg, "HYGIENE_CAP_BYTES", 1024):
                report = self.tg.build_report(runtime, SCRIPTS)
            self.assertEqual(report["state"], "normal")
            self.assertEqual(report["hygiene"]["state"], "not_scanned_no_eviction")
            self.assertIsNone(report["hygiene"]["files_seen"])
            self.assertEqual(report["hygiene"]["removed_files"], 0)
            self.assertEqual(old.stat().st_size, 1025)
            with old.open("rb") as stream:
                self.assertEqual(stream.read(14), b"old-log-header")

    def test_note_when_low_ram_and_no_pagefile(self):
        with tempfile.TemporaryDirectory(prefix="t1123-note-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            fake_sample = {"cpu_percent": 10.0, "mem_percent": 95.5, "disk_percent": 10.0,
                           "temp_c": None, "os": "windows", "power": {"source": "ac"},
                           "pagefile": {"present": False, "source": "wmic_pagefile"}}
            with mock.patch.object(self.tg, "sample", return_value=dict(fake_sample)):
                report = self.tg.build_report(runtime, SCRIPTS)
            self.assertEqual(report["pagefile_note"], "virtual_ram_absent_on_low_ram")
            # The note is info-only: level still comes from classify().
            level, _reasons = self.tg.classify(fake_sample)
            self.assertEqual(report["instant_level"], level)


class V1123StaggerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s1 = load_kit_module("stage1_suite.py")

    def test_ram_gate_defers_heavy_keeps_ch2(self):
        with tempfile.TemporaryDirectory(prefix="t1123-ram-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            (runtime / "stage1-topics.json").write_text('{"topics": ["alpha beta gamma"]}')
            with mock.patch.object(self.s1, "_mem_percent", return_value=90.0), \
                 mock.patch("time.sleep", return_value=None):
                summary = self.s1.build_summary(KIT_SOURCE, runtime)
            self.assertTrue(summary["ram"]["low_ram_mode"])
            self.assertEqual(summary["ram"]["waits"], 2)
            self.assertIn("igfb_prep", summary["ram"]["deferred"])
            igfb = summary["modules"]["igfb_prep"]
            self.assertEqual((igfb["state"], igfb["reason"]), ("pending", "ram_deferred"))
            self.assertEqual(summary["modules"]["ch2_prep"]["state"], "ok")

    def test_no_inputs_no_deferral_labels(self):
        with tempfile.TemporaryDirectory(prefix="t1123-noinp-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            with mock.patch.object(self.s1, "_mem_percent", return_value=90.0), \
                 mock.patch("time.sleep", return_value=None):
                summary = self.s1.build_summary(KIT_SOURCE, runtime)
            self.assertTrue(summary["ram"]["low_ram_mode"])
            self.assertEqual(summary["ram"]["deferred"], [])
            self.assertEqual(summary["modules"]["igfb_prep"]["reason"], "topics_missing")
            self.assertEqual(summary["modules"]["ch2_prep"]["state"], "ok")

    def test_healthy_ram_runs_normally(self):
        with tempfile.TemporaryDirectory(prefix="t1123-ok-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            (runtime / "stage1-topics.json").write_text('{"topics": ["alpha beta gamma"]}')
            with mock.patch.object(self.s1, "_mem_percent", return_value=50.0), \
                 mock.patch("time.sleep", return_value=None) as slept:
                summary = self.s1.build_summary(KIT_SOURCE, runtime)
            self.assertFalse(summary["ram"]["low_ram_mode"])
            self.assertEqual(summary["ram"]["waits"], 0)
            self.assertNotEqual(summary["modules"]["igfb_prep"].get("reason"), "ram_deferred")
            self.assertGreaterEqual(slept.call_count, 5)  # stagger pauses between modules


class V1123EpochRegressionTests(unittest.TestCase):
    def test_sidecar_table_matches_owned_role_roster(self):
        preflight = load_kit_module("boot_preflight.py")
        for table in (W.SIDECAR_TABLE, W.FAST_SIDECAR_TABLE):
            self.assertEqual(len(table), 5)
            self.assertEqual({role for role, _rel, _args in table},
                             {role for role in preflight.ROLE_NAMES if role.startswith("KHATTRI-")})

    def test_epoch_code_carried(self):
        from tools import build_laptop_kit
        repo_worker = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        self.assertIn(b"def ensure_sidecar_epoch", repo_worker)
        self.assertEqual(build_laptop_kit.WORKER_REPO_REL,
                         Path("deployment/ch1_ch2_worker/worker.py"))
        self.assertIn(Path("app/scripts/laptop_24x7_worker.py"),
                      build_laptop_kit.WORKER_KIT_TARGETS)

    def test_start_has_one_foreground_owner_and_no_carryover(self):
        text = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        command = [line for line in text.splitlines() if line.startswith("python ")]
        self.assertEqual(len(command), 1)
        self.assertIn('core_supervisor.py" --watch', command[0])
        self.assertNotIn("copy ", text.casefold())
        self.assertNotIn("start \"", text.casefold())

    def test_shipped_cmd_files_use_crlf_only(self):
        """Mixed LF lines break caret continuations in cmd.exe at runtime."""
        for path in sorted(KIT_SOURCE.glob("*.cmd")):
            for number, line in enumerate(path.read_bytes().splitlines(keepends=True), 1):
                self.assertFalse(
                    line.endswith(b"\n") and not line.endswith(b"\r\n"),
                    f"{path.name}:{number} has an LF-only line",
                )


class V1123LockTests(unittest.TestCase):
    def test_rule10_no_keys_in_kit(self):
        offenders = [str(p) for p in KIT_SOURCE.rglob("*")
                     if p.is_file() and p.suffix.lower() in (".pem", ".key", ".kdbx", ".pfx", ".p12")]
        self.assertEqual(offenders, [])

    def test_no_wipe_semantics_in_new_code(self):
        src = (SCRIPTS / "storage_pool.py").read_text(encoding="utf-8")
        for banned in ("shutil.rmtree", "os.removedirs", "send2trash", "os.system", "shell=True"):
            self.assertNotIn(banned, src)

    def test_no_trading_hooks_in_touched_code(self):
        for name in ("storage_pool.py", "stage1_suite.py", "thermal_guard.py",
                     "sovereign_scheduler.py", "laptop_runtime_mirror.py"):
            src = (SCRIPTS / name).read_text(encoding="utf-8").lower()
            self.assertNotIn("trading_finance", src, name)
            # The documented "no wipe semantics" promise is the only "wipe".
            self.assertNotIn("wipe", src.replace("no wipe semantics", ""), name)


class V1123SignatureArchiveTests(unittest.TestCase):
    BUNDLE = ("owner-pub.pem", "owner-attestation.json",
              "owner-attestation.sig", "blind-manifest.json")

    @classmethod
    def setUpClass(cls):
        cls.updater = load_kit_module("auto_updater.py")

    def _bundle_kit(self, root):
        base = root / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
        base.mkdir(parents=True, exist_ok=True)
        blobs = {}
        for i, name in enumerate(self.BUNDLE):
            blob = f"owner-bundle-{name}-{i}".encode()
            (base / name).write_bytes(blob)
            blobs[name] = blob
        return base, blobs

    def test_snapshot_hashes_bundle_files(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, blobs = self._bundle_kit(root)
            snap = self.updater._snapshot_signature_bundle(root)
            self.assertEqual(set(snap), set(self.BUNDLE))
            for name, blob in blobs.items():
                self.assertEqual(snap[name], hashlib.sha256(blob).hexdigest())
            (root / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
             / "owner-attestation.json").write_bytes(b"tampered")
            snap2 = self.updater._snapshot_signature_bundle(root)
            self.assertNotEqual(snap2["owner-attestation.json"],
                                snap["owner-attestation.json"])

    def test_snapshot_absent_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.updater._snapshot_signature_bundle(Path(tmp)), {})

    def test_ensure_restores_missing_file_from_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "live"
            fallback = Path(tmp) / "fb"
            live.mkdir()
            _, blobs = self._bundle_kit(fallback)
            pre = dict(self.updater._snapshot_signature_bundle(fallback))
            state, post, notes = self.updater._ensure_signature_bundle_live(
                live, pre, [fallback])
            self.assertEqual(state, "restored")
            self.assertEqual(set(post), set(self.BUNDLE))
            for name, blob in blobs.items():
                self.assertEqual(
                    (live / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE" / name).read_bytes(),
                    blob)

    def test_ensure_refuses_wrong_bytes_in_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = Path(tmp) / "live"
            fallback = Path(tmp) / "fb"
            live.mkdir()
            self._bundle_kit(fallback)
            pre = dict(self.updater._snapshot_signature_bundle(fallback))
            (fallback / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE"
             / "owner-attestation.sig").write_bytes(b"evil-bytes")
            state, post, notes = self.updater._ensure_signature_bundle_live(
                live, pre, [fallback])
            self.assertEqual(state, "preserved_partial")
            self.assertTrue(any("unrestorable" in n for n in notes))
            self.assertNotIn("owner-attestation.sig", post)

    @unittest.skipUnless(os.name == "posix", "legacy swap rehearsal is POSIX-only")
    def test_apply_update_preserves_signature_and_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            live = tmp / "live"
            (live / "app" / "scripts").mkdir(parents=True)
            (live / "VERSION.json").write_text('{"version": "11.15.0"}')
            stub = ("def check_kit(root):\n"
                    "    from pathlib import Path as P\n"
                    "    return (0, ['KIT_OK']) if (P(str(root)) / 'VERSION.json').is_file() else (1, ['x'])\n")
            (live / "app" / "scripts" / "kit_version.py").write_text(stub)
            _, blobs = self._bundle_kit(live)
            staged = tmp / "staged"
            (staged / "app" / "scripts").mkdir(parents=True)
            (staged / "VERSION.json").write_text('{"version": "11.23.0"}')
            (staged / "app" / "scripts" / "kit_version.py").write_text(stub)
            runtime = tmp / "runtime"
            runtime.mkdir()
            ok, reason, backup = self.updater.apply_update(
                live, runtime, staged, "11.23.0")
            self.assertTrue(ok, reason)
            self.assertIn("signature=preserved", reason)
            for name, blob in blobs.items():
                self.assertEqual(
                    (live / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE" / name).read_bytes(),
                    blob)
                self.assertEqual(
                    (backup / "KHATTRI-BLIND-OUTPUT" / "SAFE-UPLOAD-TO-DRIVE" / name).read_bytes(),
                    blob)
            receipt = json.loads((runtime / "SIGNATURE-PRESERVED.json").read_text())
            self.assertEqual(receipt["schema"], "KHATTRI_SIGNATURE_PRESERVED_V1")
            self.assertEqual(receipt["state"], "preserved")
            self.assertEqual(receipt["event"], "auto_update")
            self.assertEqual(receipt["network_calls"], 0)
            self.assertEqual(receipt["uploads_performed"], 0)
            self.assertFalse(receipt["publish_authorized"])
            blob_text = json.dumps(receipt)
            self.assertNotIn("PRIVATE KEY", blob_text)
            for blob in blobs.values():
                self.assertNotIn(blob.decode(), blob_text)

    def test_archive_keeps_two_moves_rest_never_deletes(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            for stamp in ("20260101T000000Z", "20260201T000000Z",
                          "20260301T000000Z", "20260401T000000Z"):
                d = runtime / f"backup-{stamp}"
                d.mkdir()
                (d / "VERSION.json").write_text('{"version": "11.1.0"}')
            receipt = self.updater.archive_old_backups(runtime)
            live = sorted(p.name for p in runtime.iterdir() if p.is_dir())
            self.assertEqual(live, ["archive", "backup-20260301T000000Z",
                                    "backup-20260401T000000Z"])
            archived = sorted(p.name for p in (runtime / "archive").iterdir())
            self.assertEqual(archived, ["backup-20260101T000000Z",
                                        "backup-20260201T000000Z"])
            self.assertTrue((runtime / "archive" / archived[0] / "VERSION.json").is_file())
            self.assertEqual(receipt["schema"], "KHATTRI_ARCHIVE_OLD_VERSIONS_V1")
            self.assertEqual(receipt["deleted"], [])
            self.assertEqual(sorted(receipt["archived"]), archived)
            on_disk = json.loads((runtime / "ARCHIVE-OLD-VERSIONS.json").read_text())
            self.assertEqual(on_disk["archived"], receipt["archived"])

    def test_archive_ignores_failed_parks_and_strays(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime / "failed-11.15.0-xyz").mkdir()
            (runtime / "notes.txt").write_text("owner note")
            receipt = self.updater.archive_old_backups(runtime)
            self.assertEqual(receipt["archived"], [])
            self.assertTrue((runtime / "failed-11.15.0-xyz").is_dir())
            self.assertTrue((runtime / "notes.txt").is_file())
            self.assertFalse((runtime / "archive").exists())

    def test_archive_never_touches_live_kit_or_runtime_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime / "backup-20260101T000000Z").mkdir()
            hb = runtime / "heartbeat.json"
            hb.write_text('{"ok": true}')
            self.updater.archive_old_backups(runtime, keep=1)
            self.assertTrue(hb.is_file())
            self.assertEqual(hb.read_text(), '{"ok": true}')

    def test_updater_still_zero_network_strings(self):
        src = (SCRIPTS / "auto_updater.py").read_text(encoding="utf-8")
        for banned in ("urllib", "requests.", "http.client", "socket.", "urlopen"):
            self.assertNotIn(banned, src)


class V1123CloudVsLaptopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nightly = load_kit_module("nightly_status.py")

    def _write(self, runtime, name, doc):
        p = runtime / name
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def _stamp(self, age_s):
        from datetime import datetime, timezone, timedelta
        return (datetime.now(timezone.utc) - timedelta(seconds=age_s)).isoformat()

    def test_empty_runtime_reports_unknown_never_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kit = tmp / "kit"
            runtime = tmp / "runtime"
            kit.mkdir()
            runtime.mkdir()
            status = self.nightly.build_status(kit, runtime)
            field = status["cloud_vs_laptop_24x7"]
            self.assertEqual(field["verdict"], "laptop_unknown_cloud_unknown")
            self.assertEqual(field["cloud_mirror"]["report_state"], "missing")
            self.assertEqual(field["private_cloud_pool"]["report_state"], "missing")
            self.assertEqual(field["scheduler"]["jobs_seen"], [])
            self.assertEqual(status["network_calls"], 0)

    def test_live_laptop_mirrored_cloud_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kit = tmp / "kit"
            runtime = tmp / "runtime"
            kit.mkdir()
            runtime.mkdir()
            self._write(runtime, "heartbeat.json", {
                "updated_at_utc": self._stamp(30), "cycle": 9, "ok": True})
            self._write(runtime, ".mirror-status.json", {
                "last_pass_utc": self._stamp(60), "copied": 3,
                "unchanged": 9, "absent": 0, "failed": 0,
                "firewall_blocked": 0, "secrets_copied": 0})
            self._write(runtime, "storage-pool.json", {
                "generated_utc": self._stamp(60),
                "drives": [{"device": "C:"}, {"device": "D:"}],
                "freest_pool_drive": "D:", "cold_target": "D:\\KHATTRI-COLD",
                "retention": {"compressed": 2, "deduped": 1},
                "routing": {"moved": 1}})
            self._write(runtime, "scheduler-status.json", {
                "tick_utc": self._stamp(10),
                "jobs": {n: {} for n in ("integrity", "thermal", "suite",
                                         "backup", "stage1", "e4d", "storage")}})
            field = self.nightly.build_status(kit, runtime)["cloud_vs_laptop_24x7"]
            self.assertEqual(field["verdict"], "laptop_live_cloud_mirrored")
            self.assertEqual(field["private_cloud_pool"]["drives_seen"], 2)
            self.assertEqual(field["private_cloud_pool"]["freest_pool_drive"], "D:")
            self.assertEqual(field["scheduler"]["jobs_seen"],
                             ["backup", "e4d", "integrity", "stage1",
                              "storage", "suite", "thermal"])

    def test_stale_worker_behind_fresh_sidecars_is_exact(self):
        # The live 2026-11-21 truth: worker frozen, sidecars fresh.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kit = tmp / "kit"
            runtime = tmp / "runtime"
            kit.mkdir()
            runtime.mkdir()
            self._write(runtime, "heartbeat.json", {
                "updated_at_utc": self._stamp(3600), "cycle": 5, "ok": True})
            self._write(runtime, ".mirror-status.json", {
                "last_pass_utc": self._stamp(60), "copied": 1,
                "unchanged": 10, "absent": 2, "failed": 0,
                "firewall_blocked": 0, "secrets_copied": 0})
            self._write(runtime, "scheduler-status.json", {
                "tick_utc": self._stamp(60),
                "jobs": {n: {} for n in ("backup", "integrity",
                                         "suite", "thermal")}})
            field = self.nightly.build_status(kit, runtime)["cloud_vs_laptop_24x7"]
            self.assertEqual(field["verdict"], "laptop_stale_cloud_mirrored")
            self.assertEqual(field["scheduler"]["jobs_seen"],
                             ["backup", "integrity", "suite", "thermal"])
            self.assertEqual(field["private_cloud_pool"]["report_state"], "missing")

    def test_pool_is_informational_never_in_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            fresh_hb = {"updated_at_utc": self._stamp(20)}
            (runtime / "heartbeat.json").write_text(json.dumps(fresh_hb))
            (runtime / ".mirror-status.json").write_text(json.dumps(
                {"last_pass_utc": self._stamp(30)}))
            a = self.nightly.cloud_vs_laptop_24x7(
                runtime, liveness="fresh", heartbeat_age_s=20)["verdict"]
            (runtime / "storage-pool.json").write_text(json.dumps(
                {"generated_utc": self._stamp(10), "drives": [],
                 "mode": "capacity_only", "state": "capacity_unavailable"}))
            b = self.nightly.cloud_vs_laptop_24x7(runtime, liveness="fresh", heartbeat_age_s=20)
            self.assertEqual((a, b["verdict"]), ("laptop_live_cloud_mirrored",) * 2)
            pool = b["private_cloud_pool"]
            self.assertEqual(pool["report_state"], "ok")
            self.assertEqual(pool["mode"], "capacity_only")
            self.assertEqual(pool["capacity_state"], "capacity_unavailable")

    def test_future_heartbeat_and_mirror_timestamps_are_not_fresh(self):
        from datetime import datetime, timezone, timedelta
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kit = tmp / "kit"
            runtime = tmp / "runtime"
            kit.mkdir()
            runtime.mkdir()
            future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            self._write(runtime, "heartbeat.json", {
                "updated_at_utc": future, "cycle": 9, "ok": True})
            self._write(runtime, ".mirror-status.json", {"last_pass_utc": future})
            field = self.nightly.build_status(kit, runtime)["cloud_vs_laptop_24x7"]
            self.assertEqual(field["laptop"]["liveness"], "unknown")
            self.assertEqual(field["cloud_mirror"]["report_state"], "ok")
            self.assertIsNone(field["cloud_mirror"]["last_pass_age_seconds"])
            self.assertEqual(field["verdict"], "laptop_unknown_cloud_unknown")

    def test_garbage_inputs_never_crash_never_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp)
            (runtime / "heartbeat.json").write_text("not json{{{")
            (runtime / ".mirror-status.json").write_text("[1,2]")
            (runtime / "storage-pool.json").write_text(json.dumps({"drives": "x"}))
            (runtime / "scheduler-status.json").write_text(json.dumps({"jobs": [1]}))
            field = self.nightly.cloud_vs_laptop_24x7(
                runtime, liveness="unknown", heartbeat_age_s=None)
            self.assertEqual(field["verdict"], "laptop_unknown_cloud_unknown")
            self.assertIn(field["cloud_mirror"]["report_state"],
                          ("missing", "unreadable", "ok"))

    def test_no_wipe_or_network_in_nightly(self):
        src = (SCRIPTS / "nightly_status.py").read_text(encoding="utf-8")
        for banned in ("urllib", "requests.", "http.client", "socket.",
                       "urlopen", "shutil.rmtree", "os.remove", "unlink()"):
            self.assertNotIn(banned, src)


class V1123FutureTimestampTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.health = load_kit_module("health_doctor.py", tag="future_health")
        cls.alert = load_kit_module("alert_hook.py", tag="future_alert")

    def test_health_doctor_does_not_call_future_heartbeat_healthy(self):
        with tempfile.TemporaryDirectory(prefix="t1123-future-") as tmp:
            runtime = Path(tmp)
            future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
            (runtime / "heartbeat.json").write_text(
                json.dumps({"updated_at_utc": future, "cycle": 1}), encoding="utf-8")
            self.assertEqual(self.health._check_liveness(runtime), {
                "state": "attention", "detail": "heartbeat_timestamp_in_future"})

    def test_alert_hook_marks_future_heartbeat_critical(self):
        with tempfile.TemporaryDirectory(prefix="t1123-future-") as tmp:
            report = self.alert.evaluate_alerts(
                Path(tmp), -1.0, {}, False, False, False, False)
            first = report["alerts"][0]
            self.assertEqual(first["reason"], "heartbeat_timestamp_in_future")
            self.assertEqual(first["severity"], "critical")


class V1123DispatchTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="kit-dispatch-fixture-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        self.kit = self.root / "kit"
        self.runtime = self.kit / "runtime"
        self.runtime.mkdir(parents=True)
        self.vault = self.root / "synthetic-private-vault"
        self.vault.mkdir()
        self.dispatch_pin = None
        self.executor = load_kit_module("legal_uploader_executor.py")
        self.hook = load_kit_module("legal_uploader_hook.py")
        self.verifier = load_kit_module("ch1_launch_schedule_gate.py")
        self.schedule = self.kit / "app/config/ch1-youtube-launch-schedule.json"
        self.schedule.parent.mkdir(parents=True, exist_ok=True)
        plan = json.loads((KIT_SOURCE / "app/config/ch1-youtube-launch-schedule.json").read_bytes())
        self.slots = [row["slot_id"] for row in plan["slots"][:2]]
        self.scope = "OFFLINE-ONLY"
        now = datetime.now(timezone.utc)
        self.effective = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.expiry = (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.maximum = 2
        self.assets = {}
        for row in plan["slots"][:2]:
            slot = row["slot_id"]
            video, thumb = self.root / f"{slot}.mp4", self.root / f"{slot}.png"
            video.write_text(f"synthetic video {slot}", encoding="ascii")
            thumb.write_text(f"synthetic thumbnail {slot}", encoding="ascii")
            row["sha256"] = hashlib.sha256(video.read_bytes()).hexdigest()
            row["v3_thumbnail"]["sha256"] = hashlib.sha256(thumb.read_bytes()).hexdigest()
            self.assets[slot] = video, thumb, row
        self.schedule.write_text(json.dumps(plan), encoding="utf-8")
        self.schedule_sha = hashlib.sha256(self.schedule.read_bytes()).hexdigest()
        self.legacy = self.runtime / self.executor.UPLOADS_LEDGER_NAME

    def execute(self, slot=None, runtime=None):
        slot = slot or self.slots[0]
        video, thumb, _ = self.assets[slot]
        return self.executor.execute_upload(
            self.kit, runtime or self.runtime, slot_id=slot, consent_path=self.root / "fixture.json",
            consent_signature_path=self.root / "fixture.sig", asset_path=video, thumbnail_path=thumb,
            schedule_path=self.schedule, vault_path=self.vault,
        )

    @contextmanager
    def fake_provider(self, *, stream=None, on_binding=None, real_gate=False):
        if self.dispatch_pin is None:
            self.dispatch_pin = bind_dispatch_fixture(self.vault, self.runtime)

        def gate(*_args, slot_id, **_kwargs):
            _, _, row = self.assets[slot_id]
            return {"upload_authorized": True, "slot_id": slot_id, "schedule_sha256": self.schedule_sha,
                    "signed_channel_id": self.verifier.CH1_CONSENT_CHANNEL_ID,
                    "authorization_id": self.scope, "max_uploads": self.maximum,
                    "not_before_utc": self.effective, "expires_at_utc": self.expiry,
                    "asset_sha256": row["sha256"], "thumbnail_sha256": row["v3_thumbnail"]["sha256"]}
        executor = self.executor
        with (mock.patch.object(executor, "engine_guard"),
              mock.patch.object(executor, "_load_hook", return_value=self.hook),
              mock.patch.object(self.hook, "_load_signed_consent_gate", return_value=self.verifier),
              mock.patch.object(self.hook, "build_hook_report", side_effect=self.hook.build_hook_report if real_gate else gate),
              mock.patch.object(executor, "load_vault_session", return_value={}) as vault,
              mock.patch.object(executor, "exchange_refresh_token", return_value="synthetic-token"),
              mock.patch.object(executor, "_verify_oauth_channel", side_effect=on_binding) as binding,
              mock.patch.object(executor, "_youtube_open", side_effect=AssertionError("unexpected transport")) as transport,
              mock.patch.object(executor, "start_resumable_session", return_value="fake-location") as start,
              mock.patch.object(executor, "stream_video", side_effect=stream,
                                return_value={"video_id": "fixtureID01", "status": {"privacyStatus": "private"}}),
              mock.patch.object(executor, "set_thumbnail", return_value=True)):
            yield vault, binding, start
        transport.assert_not_called()

    @contextmanager
    def cross_routes(self, *, lose=False, on_binding=None, separate_slots=False):
        import main as repository

        instant = datetime(2026, 11, 27, 15, 1, tzinfo=timezone.utc)
        self.effective, self.expiry = "2026-11-27T14:30:00Z", "2026-11-27T16:30:00Z"
        slot = "S04_NEW"
        schedule = json.loads(self.schedule.read_bytes())
        row = next(item for item in schedule["slots"] if item["slot_id"] == slot)
        asset, thumb, source = self.assets[self.slots[0]]
        row["sha256"], row["v3_thumbnail"]["sha256"] = source["sha256"], source["v3_thumbnail"]["sha256"]
        self.assets[slot] = (asset, thumb, row)
        raw = json.dumps(schedule).encode("utf-8")
        self.schedule.write_bytes(raw)
        self.schedule_sha = hashlib.sha256(raw).hexdigest()
        checkout = self.root / "root-worktree"
        root_schedule = checkout / repository.CH1_LAUNCH_SCHEDULE_REL
        root_schedule.parent.mkdir(parents=True)
        root_schedule.write_bytes(raw)
        preflight = {"upload_authorized": True, "slot_id": slot, "authorization_id": self.scope,
                     "max_uploads": self.maximum, "signed_channel_id": self.verifier.CH1_CONSENT_CHANNEL_ID,
                     "asset_sha256": row["sha256"], "thumbnail_sha256": row["v3_thumbnail"]["sha256"],
                     "consent_not_before_utc": self.effective, "consent_expires_at_utc": self.expiry}

        def lost(*_args):
            raise OSError("synthetic response disappeared after handoff")

        with ExitStack() as stack:
            stack.enter_context(mock.patch.dict(os.environ, {"KHATTRI_ENGINE_ALLOW": "YES_I_AM_THE_OWNER", "GITHUB_ACTIONS": "false"}))
            stack.enter_context(mock.patch.object(repository.sys, "stdin", mock.Mock(isatty=lambda: True)))
            stack.enter_context(mock.patch.object(repository, "_dispatch_now", return_value=instant))
            stack.enter_context(mock.patch.object(repository, "build_upload_execution_gate", return_value=preflight))
            root_vault = stack.enter_context(mock.patch.object(repository, "load_oauth_session", return_value={}))
            stack.enter_context(mock.patch.object(repository, "exchange_refresh_token", return_value={"access_token": "synthetic"}))
            stack.enter_context(mock.patch.object(repository, "_verify_oauth_channel", side_effect=on_binding))
            transport = stack.enter_context(mock.patch.object(repository, "_youtube_open", side_effect=AssertionError("unexpected transport")))
            root_start = stack.enter_context(mock.patch.object(repository, "_start_resumable_session", return_value="fake-location"))
            stack.enter_context(mock.patch.object(repository, "_stream_video", side_effect=lost if lose else None,
                                                  return_value={"video_id": "fixtureRT01", "status": {"privacyStatus": "private"}}))
            stack.enter_context(mock.patch.object(repository, "_set_thumbnail", return_value=True))
            stack.enter_context(mock.patch.object(self.executor, "_now", return_value=instant))
            kit_vault, _, kit_start = stack.enter_context(self.fake_provider(stream=lost if lose else None, on_binding=on_binding))

            def root_run(**options):
                params = dict(vault=self.vault, slot_id=slot, asset_path=asset, thumbnail_path=thumb,
                              consent_path=self.root / "fixture.json", consent_signature_path=self.root / "fixture.sig")
                return repository.execute_ch1_upload(checkout, **(params | options))

            kit_slot = self.slots[1] if separate_slots else slot
            yield slot, {
                "root": (root_run, root_vault, root_start, repository.UploadRefused, self.vault, "ch1-dispatch-"),
                "kit": (lambda: self.execute(kit_slot), kit_vault, kit_start, self.executor.UploadRefused, self.runtime, "legal-upload-"),
            }
            transport.assert_not_called()

    def assert_cross_route_handoff(self, first, *, lost):
        with self.cross_routes(lose=lost) as (slot, routes):
            run, vault, start, refuse, folder, prefix = routes[first]
            if lost:
                with self.assertRaisesRegex(refuse, "(?i)reconciliation"):
                    run()
            else:
                self.assertTrue(run()["ok"])
            intent = folder / f"{prefix}{slot}.intent.json"
            result = folder / f"{prefix}{slot}.result.json"
            saved = intent.read_bytes()
            receipt = None if lost else result.read_bytes()
            peer_run, peer_vault, peer_start, peer_refuse, peer_folder, peer_prefix = routes["root" if first == "kit" else "kit"]
            with self.assertRaisesRegex(peer_refuse, "cross_route_slot_requires_reconciliation"):
                peer_run()
            peer_vault.assert_not_called()
            peer_start.assert_not_called()
            self.assertFalse((peer_folder / f"{peer_prefix}{slot}.intent.json").exists())
            self.assertEqual(intent.read_bytes(), saved)
            if lost:
                self.assertFalse(result.exists())
            else:
                self.assertEqual(result.read_bytes(), receipt)
            vault.assert_called_once()
            start.assert_called_once()

    def test_root_then_kit_holds_completed_slot(self):
        self.assert_cross_route_handoff("root", lost=False)

    def test_kit_then_root_holds_completed_slot(self):
        self.assert_cross_route_handoff("kit", lost=False)

    def test_root_then_kit_preserves_pending_slot(self):
        self.assert_cross_route_handoff("root", lost=True)

    def test_kit_then_root_preserves_pending_slot(self):
        self.assert_cross_route_handoff("kit", lost=True)

    def assert_missing_cross_route_claim_holds(self, first):
        with self.cross_routes(lose=True) as (slot, routes):
            run, _, start, refuse, folder, prefix = routes[first]
            with self.assertRaisesRegex(refuse, "(?i)reconciliation"):
                run()
            claim = folder / f"{prefix}{slot}.intent.json"
            raw = claim.read_bytes()
            parked = self.root / "synthetic-recovered-intent.json"
            claim.rename(parked)  # Simulate a missing file; leave the shared lock in place.
            other = "kit" if first == "root" else "root"
            peer_run, peer_vault, peer_start, peer_refuse, _, _ = routes[other]
            with self.assertRaisesRegex(peer_refuse, "cross_route_history_unverified"):
                peer_run()
            peer_vault.assert_not_called()
            peer_start.assert_not_called()
            self.assertFalse(claim.exists())
            self.assertEqual(parked.read_bytes(), raw)
            parked.rename(claim)
            with self.assertRaisesRegex(peer_refuse, "cross_route_slot_requires_reconciliation"):
                peer_run()
            start.assert_called_once()
            peer_start.assert_not_called()

    def test_kit_cannot_replay_after_a_root_intent_goes_missing(self):
        self.assert_missing_cross_route_claim_holds("root")

    def test_root_cannot_replay_after_a_kit_intent_goes_missing(self):
        self.assert_missing_cross_route_claim_holds("kit")

    def test_cross_route_concurrency_uses_one_reservation(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        rendezvous = Barrier(2, timeout=8)
        with (self.cross_routes(on_binding=lambda *_: rendezvous.wait()) as (_, routes), ThreadPoolExecutor(2) as pool):
            def attempt(route):
                run, _, _, refuse, _, _ = route
                try:
                    return run()["ok"]
                except refuse as exc:
                    self.assertIn(str(exc), {"cross_route_reservation_unverified_or_busy",
                                              "cross_route_slot_requires_reconciliation", "cross_route_binding_changed"})
                    return False
            jobs = [pool.submit(attempt, route) for route in routes.values()]
            self.assertEqual(sum(job.result(timeout=12) for job in jobs), 1)
            self.assertEqual(sum(route[2].call_count for route in routes.values()), 1)
            self.assertEqual(sum(route[1].call_count for route in routes.values()), 2)

    def test_two_distinct_slots_share_the_last_upload_under_contention(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        self.maximum = 1
        rendezvous = Barrier(2, timeout=8)
        with (self.cross_routes(separate_slots=True, on_binding=lambda *_: rendezvous.wait()) as (slot, routes),
              ThreadPoolExecutor(2) as pool):
            self.assertNotEqual(slot, self.slots[1])

            def attempt(lane):
                run, _, _, refuse, _, _ = routes[lane]
                try:
                    return run()["ok"] is True
                except refuse as exc:
                    self.assertIn(str(exc), {"cross_route_reservation_unverified_or_busy",
                                              "cross_route_quota_unavailable", "cross_route_binding_changed"})
                    return False

            jobs = {lane: pool.submit(attempt, lane) for lane in routes}
            outcomes = {lane: job.result(timeout=12) for lane, job in jobs.items()}
            self.assertEqual(sum(outcomes.values()), 1)
            loser = next(lane for lane, ok in outcomes.items() if not ok)
            run, vault, start, refuse, folder, prefix = routes[loser]
            with self.assertRaisesRegex(refuse, "cross_route_quota_unavailable"):
                run()
            self.assertEqual(sum(route[2].call_count for route in routes.values()), 1)
            self.assertEqual(sum(route[1].call_count for route in routes.values()), 2)
            self.assertFalse(list(folder.glob(f"{prefix}*.intent.json")))
            vault.assert_called_once()
            start.assert_not_called()

    def test_edited_kit_grant_cannot_refund_a_witnessed_claim(self):
        self.maximum = 1
        with self.cross_routes(lose=True, separate_slots=True) as (_, routes):
            run, _, start, refuse, folder, prefix = routes["kit"]
            with self.assertRaisesRegex(refuse, "dispatch_provider_reconciliation_required"):
                run()
            intent = folder / f"{prefix}{self.slots[1]}.intent.json"
            saved = intent.read_bytes()
            rewritten = saved.replace(hashlib.sha256(self.scope.encode()).hexdigest().encode(), b"f" * 64)
            self.assertNotEqual(rewritten, saved)
            intent.write_bytes(rewritten)
            peer_run, vault, peer_start, peer_refuse, _, _ = routes["root"]
            with self.assertRaisesRegex(peer_refuse, "cross_route_history_unverified"):
                peer_run()
            self.assertEqual(intent.read_bytes(), rewritten)
            vault.assert_not_called()
            start.assert_called_once()
            peer_start.assert_not_called()

    def test_torn_witness_blocks_dispatch_without_rewriting_either_record(self):
        with self.cross_routes(separate_slots=True) as (_, routes):
            run, _, start, refuse, folder, prefix = routes["kit"]
            lock = self.runtime / self.verifier.CROSS_DISPATCH_LOCK
            seal = lock.read_bytes()
            write = os.write

            def short_witness(fd, data):
                return write(fd, data[:-1] if data.startswith(b"kit ") else data)

            with (mock.patch.object(os, "write", side_effect=short_witness),
                  self.assertRaisesRegex(refuse, "cross_route_witness_not_verified")):
                run()
            intent = folder / f"{prefix}{self.slots[1]}.intent.json"
            saved, torn = intent.read_bytes(), lock.read_bytes()
            self.assertEqual(torn, seal + f"kit {self.slots[1]} {hashlib.sha256(saved).hexdigest()}".encode())
            peer_run, vault, peer_start, peer_refuse, _, _ = routes["root"]
            with self.assertRaisesRegex(peer_refuse, "cross_route_history_unverified"):
                peer_run()
            self.assertEqual((intent.read_bytes(), lock.read_bytes()), (saved, torn))
            vault.assert_not_called()
            start.assert_not_called()
            peer_start.assert_not_called()

    def test_cross_route_missing_binding_or_copied_vault_holds_before_token_exchange(self):
        with self.cross_routes() as (_, routes):
            copied = self.root / "copied-vault"
            copied.mkdir()
            copied_pin = copied.with_name("copied-vault.ch1-dispatch-binding.json")
            shutil.copy2(self.dispatch_pin, copied_pin)
            root_run, _, _, root_refuse, _, _ = routes["root"]
            with self.assertRaisesRegex(root_refuse, "cross_route_binding_unverified"):
                root_run(vault=copied)
            # Even a different descriptor with the right inode cannot claim an
            # already-bound runtime simply by referencing its existing lock.
            doc = json.loads(copied_pin.read_bytes())
            info = copied.lstat()
            doc["vault_id"] = [info.st_dev, info.st_ino]
            copied_pin.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaisesRegex(root_refuse, "cross_route_binding_unverified"):
                root_run(vault=copied)
            self.dispatch_pin.rename(self.dispatch_pin.with_suffix(".parked"))
            for run, vault, start, refuse, _, _ in routes.values():
                with self.assertRaisesRegex(refuse, "cross_route_binding_unverified"):
                    run()
                vault.assert_not_called()
                start.assert_not_called()
            self.assertFalse(list(copied.iterdir()))

    def test_legacy_kit_quota_is_not_fresh_on_root(self):
        self.maximum = 1
        raw = json.dumps({"slot_id": self.slots[1], "authorization_id": self.scope, "video_id": "legacyVID01",
                          "privacy": "private", "uploaded_utc": "2020-01-02T15:00:00+00:00"}).encode() + b"\r\n"
        self.legacy.write_bytes(raw)
        with self.cross_routes() as (_, routes):
            run, vault, start, refuse, _, _ = routes["root"]
            with self.assertRaisesRegex(refuse, "cross_route_quota_unavailable"):
                run()
            parked = self.legacy.rename(self.root / "staged-kit-ledger")
            with self.assertRaisesRegex(refuse, "cross_route_history_unverified"):
                run()
            parked.rename(self.legacy)
            vault.assert_not_called()
            start.assert_not_called()
        self.assertEqual(self.legacy.read_bytes(), raw)

    def test_legacy_root_quota_is_not_fresh_on_kit(self):
        self.maximum = 1
        from main import STOCK_LEDGER_FILENAME
        ledger = self.vault / STOCK_LEDGER_FILENAME
        raw = json.dumps({"schema": "khattri-ch1-stock-ledger-v1", "uploads": {self.slots[1]: {
            "video_id": "legacyVID01", "recorded_at_utc": "2020-01-02T15:00:00Z"}}}).encode()
        ledger.write_bytes(raw)
        with self.cross_routes() as (_, routes):
            run, vault, start, refuse, _, _ = routes["kit"]
            with self.assertRaisesRegex(refuse, "cross_route_quota_unavailable"):
                run()
            parked = ledger.rename(self.root / "staged-root-ledger")
            with self.assertRaisesRegex(refuse, "cross_route_history_unverified"):
                run()
            parked.rename(ledger)
            vault.assert_not_called()
            start.assert_not_called()
        self.assertEqual(ledger.read_bytes(), raw)

    def test_cross_route_halts_cover_the_other_surface(self):
        with self.cross_routes() as (_, routes):
            original_lock = (self.runtime / self.verifier.CROSS_DISPATCH_LOCK).read_bytes()
            for lane, folder in (("root", self.runtime), ("kit", self.vault)):
                run, vault, start, refuse, _, _ = routes[lane]
                for name in ("STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
                             "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json",
                             "RESTART-FOR-UPDATE.flag"):
                    with self.subTest(lane=lane, marker=name):
                        marker = folder / name
                        marker.mkdir()  # Existence, not file type or contents, is the stop.
                        try:
                            with self.assertRaisesRegex(refuse, "cross_route_halt_active"):
                                run()
                            vault.assert_not_called()
                            start.assert_not_called()
                            self.assertTrue(marker.is_dir())
                        finally:
                            marker.rmdir()  # Synthetic fixture only.
            self.assertEqual((self.runtime / self.verifier.CROSS_DISPATCH_LOCK).read_bytes(), original_lock)

    def test_kit_stop_markers_hold_before_loading_the_hook(self):
        with mock.patch.object(self.executor, "_load_hook", side_effect=AssertionError("stop before hook")):
            for folder in (self.kit, self.kit / "app", self.runtime):
                for name in ("STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
                             "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json",
                             "RESTART-FOR-UPDATE.flag"):
                    with self.subTest(folder=folder.name, marker=name):
                        marker = folder / name
                        marker.write_bytes(b"hard stop")
                        try:
                            with self.assertRaisesRegex(self.executor.UploadRefused, "owner_(pause|security_halt)_active"):
                                self.execute()
                            self.assertEqual(marker.read_bytes(), b"hard stop")
                        finally:
                            marker.unlink()  # Synthetic fixture only.

    def assert_stop_at_lock_exit_prevents_first_write(self, lane):
        from scripts import ch1_launch_schedule_gate as root_verifier

        verifier = root_verifier if lane == "root" else self.verifier
        real_lock = verifier.CrossDispatchBinding.lock
        marker = (self.runtime if lane == "root" else self.vault) / "STOP"

        @contextmanager
        def lock_then_stop(binding):
            with real_lock(binding) as reservation:
                yield reservation
            marker.write_bytes(b"stop crossed lock release")

        with (self.cross_routes() as (slot, routes),
              mock.patch.object(verifier.CrossDispatchBinding, "lock", lock_then_stop)):
            run, _, start, refuse, folder, prefix = routes[lane]
            with self.assertRaisesRegex(refuse, "(?i)reconciliation"):
                run()
            start.assert_not_called()
            self.assertEqual(marker.read_bytes(), b"stop crossed lock release")
            intent = folder / f"{prefix}{slot}.intent.json"
            lock = self.runtime / verifier.CROSS_DISPATCH_LOCK
            saved, sealed = intent.read_bytes(), lock.read_bytes()
            self.assertIn(f"{lane} {slot} {hashlib.sha256(saved).hexdigest()}\n".encode(), sealed)
            self.assertFalse((folder / f"{prefix}{slot}.result.json").exists())
            marker.unlink()  # Fixture only. Removing a stop does not refund the claim.
            peer_run, peer_vault, peer_start, peer_refuse, _, _ = routes["root" if lane == "kit" else "kit"]
            with self.assertRaisesRegex(peer_refuse, "cross_route_slot_requires_reconciliation"):
                peer_run()
            peer_vault.assert_not_called()
            peer_start.assert_not_called()
            self.assertEqual((intent.read_bytes(), lock.read_bytes()), (saved, sealed))

    def test_root_stop_at_lock_exit_prevents_first_write(self):
        self.assert_stop_at_lock_exit_prevents_first_write("root")

    def test_kit_stop_at_lock_exit_prevents_first_write(self):
        self.assert_stop_at_lock_exit_prevents_first_write("kit")

    def assert_peer_stop_after_session_prevents_stream(self, lane):
        import main as repository

        with self.cross_routes() as (slot, routes):
            run, _, start, refuse, folder, prefix = routes[lane]
            marker = (self.runtime if lane == "root" else self.vault) / "STOP"

            def halt(*_args):
                marker.touch()
                return "fake-location"

            start.side_effect = halt
            with self.assertRaisesRegex(refuse, "(?i)reconciliation"):
                run()
            stream = repository._stream_video if lane == "root" else self.executor.stream_video
            stream.assert_not_called()
            start.assert_called_once()
            self.assertTrue(marker.is_file())
            intent = folder / f"{prefix}{slot}.intent.json"
            lock = self.runtime / self.verifier.CROSS_DISPATCH_LOCK
            self.assertIn(f"{lane} {slot} {hashlib.sha256(intent.read_bytes()).hexdigest()}\n".encode(), lock.read_bytes())
            self.assertFalse((folder / f"{prefix}{slot}.result.json").exists())

    def test_root_rechecks_peer_stop_before_stream(self):
        self.assert_peer_stop_after_session_prevents_stream("root")

    def test_kit_rechecks_peer_stop_before_stream(self):
        self.assert_peer_stop_after_session_prevents_stream("kit")

    def test_lost_response_leaves_a_claim_and_never_sends_again_on_restart(self):
        intent = self.runtime / f"legal-upload-{self.slots[0]}.intent.json"
        handoff_records = []

        def lose(*_args):
            handoff_records.append(intent.read_bytes() if intent.exists() else b"")
            raise self.executor.UploadRefused("fixture_lost_provider_response")

        with self.fake_provider(stream=lose) as (vault, binding, start):
            for _ in range(2):
                with self.assertRaises(self.executor.UploadRefused):
                    self.execute()
            start.assert_called_once()
            binding.assert_called_once()
            vault.assert_called_once()
        raw = intent.read_bytes()
        self.assertEqual(handoff_records, [raw])
        signed = json.loads(raw)
        self.assertEqual(signed["slot_id"], self.slots[0])
        self.assertEqual(signed["channel_id"], self.verifier.CH1_CONSENT_CHANNEL_ID)
        self.assertEqual(signed["asset_sha256"], self.assets[self.slots[0]][2]["sha256"])
        self.assertNotIn(b"synthetic-token", raw)
        self.assertFalse(self.legacy.exists())

    def test_torn_or_ambiguous_legacy_history_holds_before_provider(self):
        for raw in (b"", b'{"slot_id":"S01_A"', b'{"slot_id":"S02_B","slot\\u005fid":"S01_A"}\n'):
            with self.subTest(raw=raw), self.fake_provider() as (vault, binding, start):
                self.legacy.write_bytes(raw)
                with self.assertRaisesRegex(self.executor.UploadRefused, "uploads_ledger_unverified"):
                    self.execute()
                vault.assert_not_called()
                binding.assert_not_called()
                start.assert_not_called()
                self.assertEqual(self.legacy.read_bytes(), raw)

    def test_a_new_scope_does_not_make_the_same_completed_slot_available(self):
        prior = json.dumps({"authorization_id": "OLDER-SCOPE", "slot_id": self.slots[1],
                            "video_id": "legacyVID01", "privacy": "private", "uploaded_utc": "2020-01-02T15:00:00+00:00"}).encode() + b"\r\n"
        self.legacy.write_bytes(prior)
        path = self.runtime / f"legal-upload-{self.slots[0]}.result.json"
        with self.fake_provider() as (vault, _, start):
            self.assertTrue(self.execute()["ok"])
            self.scope = "NEW-VALID-SCOPE"
            with self.assertRaisesRegex(self.executor.UploadRefused, "dispatch_slot_already_uploaded"):
                self.execute()
            start.assert_called_once()
            vault.assert_called_once()
        self.assertEqual(self.legacy.read_bytes(), prior)
        self.assertEqual(json.loads(path.read_bytes())["video_id"], "fixtureID01")

    def test_override_runtime_does_not_get_a_fresh_upload_history(self):
        alternate = self.root / "unbound-runtime"
        alternate.mkdir()
        with self.fake_provider() as (vault, _, start):
            with self.assertRaisesRegex(self.executor.UploadRefused, "dispatch_runtime_unverified"):
                self.execute(runtime=alternate)
        self.assertEqual(list(alternate.iterdir()), [])
        vault.assert_not_called()
        start.assert_not_called()

    def test_torn_intent_or_orphan_result_is_not_absent_history(self):
        raw = b'{"partial":'
        with self.fake_provider() as (vault, _, start):
            for suffix in ("intent", "result"):
                path = self.runtime / f"legal-upload-{self.slots[0]}.{suffix}.json"
                path.write_bytes(raw)
                with self.assertRaisesRegex(self.executor.DispatchUnverified, "dispatch_history_requires_reconciliation"):
                    self.execute()
                self.assertEqual(path.read_bytes(), raw)
                path.unlink()  # Only the disposable test fixture.
        start.assert_not_called()
        vault.assert_not_called()

    def test_expiry_during_account_readback_cannot_create_a_claim(self):
        deadline = self.hook._parse_utc(self.expiry)
        with mock.patch.object(self.executor, "_now", return_value=deadline - timedelta(seconds=1)) as clock:
            def expire(*_args):
                clock.return_value = deadline

            with self.fake_provider(on_binding=expire) as (_, binding, start):
                with self.assertRaisesRegex(self.executor.UploadRefused, "dispatch_consent_expired_or_unverified"):
                    self.execute()
        self.assertEqual({p.name for p in self.runtime.iterdir()}, {self.verifier.CROSS_DISPATCH_LOCK})
        binding.assert_called_once()
        start.assert_not_called()

    def test_clock_before_signed_effective_time_after_readback_cannot_claim(self):
        effective = self.hook._parse_utc(self.effective)
        with mock.patch.object(self.executor, "_now", return_value=effective) as clock:
            def rewind(*_args):
                clock.return_value = effective - timedelta(seconds=1)

            with self.fake_provider(on_binding=rewind) as (_, binding, start):
                with self.assertRaisesRegex(self.executor.UploadRefused, "dispatch_consent_not_yet_effective"):
                    self.execute()
        self.assertEqual({p.name for p in self.runtime.iterdir()}, {self.verifier.CROSS_DISPATCH_LOCK})
        binding.assert_called_once()
        start.assert_not_called()

    def test_schedule_or_asset_change_during_readback_holds_before_claim(self):
        asset = self.assets[self.slots[0]][0]
        for path, reason in ((self.schedule, "dispatch_schedule_changed"), (asset, "dispatch_assets_changed")):
            with self.subTest(path=path.name):
                raw = path.read_bytes()
                with self.fake_provider(on_binding=lambda *_: path.write_bytes(raw + b"\n")) as (_, binding, start):
                    with self.assertRaisesRegex(self.executor.UploadRefused, reason):
                        self.execute()
                path.write_bytes(raw)
                binding.assert_called_once()
                start.assert_not_called()
        self.assertEqual({p.name for p in self.runtime.iterdir()}, {self.verifier.CROSS_DISPATCH_LOCK})

    def test_partial_flush_blocks_provider_and_replay_preserves_intent(self):
        intent = self.runtime / f"legal-upload-{self.slots[0]}.intent.json"
        with self.fake_provider() as (vault, _, start):
            with mock.patch.object(self.executor.os, "fsync", side_effect=OSError("fixture sync failure")):
                with self.assertRaisesRegex(self.executor.UploadRefused, "dispatch_reservation_unverified_or_busy"):
                    self.execute()
            raw = intent.read_bytes()
            with self.assertRaises(self.executor.DispatchUnverified):
                self.execute()
        start.assert_not_called()
        vault.assert_called_once()
        self.assertEqual(intent.read_bytes(), raw)

    def test_lock_readback_cannot_accept_a_different_file_after_reservation(self):
        lock = self.runtime / self.verifier.CROSS_DISPATCH_LOCK
        other = self.root / "unexpected-lock"
        other.touch()
        real_lstat = Path.lstat
        writer = self.executor._write_record
        moved = False

        def write(*args):
            nonlocal moved
            result = writer(*args)
            moved = True
            return result

        def fake_lstat(path):
            return real_lstat(other if moved and path == lock else path)

        with (self.fake_provider() as (_, _, start),
              mock.patch.object(self.executor, "_write_record", side_effect=write),
              mock.patch.object(Path, "lstat", fake_lstat)):
            with self.assertRaisesRegex(self.executor.UploadRefused, "cross_route_binding_changed"):
                self.execute()
        self.assertTrue((self.runtime / f"legal-upload-{self.slots[0]}.intent.json").is_file())
        start.assert_not_called()

    def test_halt_after_claim_flush_stops_provider_without_cleaning_claim(self):
        intent = self.runtime / f"legal-upload-{self.slots[0]}.intent.json"
        writer = self.executor._write_record

        def request_stop(*args):
            result = writer(*args)
            (self.runtime / "ROLLBACK-REQUESTED.flag").mkdir()
            return result

        with (self.fake_provider() as (_, _, start),
              mock.patch.object(self.executor, "_write_record", side_effect=request_stop)):
            with self.assertRaisesRegex(self.executor.UploadRefused, "owner_security_halt_active"):
                self.execute()
        start.assert_not_called()
        self.assertTrue(intent.is_file())
        self.assertTrue((self.runtime / "ROLLBACK-REQUESTED.flag").is_dir())

    def test_known_video_without_persisted_completion_does_not_allow_retry(self):
        writer = self.executor._write_record

        def bad_result(path, record):
            if path.name.endswith(".result.json"):
                raise OSError("fixture result failure")
            return writer(path, record)

        with self.fake_provider() as (vault, _, start):
            with mock.patch.object(self.executor, "_write_record", side_effect=bad_result):
                with self.assertRaisesRegex(self.executor.DispatchUnverified, "dispatch_result_unverified"):
                    self.execute()
            self.executor.set_thumbnail.assert_not_called()
            with self.assertRaisesRegex(self.executor.DispatchUnverified, "dispatch_history_requires_reconciliation"):
                self.execute()
        vault.assert_called_once()
        start.assert_called_once()

    def test_thumbnail_failure_cannot_restart_a_completed_upload(self):
        path = self.runtime / f"legal-upload-{self.slots[0]}.result.json"
        with self.fake_provider() as (_, __, start):
            def fail_thumbnail(*_args):
                self.assertEqual(json.loads(path.read_bytes())["video_id"], "fixtureID01")
                raise self.executor.UploadRefused("fixture_thumbnail_failure")

            self.executor.set_thumbnail.side_effect = fail_thumbnail
            report = self.execute()
            self.assertTrue(report["ok"])
            self.assertFalse(report["thumbnail_set"])
            with self.assertRaisesRegex(self.executor.UploadRefused, "dispatch_slot_already_uploaded"):
                self.execute()
        start.assert_called_once()

    def test_ambiguous_slot_does_not_hold_a_different_slot_with_available_quota(self):
        def lost(*_args):
            raise self.executor.UploadRefused("fixture_missing_response")

        with self.fake_provider(stream=lost) as (_, __, first):
            with self.assertRaises(self.executor.DispatchUnverified):
                self.execute()
        first.assert_called_once()
        with self.fake_provider() as (_, __, second):
            self.assertTrue(self.execute(self.slots[1])["ok"])
        second.assert_called_once()

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL required for synthetic Ed25519 binding")
    def test_dispatch_binds_to_the_real_hook_and_synthetic_signed_bytes(self):
        slot = self.slots[0]
        _, _, row = self.assets[slot]
        key, proof, sig = (self.root / name for name in ("fixture.pem", "fixture.json", "fixture.sig"))
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                       check=True, capture_output=True, timeout=10)
        trusted_fixture = subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER"],
                                         check=True, capture_output=True, timeout=10).stdout
        proof.write_text(json.dumps({
            "authorization_id": self.scope, "owner_id": "FIXTURE-ONLY",
            "channel_id": self.verifier.CH1_CONSENT_CHANNEL_ID, "slot_ids": [slot], "max_uploads": self.maximum,
            "not_before_utc": (datetime.now(timezone.utc) - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "expires_at_utc": self.expiry, "per_slot_sha256": {slot: row["sha256"]},
            "per_slot_thumbnail_sha256": {slot: row["v3_thumbnail"]["sha256"]},
            "trading_finance_access": False, "delete_authorized": False,
            "wipe_authorized": False, "cross_pillar_assets": False,
        }), encoding="utf-8")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin", "-in", str(proof), "-out", str(sig)],
                       check=True, capture_output=True, timeout=10)
        vault = self.vault
        (vault / self.hook.OAUTH_TOKEN_FILENAME).write_text(json.dumps({
            "client_id": "fixture", "client_secret": "fixture", "refresh_token": "fixture",
            "scope": sorted(self.hook.YT_ALLOWED_SCOPES),
        }), encoding="utf-8")
        with (self.fake_provider(real_gate=True) as (_, __, start),
              mock.patch.object(self.verifier, "TRUSTED_OWNER_ED25519_SPKI", trusted_fixture)):
            self.assertTrue(self.execute()["ok"])
        start.assert_called_once()
        attempt = json.loads((self.runtime / f"legal-upload-{slot}.intent.json").read_bytes())
        self.assertEqual(attempt["asset_sha256"], row["sha256"])
        self.assertEqual(attempt["thumbnail_sha256"], row["v3_thumbnail"]["sha256"])

    def test_cli_never_uses_a_receipt_file_as_the_latest_status_output(self):
        slot = self.slots[0]
        path = self.runtime / f"legal-upload-{slot}.intent.json"
        raw = b"preserve original intent"
        path.write_bytes(raw)
        args = ["--kit-root", str(self.kit), "--slot", slot, "--vault", str(self.root / "unused-vault"),
                "--consent", str(self.root / "unused.json"), "--consent-signature", str(self.root / "unused.sig"),
                "--asset", str(self.assets[slot][0]), "--thumbnail", str(self.assets[slot][1]), "--out", str(path)]
        with mock.patch.object(self.executor, "execute_upload") as execute:
            self.assertEqual(self.executor.main(args), 3)
        execute.assert_not_called()
        self.assertEqual(path.read_bytes(), raw)

    def test_overlapping_different_slots_cannot_spend_the_same_quota(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        self.maximum = 1
        same_preflight = Barrier(2, timeout=8)

        def run(slot):
            try:
                return self.execute(slot)["ok"]
            except self.executor.UploadRefused:
                return False

        with (self.fake_provider(on_binding=lambda *_: same_preflight.wait()) as (_, binding, start),
              ThreadPoolExecutor(2) as pool):
            work = [pool.submit(run, slot) for slot in self.slots]
            self.assertEqual(sum(task.result(timeout=10) for task in work), 1)
        self.assertEqual(binding.call_count, 2)
        start.assert_called_once()


class V1123KeepaliveTests(unittest.TestCase):
    def test_packaged_ch1_consent_gate_matches_pinned_repository_gate(self):
        packaged = KIT_SOURCE / "app/scripts/ch1_launch_schedule_gate.py"
        repository = REPO_ROOT / "scripts/ch1_launch_schedule_gate.py"
        self.assertEqual(packaged.read_bytes(), repository.read_bytes())
        self.assertIn("TRUSTED_OWNER_ED25519_SPKI", packaged.read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL required for a real Ed25519 check")
    def test_packaged_hook_checks_signature_without_requiring_a_caller_key(self):
        with tempfile.TemporaryDirectory() as scratch:
            tmp = Path(scratch)
            consent, signature = tmp / "test-consent.json", tmp / "test-consent.sig"
            key, key_copy = tmp / "test-private.pem", tmp / "test-public.pem"
            # Disposable test key, never actual account or device material.
            subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                           check=True, capture_output=True, timeout=10)
            subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(key_copy)],
                           check=True, capture_output=True, timeout=10)
            consent.write_text("{}", encoding="utf-8")
            subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                            "-in", str(consent), "-out", str(signature)],
                           check=True, capture_output=True, timeout=10)
            command = [sys.executable, "-I", "-B", str(SCRIPTS / "legal_uploader_hook.py"),
                       "--kit-root", str(KIT_SOURCE), "--slot", "S01_A", "--consent", str(consent),
                       "--consent-signature", str(signature)]
            for extra, expected in (
                ([], "ed25519_signature_mismatch"),
                (["--owner-pubkey", str(key_copy)], "owner_pubkey_does_not_match_approved_key"),
            ):
                with self.subTest(expected=expected):
                    out = tmp / (expected + ".json")
                    proc = subprocess.run([*command, *extra, "--out", str(out)],
                                          capture_output=True, text=True, timeout=15, check=False)
                    self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
                    report = json.loads(out.read_text(encoding="utf-8"))
                    self.assertIn(expected, report["consent"]["failures"])
                    self.assertFalse(report["consent"]["owner_verified"])
                    self.assertFalse(report["upload_authorized"])
                    self.assertFalse(report["upload_executed"])

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL required for a real Ed25519 check")
    def test_packaged_hook_rejects_off_target_signed_scope_before_vault(self):
        verifier = load_kit_module("ch1_launch_schedule_gate.py")
        hook = load_kit_module("legal_uploader_hook.py")
        schedule_path = KIT_SOURCE / "app/config/ch1-youtube-launch-schedule.json"
        schedule = json.loads(schedule_path.read_text(encoding="utf-8"))
        slot = schedule["slots"][0]
        sid = slot["slot_id"]
        now = datetime.now(timezone.utc).replace(microsecond=0)
        with tempfile.TemporaryDirectory() as scratch:
            tmp = Path(scratch)
            key, sig, consent = (tmp / name for name in ("test-key.pem", "test.sig", "test.json"))
            subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                           check=True, capture_output=True, timeout=10)
            fixture_pub = subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-outform", "DER"],
                                         check=True, capture_output=True, timeout=10).stdout
            doc = {
                "authorization_id": "QA-SCOPE", "owner_id": "QA-ONLY", "channel_id": "UC" + "x" * 22,
                "slot_ids": [sid], "max_uploads": 1,
                "not_before_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "expires_at_utc": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "per_slot_sha256": {sid: slot["sha256"]},
                "per_slot_thumbnail_sha256": {sid: slot["v3_thumbnail"]["sha256"]},
                "trading_finance_access": False, "delete_authorized": False,
                "wipe_authorized": False, "cross_pillar_assets": False,
            }
            consent.write_text(json.dumps(doc), encoding="utf-8")
            subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                            "-in", str(consent), "-out", str(sig)], check=True, capture_output=True, timeout=10)
            with mock.patch.object(verifier, "TRUSTED_OWNER_ED25519_SPKI", fixture_pub), \
                 mock.patch.object(hook, "_load_signed_consent_gate", return_value=verifier), \
                 mock.patch.object(hook, "probe_vault") as vault:
                report = hook.build_hook_report(
                    KIT_SOURCE, slot_id=sid, consent_path=consent, consent_signature_path=sig,
                    asset_path=None, thumbnail_path=None, schedule_path=schedule_path, vault_path=tmp / "unused-vault",
                )
            vault.assert_not_called()
            self.assertTrue(report["consent"]["owner_verified"])
            self.assertIn("consent_channel_id_does_not_match_ch1_target", report["failures"])
            self.assertFalse(report["upload_authorized"])

    def test_packaged_executor_requires_same_account_before_resumable_session(self):
        executor = load_kit_module("legal_uploader_executor.py")
        hook = load_kit_module("legal_uploader_hook.py")
        verifier = load_kit_module("ch1_launch_schedule_gate.py")
        target = verifier.CH1_CONSENT_CHANNEL_ID
        schedule = KIT_SOURCE / "app/config/ch1-youtube-launch-schedule.json"
        raw = schedule.read_bytes()
        row = json.loads(raw)["slots"][0]
        sid = row["slot_id"]
        gate = {"upload_authorized": True, "slot_id": sid, "signed_channel_id": target,
                "authorization_id": "QA-ONLY", "max_uploads": 1,
                "not_before_utc": (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "expires_at_utc": (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "schedule_sha256": hashlib.sha256(raw).hexdigest(), "asset_sha256": row["sha256"],
                "thumbnail_sha256": row["v3_thumbnail"]["sha256"]}
        with tempfile.TemporaryDirectory() as scratch:
            tmp = Path(scratch).resolve()
            kit, runtime = tmp / "kit", tmp / "kit/runtime"
            vault = tmp / "unused-vault"
            bind_dispatch_fixture(vault, runtime)
            asset, thumbnail = tmp / "example.mp4", tmp / "thumb.png"
            asset.write_bytes(b"synthetic asset")
            thumbnail.write_bytes(b"synthetic thumbnail")
            for provider_id, reason in (("UC" + "x" * 22, "oauth_channel_readback_target_mismatch"),
                                        (target, "dispatch_provider_reconciliation_required")):
                with self.subTest(provider_matches=provider_id == target):
                    token = mock.MagicMock()
                    token.__enter__.return_value.read.return_value = json.dumps({
                        "access_token": "fixture-access", "scope": " ".join(hook.YT_ALLOWED_SCOPES),
                    }).encode()
                    binding = mock.MagicMock()
                    binding.__enter__.return_value.status = 200
                    binding.__enter__.return_value.read.return_value = json.dumps({
                        "items": [{"id": provider_id}],
                    }).encode()
                    with mock.patch.object(executor, "engine_guard"), \
                         mock.patch.object(executor, "_load_hook", return_value=hook), \
                         mock.patch.object(hook, "build_hook_report", return_value=gate), \
                         mock.patch.object(executor, "load_vault_session", return_value={
                             "client_id": "fixture", "client_secret": "fixture", "refresh_token": "fixture",
                         }), \
                         mock.patch.object(executor, "_youtube_open", side_effect=[token, binding]) as http, \
                         mock.patch.object(executor, "start_resumable_session", side_effect=
                                           executor.UploadRefused("fixture_stops_before_write")) as first_write:
                        with self.assertRaisesRegex(executor.UploadRefused, reason):
                            executor.execute_upload(kit, runtime, slot_id=sid, consent_path=tmp / "fixture.json",
                                                    consent_signature_path=tmp / "fixture.sig", asset_path=asset,
                                                    thumbnail_path=thumbnail, schedule_path=schedule,
                                                    vault_path=vault)
                    self.assertEqual([c.args[0].method for c in http.call_args_list], ["POST", "GET"])
                    self.assertEqual(http.call_args.args[0].full_url, executor.YOUTUBE_CHANNEL_READBACK_URL)
                    self.assertEqual(http.call_args.args[0].get_header("Authorization"), "Bearer fixture-access")
                    intent = runtime / f"legal-upload-{sid}.intent.json"
                    if provider_id == target:
                        first_write.assert_called_once()
                        self.assertEqual(first_write.call_args.args[0], "fixture-access")
                        self.assertTrue(intent.is_file())
                    else:
                        first_write.assert_not_called()
                        self.assertFalse(intent.exists())
            self.assertFalse((runtime / executor.UPLOADS_LEDGER_NAME).exists())

    def _read_cmd(self, name):
        raw = (KIT_SOURCE / name).read_bytes()
        return raw, raw.decode("utf-8")

    def test_keepalive_enters_same_foreground_owner_as_manual_start(self):
        for name in ("10-KEEPALIVE.cmd", "1-START-LIVE-24X7-CORE-V11.cmd"):
            _, text = self._read_cmd(name)
            commands = [line for line in text.splitlines() if line.startswith("python ")]
            self.assertEqual(commands, [r'python -I -B "%~dp0app\scripts\core_supervisor.py" --watch'])

    def test_keepalive_never_kills_or_deletes(self):
        _, text = self._read_cmd("10-KEEPALIVE.cmd")
        low = text.lower()
        for banned in ("taskkill", " wmic ", "shutdown", "powershell",
                       "format ", "wipe", "/delete", "schtasks"):
            self.assertNotIn(banned, low)
        for line in low.splitlines():
            first = line.strip().split(" ")[0].rstrip(":")
            self.assertNotIn(first, ("del", "erase", "rmdir", "rd", "move", "ren"))

    def test_keepalive_never_rewrites_pinned_launcher_or_uses_heartbeat_for_takeover(self):
        _, text = self._read_cmd("10-KEEPALIVE.cmd")
        for unused in ("keepalive.log", "netstat", "STALE_HB", "replace(", "start \"", ">"):
            self.assertNotIn(unused, text)

    def test_install_delegates_without_starting_tasks(self):
        _, text = self._read_cmd("3-INSTALL-WINDOWS-AUTOSTART.cmd")
        self.assertIn('core_supervisor.py" --autostart-only', text)
        self.assertNotIn(' /Run', text)

    def test_remove_deletes_both_tasks(self):
        _, text = self._read_cmd("4-REMOVE-WINDOWS-AUTOSTART.cmd")
        self.assertIn('schtasks /Delete /TN "KhattriSovereignCoreV11" /F', text)
        self.assertIn('schtasks /Delete /TN "KhattriSovereignCoreV11-KeepAlive" /F', text)
        self.assertNotIn("/Create", text)

    def test_app_files_include_keepalive_and_pinned_consent_gate(self):
        kit_version = load_kit_module("kit_version.py")
        self.assertEqual(len(kit_version.APP_FILES), 47)
        self.assertIn("10-KEEPALIVE.cmd", kit_version.APP_FILES)
        self.assertIn("app/scripts/ch1_launch_schedule_gate.py", kit_version.APP_FILES)

    # Pin reviewed kit observers, local checks, prep and process ownership changes.
    # Exact source regression pins only: not release or approval hashes.
    _REVIEWED_DRIFT = {
        "app/scripts/ch1_launch_schedule_gate.py": "259a52cb843fe08bf37ff450aa6bf73eae1391df7d2c50fed27c79e667b61a92",
        "app/scripts/legal_uploader_executor.py": "4f1fb1394657c6bb1f61b7face0c129cba024847e0ca58e4d2c1b56b54f706d4",
        "app/scripts/storage_pool.py": "33a026fc0e5a457e84902ee2db60d2e21789380ed630353440200d863c815d29",
        "app/scripts/thermal_guard.py": "1338114641b4384127071a2fd068ed554d512141b55e6218a6afa4d76c2f3a7a",
        "app/scripts/laptop_runtime_mirror.py": "7848442f39286e22bc525d7d118264d8ea3ac59a1167d5721fd4aad101b251aa",
        "app/scripts/stage1_suite.py": "87bc51420508cc7729ce3c88afbcc372438298fce1f19b54b9a4c1df3ced6c6b",
        "app/scripts/sovereign_scheduler.py": "3ae067d731e0e691b9559f296cc8b2f0572d17998170f216b1c5c11ae21cabbf",
        "app/scripts/e4d_probe.py": "0707bf266069c8d3a0e457fe427c54a62049c938f519fdc9596a2cc935e46217",
        "app/scripts/auto_updater.py": "61b985cd4d6e5c2a6c6679fbef84bcfd787ce16028d032fbb57629bc9c29099b",
        "app/scripts/nightly_status.py": "e518ab1604299672b33624a7a4c2929d87f21c41b61bf409c82713692dcb6d14",
        "app/scripts/boot_preflight.py": "ce473c3255e62b202f67df98fd630349dfff2f13263b8613507e79a6eb215d81",
        "app/scripts/core_supervisor.py": "f997cdae1b6ce23b1ff9488f2436e4ef83d531cefb800d884324ba5e3bae16e0",
        "app/scripts/health_doctor.py": "6b1b37b926e571a1f066dd30a69149deffbaa3fc00970f35a108ece0412ebde0",
        "app/scripts/alert_hook.py": "3bbdf82b670545ae786f1303f2df6bbd281e7f520bede23d07b28dfde0b54cee",
        "app/scripts/backup_verify.py": "3728ddb76164694e9befa71e28e4682cef0d02cba4808da610788b2c0a4548a5",
        "app/scripts/kit_version.py": "7722e9c01bbe57d071bc51f6a9ebd231bb9327421d0c2d2893a96762f245effa",
        "app/scripts/system_suite.py": "5ee44035a0cf1bb3e32e9817919dc957fb753b725a95029ff1ba75aa5d643980",
        "app/scripts/integrity_guard.py": "b0125b3fdb157a448b61e29796ef529c8b0c44d5f602be7517dd5c5cb5e74607",
    }

    def test_current_kit_scripts_match_reviewed_pins(self):
        # Current bytes can be verified offline even when history is absent.
        for rel, digest in self._REVIEWED_DRIFT.items():
            with self.subTest(path=rel):
                self.assertEqual(hashlib.sha256((KIT_SOURCE / rel).read_bytes()).hexdigest(), digest)

    def test_scripts_match_v1121_baseline_or_explicitly_pinned_drift(self):
        # v11.22 is not a current-tree path. Use the immutable v11.21 source commit.
        # Intentional differences are explicit: later owner commits, E4D import
        # repair, future-dated evidence rejection, and the V1 single-file status link.
        import subprocess
        baseline = "75e9b8aaeea3b0383ab1bb6c78d870cc0b79ef37"
        available = subprocess.run(["git", "cat-file", "-e", f"{baseline}^{{commit}}"],
                                   capture_output=True, cwd=REPO_ROOT, timeout=30)
        if available.returncode != 0:
            self.skipTest("immutable v11.21 baseline commit is not present in this checkout")
        reviewed_drift = self._REVIEWED_DRIFT
        for rel in ("app/scripts/sovereign_scheduler.py",
                    "app/scripts/laptop_runtime_mirror.py",
                    "app/scripts/storage_pool.py",
                    "app/scripts/nightly_status.py",
                    "app/scripts/auto_updater.py",
                    "app/scripts/stage1_suite.py",
                    "app/scripts/thermal_guard.py",
                    "app/scripts/e4d_probe.py",
                    "app/scripts/boot_preflight.py",
                    "app/scripts/health_doctor.py",
                    "app/scripts/alert_hook.py"):
            proc = subprocess.run(
                ["git", "show", f"{baseline}:kit-source-v11.21/{rel}"],
                capture_output=True, cwd=REPO_ROOT, timeout=30)
            current = (KIT_SOURCE / rel).read_bytes()
            if rel in reviewed_drift:
                self.assertEqual(hashlib.sha256(current).hexdigest(), reviewed_drift[rel], rel)
                if proc.returncode == 0:
                    self.assertNotEqual(current, proc.stdout, rel)
                # Some reviewed files were introduced after v11.21 and have no
                # historical blob; the exact current bytes remain pinned above.
            else:
                self.assertEqual(proc.returncode, 0, rel)
                self.assertEqual(current, proc.stdout, rel)


def make_supervised_kit(base, now, ages, version="11.23.0"):
    """Fake kit + proof files.

    ages maps sidecar title -> seconds-ago (fresh/stale), None (missing) or
    "garbage" (unparseable timestamp). Titles absent from ages get no proof.
    """
    kit = Path(base) / "kit"
    (kit / "runtime").mkdir(parents=True)
    (kit / "app" / "scripts").mkdir(parents=True)
    (kit / "VERSION.json").write_text(json.dumps({"version": version}))
    (kit / "app" / "scripts" / "kit_version.py").write_text("# checker\n")
    for _title, rel, _tail in W.SIDECAR_TABLE:
        dest = kit / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("# sidecar\n")
    ledger = kit / "runtime" / "khattri_v11_ledger.jsonl"
    ledger.write_text("{}\n")
    proofs = {t: (p, k) for t, p, k, _s, _c in W.SUPERVISE_TABLE}
    for title, age in ages.items():
        proof_name, proof_key = proofs[title]
        if age is None:
            continue
        if age == "garbage":
            (kit / "runtime" / proof_name).write_text(
                json.dumps({proof_key: "not-a-timestamp"}))
        elif age == "future":
            ts = (now + timedelta(seconds=3600)).isoformat()
            (kit / "runtime" / proof_name).write_text(json.dumps({proof_key: ts}))
        else:
            ts = (now - timedelta(seconds=age)).isoformat()
            (kit / "runtime" / proof_name).write_text(json.dumps({proof_key: ts}))
    return kit, ledger


class V1123SupervisorTests(unittest.TestCase):
    NOW = datetime(2026, 11, 21, 14, 0, tzinfo=timezone.utc)
    FRESH = {"KHATTRI-DRIVE-MIRROR": 30, "KHATTRI-NIGHTLY-STATUS": 30,
             "KHATTRI-SCHEDULER": 60, "KHATTRI-AUTO-UPDATER": 120}

    def _read(self, ledger, **kwargs):
        return W.supervise_sidecars(ledger, _now=self.NOW, **{"_platform": "nt", **kwargs})

    def test_proof_health_is_not_process_ownership(self):
        for age, expected in ((300, "fresh"), (301, "stale"), (None, "missing"),
                              ("garbage", "invalid"), ("future", "invalid")):
            with self.subTest(age=age), tempfile.TemporaryDirectory() as tmp:
                _kit, ledger = make_supervised_kit(tmp, self.NOW,
                                                dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": age}))
                sentinel = ledger.with_name(".supervisor-state.json")
                sentinel.write_bytes(b"old local history")
                with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
                    receipt = self._read(ledger)
                row = receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]
                self.assertEqual((row["proof"], row["action"]), (expected, "none"))
                self.assertEqual(receipt["state"], "green" if expected == "fresh" else "degraded")
                self.assertEqual(receipt["respawns_total"], 0)
                self.assertNotIn("KHATTRI-KEEP-AWAKE", receipt["sidecars"])
                run.assert_not_called()
                popen.assert_not_called()
                self.assertEqual(sentinel.read_bytes(), b"old local history")

    def test_bridge_retry_receipt_is_not_cloud_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            _kit, ledger = make_supervised_kit(tmp, self.NOW, self.FRESH)
            ledger.with_name(".mirror-status.json").write_text(json.dumps({
                "schema": "KHATTRI_V1_BRIDGE_WATCH_V1", "watcher_utc": self.NOW.isoformat(),
                "state": "v1_home_missing", "local_handoff_utc": None, "provider_delivery_verified": False,
            }))
            proof = self._read(ledger)["sidecars"]["KHATTRI-DRIVE-MIRROR"]
            self.assertEqual(proof["proof"], "fresh")
            nightly = load_kit_module("nightly_status.py")
            status = nightly.cloud_vs_laptop_24x7(ledger.parent, liveness="fresh", heartbeat_age_s=0)
            self.assertIsNone(status["cloud_mirror"]["last_pass_utc"])
            self.assertIn("cloud_unknown", status["verdict"])

    def test_boot_grace_and_halts_are_observations_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit, ledger = make_supervised_kit(tmp, self.NOW, self.FRESH)
            boot = self.NOW - timedelta(seconds=10)
            self.assertEqual(self._read(ledger, boot_utc=boot)["state"], "boot_grace")
            for name, folder in (("STOP", "app"), ("PAUSE.flag", "app"),
                                 ("SECURITY-HALT.flag", "runtime"), ("ROLLBACK-REQUESTED.flag", "runtime")):
                flag = kit / folder / name
                flag.write_text("do not clear")
                receipt = self._read(ledger, boot_utc=boot)
                self.assertEqual(receipt["state"], "halted")
                self.assertEqual(receipt["respawns_total"], 0)
                self.assertEqual(flag.read_text(), "do not clear")
                flag.unlink()
            self.assertEqual(self._read(ledger, _platform="posix")["state"], "skipped_non_windows")
            self.assertEqual(self._read(Path(tmp) / "not-a-kit" / "ledger")["state"], "skipped_not_a_kit_layout")

    def test_worker_overlay_targets_are_explicit(self):
        from tools import build_laptop_kit
        self.assertEqual(build_laptop_kit.WORKER_REPO_REL, Path("deployment/ch1_ch2_worker/worker.py"))
        self.assertEqual(set(build_laptop_kit.WORKER_KIT_TARGETS), {
            Path("app/deployment/ch1_ch2_worker/worker.py"), Path("app/scripts/laptop_24x7_worker.py"),
        })


class V1123TradingPaperTests(unittest.TestCase):
    CANNED = {
        "mode": "paper",
        "updated_utc": "2026-11-21T14:00:00+00:00",
        "positions": 3,
        "paper_pnl": 12.5,
        "flat": True,
        "note": None,
        "api_key": "SECRET-123",
        "auth_token": "SECRET-456",
        "private_seed": "SECRET-789",
        "summary": {"nested": "dropped"},
        "orders": [1, 2],
        "long_field": "x" * 500,
    }

    @classmethod
    def setUpClass(cls):
        cls.nightly = load_kit_module("nightly_status.py")

    def _canned_file(self, tmp, doc=None):
        p = Path(tmp) / "trading-status.json"
        p.write_text(json.dumps(doc if doc is not None else self.CANNED),
                     encoding="utf-8")
        return p

    def test_worker_missing_file_not_reported(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            quote = W.read_trading_paper_status(
                _path=str(Path(tmp) / "nope.json"))
            self.assertEqual(quote["state"], "not_reported")
            self.assertFalse(quote["reported"])
            self.assertIsNone(quote["mode"])
            self.assertEqual(quote["fields"], {})
            # Default G:\ path is absent off-Windows: also not_reported.
            self.assertEqual(W.read_trading_paper_status()["state"],
                             "not_reported")

    def test_worker_invalid_inputs_report_invalid(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("{oops", encoding="utf-8")
            self.assertEqual(
                W.read_trading_paper_status(_path=str(bad))["state"],
                "report_invalid")
            lst = Path(tmp) / "list.json"
            lst.write_text("[1,2]", encoding="utf-8")
            self.assertEqual(
                W.read_trading_paper_status(_path=str(lst))["state"],
                "report_invalid")
            # A directory at the path means "no status file here".
            self.assertEqual(
                W.read_trading_paper_status(_path=str(Path(tmp)))["state"],
                "not_reported")

    def test_worker_reported_redacted(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            quote = W.read_trading_paper_status(
                _path=str(self._canned_file(tmp)))
            self.assertEqual(quote["state"], "reported")
            self.assertTrue(quote["reported"])
            self.assertEqual(quote["mode"], "paper")
            self.assertTrue(quote["paper_only"])
            fields = quote["fields"]
            for leaked in ("api_key", "auth_token", "private_seed",
                           "summary", "orders"):
                self.assertNotIn(leaked, fields)
            blob = json.dumps(quote)
            self.assertNotIn("SECRET", blob)
            self.assertEqual(fields["positions"], 3)
            self.assertEqual(fields["paper_pnl"], 12.5)
            self.assertTrue(fields["flat"])
            self.assertIsNone(fields["note"])
            self.assertEqual(len(fields["long_field"]), 128)

    def test_worker_non_paper_mode_not_green(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            doc = dict(self.CANNED, mode="live")
            quote = W.read_trading_paper_status(
                _path=str(self._canned_file(tmp, doc)))
            self.assertEqual(quote["state"], "reported")
            self.assertEqual(quote["mode"], "live")
            self.assertFalse(quote["paper_only"])

    def test_worker_field_cap_24(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            doc = {f"f{i:02d}": i for i in range(40)}
            quote = W.read_trading_paper_status(
                _path=str(self._canned_file(tmp, doc)))
            self.assertEqual(len(quote["fields"]), 24)

    def test_worker_never_raises_symlink_oversize_garbage(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            target = self._canned_file(tmp)
            link = Path(tmp) / "link.json"
            os.symlink(target, link)
            self.assertEqual(
                W.read_trading_paper_status(_path=str(link))["state"],
                "report_invalid")
            big = Path(tmp) / "big.json"
            big.write_text('{"a": "' + "y" * 70000 + '"}', encoding="utf-8")
            self.assertEqual(
                W.read_trading_paper_status(_path=str(big))["state"],
                "report_invalid")
            for garbage in (12345, "", b"\x00"):
                quote = W.read_trading_paper_status(_path=garbage)
                self.assertIn(quote["state"], ("not_reported", "report_invalid"))

    def test_nightly_quoter_identical_contract_no_drift(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            canned = str(self._canned_file(tmp))
            self.assertEqual(
                self.nightly.read_trading_paper_status(canned),
                W.read_trading_paper_status(_path=canned))
            missing = str(Path(tmp) / "nope.json")
            self.assertEqual(
                self.nightly.read_trading_paper_status(missing),
                W.read_trading_paper_status(_path=missing))
            self.assertEqual(self.nightly.TRADING_PAPER_STATUS_PATH,
                             W.TRADING_PAPER_STATUS_PATH)

    def test_nightly_build_status_field_and_locks(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            kit = tmp / "kit"
            runtime = tmp / "runtime"
            kit.mkdir()
            runtime.mkdir()
            status = self.nightly.build_status(kit, runtime)
            self.assertEqual(status["trading_paper_status"]["state"],
                             "not_reported")
            self.assertIsNone(status["trading_paper_status"]["mode"])
            self.assertFalse(status["locks"]["trading_finance_access"])
            self.assertTrue(status["locks"]["zero_mix"])
            self.assertEqual(status["network_calls"], 0)

    def test_dashboard_card_present_and_readonly(self):
        html = W.DASHBOARD_HTML
        for token in ("trade_state", "trade_mode", "trade_updated",
                      "trade_detail", "trading_paper", "RULE 15",
                      "read-only display"):
            self.assertIn(token, html)
        for banned in ("<form", "<button", "<input", "onclick", "method=",
                       "XMLHttpRequest"):
            self.assertNotIn(banned, html)
        worker_src = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py"
                      ).read_text(encoding="utf-8")
        self.assertIn('state_ref.get("trading_paper"', worker_src)

    def test_no_trade_execution_capability(self):
        import inspect
        worker_fn = inspect.getsource(W.read_trading_paper_status)
        nightly_src = (SCRIPTS / "nightly_status.py").read_text(encoding="utf-8")
        nightly_fn = nightly_src[nightly_src.index("def read_trading_paper_status"):]
        nightly_fn = nightly_fn[:nightly_fn.index("def _ledger_tail")]
        for src in (worker_fn, nightly_fn):
            for banned in ("subprocess", "socket", "urllib", "requests",
                           "place_order", "buy(", "sell(", "exec(", "eval(",
                           "os.system", "Popen", "check_output"):
                self.assertNotIn(banned, src)
        worker_src = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py"
                      ).read_text(encoding="utf-8")
        self.assertIn('"trading_finance_access": False', worker_src)
        self.assertNotIn('"trading_finance_access": True', worker_src)


class V1123BootSafetyTests(unittest.TestCase):
    def test_retired_preflight_cannot_approve_boot_on_its_own(self):
        proc = subprocess.run([sys.executable, "-I", "-B", str(SCRIPTS / "boot_preflight.py")],
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("run_inside_existing_supervisor", proc.stdout)

    def test_owned_launch_paths_contain_no_legacy_process_kill(self):
        for path in (SCRIPTS / "boot_preflight.py", SCRIPTS / "core_supervisor.py",
                     REPO_ROOT / "deployment/ch1_ch2_worker/worker.py",
                     SCRIPTS / "laptop_24x7_worker.py", KIT_SOURCE / "app/deployment/ch1_ch2_worker/worker.py"):
            text = path.read_text(encoding="utf-8").casefold()
            for forbidden in ("taskkill", "windowtitle eq", "cmd /c start", '"pm2"'):
                self.assertNotIn(forbidden, text, path)


class V1123VoiceIdentityParityTests(unittest.TestCase):
    def test_kit_voice_contract_uses_owner_superseding_identity_not_old_voice05(self):
        kit_strict=json.loads((KIT_SOURCE / "app/config/strict-line-progression.json").read_text(encoding="utf-8"))
        root_strict=json.loads((REPO_ROOT / "config/strict-line-progression.json").read_text(encoding="utf-8"))
        kit_canon=json.loads((KIT_SOURCE / "app/config/canon-continuity-registry.json").read_text(encoding="utf-8"))
        cast=json.loads((KIT_SOURCE / "app/toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(kit_strict["ch2_preservation"]["golu_identity_voice_id"], "voice-46")
        self.assertEqual(kit_strict["ch2_preservation"]["golu_identity_voice_id"], root_strict["ch2_preservation"]["golu_identity_voice_id"])
        self.assertEqual(cast["cast"]["GOLU"]["voice_id"], "voice-46")
        golu=next(row for row in kit_canon["entries"] if row["id"] == "CANON-GOLU")
        self.assertIn("voice-46",golu["statement"])
        self.assertIn("voice-05",golu["supersession_history"][0])
        self.assertFalse(cast["cast"]["GOLU"]["exact_performance_take_locked"])
        self.assertFalse(cast["cast"]["GOLU"]["final_voice_rights_verified"])


if __name__ == "__main__":
    unittest.main()
