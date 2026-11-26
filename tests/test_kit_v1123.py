"""v11.23 laptop-kit tests: storage pool, pagefile watch, low-RAM stagger.

Plus zero-regression pins for the v11.15 sidecar epoch-restart and the
standing locks (RULE 10 no-pem, no wipe semantics, no trading hooks).
unittest-compatible (run_bounded_tests) and pytest-compatible.
"""
import sys

sys.dont_write_bytecode = True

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
        gate = {"upload_authorized": True, "signed_channel_id": target,
                "authorization_id": "QA-ONLY", "max_uploads": 1}
        schedule = KIT_SOURCE / "app/config/ch1-youtube-launch-schedule.json"
        sid = json.loads(schedule.read_text())["slots"][0]["slot_id"]
        with tempfile.TemporaryDirectory() as scratch:
            tmp = Path(scratch)
            asset = tmp / "example.mp4"
            asset.write_bytes(b"synthetic asset")
            for provider_id, reason in (("UC" + "x" * 22, "oauth_channel_readback_target_mismatch"),
                                        (target, "fixture_stops_before_write")):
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
                            executor.execute_upload(KIT_SOURCE, tmp, slot_id=sid, consent_path=tmp / "fixture.json",
                                                    consent_signature_path=tmp / "fixture.sig", asset_path=asset,
                                                    thumbnail_path=tmp / "thumb.png", schedule_path=schedule,
                                                    vault_path=tmp / "unused-vault")
                    self.assertEqual([c.args[0].method for c in http.call_args_list], ["POST", "GET"])
                    self.assertEqual(http.call_args.args[0].full_url, executor.YOUTUBE_CHANNEL_READBACK_URL)
                    self.assertEqual(http.call_args.args[0].get_header("Authorization"), "Bearer fixture-access")
                    if provider_id == target:
                        first_write.assert_called_once()
                        self.assertEqual(first_write.call_args.args[0], "fixture-access")
                    else:
                        first_write.assert_not_called()
            self.assertFalse((tmp / executor.UPLOADS_LEDGER_NAME).exists())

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
        self.assertEqual(len(kit_version.APP_FILES), 45)
        self.assertIn("10-KEEPALIVE.cmd", kit_version.APP_FILES)
        self.assertIn("app/scripts/ch1_launch_schedule_gate.py", kit_version.APP_FILES)

    def test_scripts_match_v1121_baseline_or_explicitly_pinned_drift(self):
        # v11.22 is not a current-tree path. Use the immutable v11.21 source commit.
        # Intentional differences are explicit: later owner commits, E4D import
        # repair, future-dated evidence rejection, and the V1 single-file status link.
        # Pin reviewed observer/pending-prep and process ownership changes.
        # Exact source regression pins only: not release or approval hashes.
        import subprocess
        baseline = "75e9b8aaeea3b0383ab1bb6c78d870cc0b79ef37"
        available = subprocess.run(["git", "cat-file", "-e", f"{baseline}^{{commit}}"],
                                   capture_output=True, cwd=REPO_ROOT, timeout=30)
        if available.returncode != 0:
            self.skipTest("immutable v11.21 baseline commit is not present in this checkout")
        reviewed_drift = {
            "app/scripts/storage_pool.py": "33a026fc0e5a457e84902ee2db60d2e21789380ed630353440200d863c815d29",
            "app/scripts/thermal_guard.py": "1338114641b4384127071a2fd068ed554d512141b55e6218a6afa4d76c2f3a7a",
            "app/scripts/laptop_runtime_mirror.py": "1a2fe723ce7ea5575559ae396d98ce25e6818e38a8b41b183864d2a1bfa2a118",
            "app/scripts/stage1_suite.py": "4300e41531e9f4de5916d10db3bb118649fd05b9480ef11eded28dfb90856dc1",
            "app/scripts/sovereign_scheduler.py": "0d591ba83564718a9afbbbeb1d3f3a18528debe0249fe0734dc9f5a5024571b6",
            "app/scripts/e4d_probe.py": "0707bf266069c8d3a0e457fe427c54a62049c938f519fdc9596a2cc935e46217",
            "app/scripts/auto_updater.py": "e98327bd44392df6dd5188a03ca013e0f7cc5f3d25ccd1cab1c7b51be5c5663c",
            "app/scripts/nightly_status.py": "e518ab1604299672b33624a7a4c2929d87f21c41b61bf409c82713692dcb6d14",
            "app/scripts/boot_preflight.py": "ce473c3255e62b202f67df98fd630349dfff2f13263b8613507e79a6eb215d81",
            "app/scripts/health_doctor.py": "01483c49d2380137a33d57b839503a8ff67e692272f61787789350a8ec4da67f",
            "app/scripts/alert_hook.py": "3bbdf82b670545ae786f1303f2df6bbd281e7f520bede23d07b28dfde0b54cee",
        }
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
