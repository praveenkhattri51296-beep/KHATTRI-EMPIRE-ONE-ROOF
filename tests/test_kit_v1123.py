"""v11.23 laptop-kit tests: storage pool, pagefile watch, low-RAM stagger.

Plus zero-regression pins for the v11.15 sidecar epoch-restart and the
standing locks (RULE 10 no-pem, no wipe semantics, no trading hooks).
unittest-compatible (run_bounded_tests) and pytest-compatible.
"""
import sys

sys.dont_write_bytecode = True

import gzip
import hashlib
import importlib.util
import json
import os
import re
import secrets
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

    def test_parse_wmic_logicaldisk_canned(self):
        canned = ("DeviceID=C:\r\nFreeSpace=1000000000\r\nSize=5000000000\r\n\r\n"
                  "DeviceID=G:\r\nFreeSpace=9000000000\r\nSize=10000000000\r\n\r\n"
                  "DeviceID=X:\r\nFreeSpace=1\r\nSize=0\r\n\r\n")
        rows = self.pool.parse_wmic_logicaldisk(canned)
        self.assertEqual([(r["device"], r["free_bytes"]) for r in rows],
                         [("C:", 1000000000), ("G:", 9000000000)])

    def test_pick_freest(self):
        drives = [{"device": "C:", "free_bytes": 5},
                  {"device": "G:", "free_bytes": 9},
                  {"device": "D:", "free_bytes": 9},
                  {"device": "Z:", "free_bytes": 99}]
        pick = self.pool.pick_freest(drives, "C:")
        self.assertEqual(pick["device"], "D:")  # tie G:/D: breaks by name
        self.assertIsNone(self.pool.pick_freest([{"device": "C:", "free_bytes": 5}], "C:"))
        self.assertIsNone(self.pool.pick_freest([{"device": "Z:", "free_bytes": 99}], "C:"))

    def _runtime(self, tmp):
        runtime = Path(tmp) / "runtime"
        runtime.mkdir(parents=True, exist_ok=True)
        (runtime / "khattri_v11_ledger.jsonl").write_text("{}\n")
        return runtime

    def test_compress_old_log_roundtrip(self):
        with tempfile.TemporaryDirectory(prefix="t1123-gz-") as tmp:
            runtime = self._runtime(tmp)
            body = ("the quick brown fox jumps over the lazy dog " * 200).encode()
            old = runtime / "watchdog-errors.log"
            old.write_bytes(body)
            backdate(old, 8)
            fresh = runtime / "scheduler-crash.log"
            fresh.write_bytes(b"fresh\n")
            rc = self.pool.main(["--kit-root", str(KIT_SOURCE), "--runtime", str(runtime)])
            self.assertEqual(rc, 0)
            self.assertFalse(old.exists())
            gz = runtime / "watchdog-errors.log.gz"
            self.assertTrue(gz.is_file())
            with gzip.open(gz, "rb") as fh:
                self.assertEqual(fh.read(), body)
            self.assertTrue(fresh.is_file())
            report = json.loads((runtime / "storage-pool.json").read_text())
            self.assertEqual(report["retention"]["compressed"], 1)

    def test_live_state_and_secrets_untouched(self):
        with tempfile.TemporaryDirectory(prefix="t1123-safe-") as tmp:
            runtime = self._runtime(tmp)
            victims = {
                "heartbeat.json": b'{"cycle":1}',
                "khattri_v11_ledger.jsonl": b'{"live":true}',
                "RESTART-FOR-UPDATE.flag": b"x",
                "token.local.json": b'{"x":1}',
                "owner-priv.pem": b"private",
            }
            for name, content in victims.items():
                target = runtime / name
                target.write_bytes(content)
                backdate(target, 30)
            backup = runtime / "backup-old" / "app" / "x.log"
            backup.parent.mkdir(parents=True)
            backup.write_bytes(b"old backup log")
            backdate(backup, 30)
            rc = self.pool.main(["--kit-root", str(KIT_SOURCE), "--runtime", str(runtime)])
            self.assertEqual(rc, 0)
            for name, content in victims.items():
                self.assertEqual((runtime / name).read_bytes(), content, name)
            self.assertTrue(backup.is_file())
            report = json.loads((runtime / "storage-pool.json").read_text())
            self.assertEqual(report["retention"]["compressed"], 0)
            self.assertEqual(report["retention"]["deduped"], 0)

    def test_firewall_blocked_log_skipped(self):
        with tempfile.TemporaryDirectory(prefix="t1123-fw-") as tmp:
            runtime = self._runtime(tmp)
            evil = runtime / "suspicious.log"
            evil.write_text("note key=" + secrets.token_urlsafe(30) + "\n")
            backdate(evil, 30)
            rc = self.pool.main(["--kit-root", str(KIT_SOURCE), "--runtime", str(runtime)])
            self.assertEqual(rc, 0)
            self.assertTrue(evil.is_file())
            self.assertFalse((runtime / "suspicious.log.gz").exists())
            report = json.loads((runtime / "storage-pool.json").read_text())
            reasons = report["retention"]["skip_reasons"]
            self.assertTrue(any(r.startswith("firewall_blocked") for r in reasons), reasons)

    def test_dedupe_keeps_newest(self):
        with tempfile.TemporaryDirectory(prefix="t1123-dd-") as tmp:
            runtime = self._runtime(tmp)
            body = ("plain prose log line here " * 100).encode()
            first = runtime / "a.log"
            second = runtime / "b.log"
            first.write_bytes(body)
            second.write_bytes(body)
            backdate(first, 9)
            backdate(second, 8)
            rc = self.pool.main(["--kit-root", str(KIT_SOURCE), "--runtime", str(runtime)])
            self.assertEqual(rc, 0)
            survivors = sorted(p.name for p in runtime.glob("*.gz"))
            self.assertEqual(len(survivors), 1)
            with gzip.open(runtime / survivors[0], "rb") as fh:
                self.assertEqual(fh.read(), body)
            report = json.loads((runtime / "storage-pool.json").read_text())
            self.assertEqual(report["retention"]["deduped"], 1)

    def test_routing_moves_cold_archive_with_receipt(self):
        with tempfile.TemporaryDirectory(prefix="t1123-route-") as tmp:
            runtime = self._runtime(tmp)
            archive = runtime / "ledger_archive"
            archive.mkdir()
            cold = archive / "khattri-archived-20261101-10.jsonl"
            cold.write_bytes(b'{"cold":true}\n')
            backdate(cold, 10)
            fresh = archive / "khattri-archived-20261120-10.jsonl"
            fresh.write_bytes(b'{"fresh":true}\n')
            cold_target = Path(tmp) / "colddrive" / "KHATTRI-COLD"
            rc = self.pool.main(["--kit-root", str(KIT_SOURCE), "--runtime", str(runtime),
                                 "--cold-target", str(cold_target)])
            self.assertEqual(rc, 0)
            self.assertFalse(cold.exists())
            dest = cold_target / "ledger_archive" / cold.name
            self.assertEqual(dest.read_bytes(), b'{"cold":true}\n')
            self.assertTrue(fresh.is_file())
            manifest = (runtime / "cold-route-manifest.jsonl").read_text().strip().splitlines()
            self.assertEqual(len(manifest), 1)
            receipt = json.loads(manifest[0])
            self.assertEqual(receipt["name"], cold.name)
            report = json.loads((runtime / "storage-pool.json").read_text())
            self.assertEqual(report["routing"]["moved"], 1)

    def test_routing_skips_without_cold_target(self):
        with tempfile.TemporaryDirectory(prefix="t1123-noroute-") as tmp:
            runtime = self._runtime(tmp)
            archive = runtime / "ledger_archive"
            archive.mkdir()
            cold = archive / "khattri-archived-20261101-10.jsonl"
            cold.write_bytes(b'{"cold":true}\n')
            backdate(cold, 10)
            rc = self.pool.main(["--kit-root", str(KIT_SOURCE), "--runtime", str(runtime),
                                 "--roots", str(runtime)])
            self.assertEqual(rc, 0)
            self.assertTrue(cold.is_file())
            report = json.loads((runtime / "storage-pool.json").read_text())
            self.assertEqual(report["routing"]["moved"], 0)
            self.assertIn("no_cold_target", report["routing"]["skip_reasons"])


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
    def test_sidecar_table_still_pins_1_start(self):
        text = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        rows = re.findall(r'^start "([^"]+)" /min python -I -B "([^"]+)"(.*)$', text, flags=re.M)
        self.assertEqual([r[0] for r in rows],
                         ["KHATTRI-KEEP-AWAKE", "KHATTRI-DRIVE-MIRROR",
                          "KHATTRI-NIGHTLY-STATUS", "KHATTRI-AUTO-UPDATER",
                          "KHATTRI-CORE-SUPERVISOR", "KHATTRI-SCHEDULER"])
        table_titles = {t for t, _r, _a in W.SIDECAR_TABLE}
        self.assertEqual({r[0] for r in rows} - {"KHATTRI-CORE-SUPERVISOR"},
                         table_titles)

    def test_epoch_code_carried(self):
        from tools import build_laptop_kit
        repo_worker = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        self.assertIn(b"def ensure_sidecar_epoch", repo_worker)
        self.assertEqual(build_laptop_kit.WORKER_REPO_REL,
                         Path("deployment/ch1_ch2_worker/worker.py"))
        self.assertIn(Path("app/scripts/laptop_24x7_worker.py"),
                      build_laptop_kit.WORKER_KIT_TARGETS)

    def test_start_banner_v1121_preflight_intact(self):
        raw = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("v11.26", text)
        self.assertIn("smart preflight", text)
        self.assertIn("boot_preflight.py", text)
        self.assertGreater(raw.count(b"\r\n"), 100)
        self.assertIn("SIG_CARRIED", text)
        self.assertIn("carry over", text.lower())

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
                {"generated_utc": self._stamp(90000), "drives": []}))
            b = self.nightly.cloud_vs_laptop_24x7(
                runtime, liveness="fresh", heartbeat_age_s=20)["verdict"]
            self.assertEqual((a, b), ("laptop_live_cloud_mirrored",) * 2)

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

    def test_keepalive_guards_before_launch(self):
        raw, text = self._read_cmd("10-KEEPALIVE.cmd")
        for marker in ("STOP", "PAUSE.flag", "SECURITY-HALT.flag",
                       ":8090 .*LISTENING", "1-START-LIVE-24X7-CORE-V11.cmd"):
            self.assertIn(marker, text)
        stop_at = text.index("STOP")
        halt_at = text.index("SECURITY-HALT.flag")
        port_at = text.index(":8090")
        launch_at = text.index("start \"KHATTRI-1-START\"")
        self.assertLess(stop_at, launch_at)
        self.assertLess(halt_at, launch_at)
        self.assertLess(port_at, launch_at)
        self.assertGreater(raw.count(b"\r\n"), 10)

    def test_keepalive_never_kills_or_deletes(self):
        _, text = self._read_cmd("10-KEEPALIVE.cmd")
        low = text.lower()
        for banned in ("taskkill", " wmic ", "shutdown", "powershell",
                       "format ", "wipe", "/delete", "schtasks"):
            self.assertNotIn(banned, low)
        for line in low.splitlines():
            first = line.strip().split(" ")[0].rstrip(":")
            self.assertNotIn(first, ("del", "erase", "rmdir", "rd", "move", "ren"))

    def test_keepalive_logs_launches_only(self):
        _, text = self._read_cmd("10-KEEPALIVE.cmd")
        self.assertIn("keepalive.log", text)
        self.assertEqual(text.count("keepalive.log"), 1)

    def test_install_registers_both_tasks_limited(self):
        _, text = self._read_cmd("3-INSTALL-WINDOWS-AUTOSTART.cmd")
        self.assertIn('/TN "KhattriSovereignCoreV11"', text)
        self.assertIn('/TN "KhattriSovereignCoreV11-KeepAlive"', text)
        self.assertIn("/SC ONLOGON", text)
        self.assertIn("/SC MINUTE /MO 5", text)
        self.assertEqual(text.count("/RL LIMITED"), 2)
        self.assertEqual(text.count("schtasks /Create"), 2)
        self.assertIn("10-KEEPALIVE.cmd", text)

    def test_remove_deletes_both_tasks(self):
        _, text = self._read_cmd("4-REMOVE-WINDOWS-AUTOSTART.cmd")
        self.assertIn('schtasks /Delete /TN "KhattriSovereignCoreV11" /F', text)
        self.assertIn('schtasks /Delete /TN "KhattriSovereignCoreV11-KeepAlive" /F', text)
        self.assertNotIn("/Create", text)

    def test_app_files_include_keepalive_and_pinned_consent_gate(self):
        kit_version = load_kit_module("kit_version.py")
        self.assertEqual(len(kit_version.APP_FILES), 43)
        self.assertIn("10-KEEPALIVE.cmd", kit_version.APP_FILES)
        self.assertIn("app/scripts/ch1_launch_schedule_gate.py", kit_version.APP_FILES)

    def test_scripts_match_v1121_baseline_or_explicitly_pinned_drift(self):
        # v11.22 is not a current-tree path. Use the immutable v11.21 source commit.
        # Intentional differences are explicit: later owner commits, E4D import
        # repair, future-dated evidence rejection, and the V1 single-file status link.
        # Pin the exact mirror source after the Windows observer readback and
        # provider digest changes. This is not a release or installed-kit hash.
        import subprocess
        baseline = "75e9b8aaeea3b0383ab1bb6c78d870cc0b79ef37"
        available = subprocess.run(["git", "cat-file", "-e", f"{baseline}^{{commit}}"],
                                   capture_output=True, cwd=REPO_ROOT, timeout=30)
        if available.returncode != 0:
            self.skipTest("immutable v11.21 baseline commit is not present in this checkout")
        reviewed_drift = {
            "app/scripts/laptop_runtime_mirror.py": "0cb23baec5de9620f2471648517d373d17ed752f2b8538c51e684ef96b10a970",
            "app/scripts/sovereign_scheduler.py": "01dea99e17b69c92e0788fa3039b0d06d9d879f302b7729dedc40fc3ce30c5ab",
            "app/scripts/e4d_probe.py": "0707bf266069c8d3a0e457fe427c54a62049c938f519fdc9596a2cc935e46217",
            "app/scripts/auto_updater.py": "05c44d6315d3caa3375fcb0a3b1c3fafeaf1dc53a4243e41ff65ef31c7489a8c",
            "app/scripts/nightly_status.py": "2fec991facae4b8b2c28eb7ed4f142057dc0df12cdb8d6e73215d32271f4d8bc",
            "app/scripts/boot_preflight.py": "f4a4dc6fe99f1c2b382cfa8d6e3a8a3f2686d833d1796590126399035916f339",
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


class SuperviseRunner:
    def __init__(self):
        self.calls = []
        self.argv = {}

    def __call__(self, op, payload):
        if op == "kill":
            self.calls.append(("kill", payload))
            return True, "mock-killed"
        title, argv = payload
        self.calls.append(("spawn", title))
        self.argv[title] = list(argv)
        return True, "mock-launched"


class V1123SupervisorTests(unittest.TestCase):
    NOW = datetime(2026, 11, 21, 14, 0, 0, tzinfo=timezone.utc)
    FRESH = {"KHATTRI-DRIVE-MIRROR": 30,
             "KHATTRI-NIGHTLY-STATUS": 30,
             "KHATTRI-SCHEDULER": 60,
             "KHATTRI-AUTO-UPDATER": 120}

    def _run(self, ledger, runner, ages_boot=True, **kw):
        kw.setdefault("_runner", runner)
        kw.setdefault("_platform", "nt")
        kw.setdefault("_now", self.NOW)
        if ages_boot:
            kw.setdefault("boot_utc", self.NOW - timedelta(seconds=3600))
        return W.supervise_sidecars(ledger, **kw)

    def test_all_fresh_green_zero_calls(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            _kit, ledger = make_supervised_kit(tmp, self.NOW, dict(self.FRESH))
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            self.assertEqual(receipt["state"], "green")
            self.assertEqual(receipt["respawns_total"], 0)
            self.assertEqual(runner.calls, [])
            for entry in receipt["sidecars"].values():
                self.assertEqual(entry["proof"], "fresh")
                self.assertEqual(entry["action"], "none")

    def test_bridge_retry_loop_is_alive_without_a_cloud_success_claim(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            _kit, ledger = make_supervised_kit(tmp, self.NOW, dict(self.FRESH))
            proof = ledger.parent / ".mirror-status.json"
            proof.write_text(json.dumps({
                "schema": "KHATTRI_V1_BRIDGE_WATCH_V1",
                "watcher_utc": self.NOW.isoformat(),
                "state": "v1_home_missing",
                "local_handoff_utc": None,
                "provider_delivery_verified": False,
            }), encoding="utf-8")
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            self.assertEqual(receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["proof"], "fresh")
            self.assertEqual(runner.calls, [])
            nightly = load_kit_module("nightly_status.py")
            status = nightly.cloud_vs_laptop_24x7(ledger.parent, liveness="fresh", heartbeat_age_s=0)
            self.assertIsNone(status["cloud_mirror"]["last_pass_utc"])
            self.assertIn("cloud_unknown", status["verdict"])

    def test_stale_boundary_exact(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": 300})
            _kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            receipt = self._run(ledger, SuperviseRunner())
            self.assertEqual(
                receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["proof"], "fresh")
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": 301})
            _kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            receipt = self._run(ledger, SuperviseRunner())
            self.assertEqual(
                receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["proof"], "stale")
            self.assertEqual(
                receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["action"], "respawned")

    def test_stale_mirror_kill_then_spawn_exact_argv(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": 900})
            kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            self.assertEqual(receipt["state"], "degraded")
            self.assertEqual(receipt["respawns_total"], 1)
            self.assertEqual(runner.calls,
                             [("kill", "KHATTRI-DRIVE-MIRROR"),
                              ("spawn", "KHATTRI-DRIVE-MIRROR")])
            argv = runner.argv["KHATTRI-DRIVE-MIRROR"]
            self.assertEqual(argv[1:4],
                             ["-I", "-B", str(kit / "app/scripts/laptop_runtime_mirror.py")])
            self.assertIn("--source-dir", argv)
            self.assertIn(str(kit / "runtime"), argv)
            self.assertNotIn("{kit}", " ".join(argv))
            self.assertNotIn("{runtime}", " ".join(argv))

    def test_missing_proof_respawns(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-NIGHTLY-STATUS": None})
            _kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            entry = receipt["sidecars"]["KHATTRI-NIGHTLY-STATUS"]
            self.assertEqual((entry["proof"], entry["action"]),
                             ("missing", "respawned"))
            self.assertIn(("spawn", "KHATTRI-NIGHTLY-STATUS"), runner.calls)

    def test_garbage_and_future_timestamps_never_fresh(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-AUTO-UPDATER": "garbage",
                                       "KHATTRI-SCHEDULER": "future"})
            _kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            for title in ("KHATTRI-AUTO-UPDATER", "KHATTRI-SCHEDULER"):
                entry = receipt["sidecars"][title]
                self.assertEqual(entry["proof"], "invalid")
                self.assertEqual(entry["action"], "respawned")
            self.assertEqual(receipt["respawns_total"], 2)

    def test_cooldown_forbids_respawn_storm(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": 900})
            kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            (kit / "runtime" / W.SUPERVISE_STATE_NAME).write_text(json.dumps(
                {"KHATTRI-DRIVE-MIRROR": {
                    "last_spawn_utc": (self.NOW - timedelta(seconds=60)).isoformat()}}))
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            self.assertEqual(
                receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["action"],
                "cooldown_wait")
            self.assertEqual(runner.calls, [])
            # Cooldown state round-trips through the real persisted file.
            (kit / "runtime" / W.SUPERVISE_STATE_NAME).write_text(json.dumps(
                {"KHATTRI-DRIVE-MIRROR": {
                    "last_spawn_utc": (self.NOW - timedelta(seconds=3600)).isoformat()}}))
            receipt2 = self._run(ledger, runner)
            self.assertEqual(
                receipt2["sidecars"]["KHATTRI-DRIVE-MIRROR"]["action"], "respawned")

    def test_future_cooldown_timestamp_cannot_suppress_recovery(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": 900})
            kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            (kit / "runtime" / W.SUPERVISE_STATE_NAME).write_text(json.dumps(
                {"KHATTRI-DRIVE-MIRROR": {
                    "last_spawn_utc": (self.NOW + timedelta(days=1)).isoformat()}}))
            runner = SuperviseRunner()
            receipt = self._run(ledger, runner)
            self.assertEqual(
                receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["action"], "respawned")
            self.assertEqual(runner.calls,
                             [("kill", "KHATTRI-DRIVE-MIRROR"),
                              ("spawn", "KHATTRI-DRIVE-MIRROR")])

    def test_halt_guards_forbid_respawn(self):
        for flag, where in (("STOP", "app"), ("PAUSE.flag", "app"),
                            ("SECURITY-HALT.flag", "runtime")):
            with self.subTest(flag=flag), \
                    tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
                ages = dict(self.FRESH, **{"KHATTRI-DRIVE-MIRROR": 900})
                kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
                (kit / where / flag).write_text("halt\n")
                runner = SuperviseRunner()
                receipt = self._run(ledger, runner)
                self.assertEqual(receipt["state"], "halted")
                self.assertEqual(
                    receipt["sidecars"]["KHATTRI-DRIVE-MIRROR"]["action"],
                    "halted_owner_or_security")
                self.assertEqual(runner.calls, [])

    def test_boot_grace_skips_supervision(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ages = {"KHATTRI-DRIVE-MIRROR": 9999,
                    "KHATTRI-NIGHTLY-STATUS": None,
                    "KHATTRI-SCHEDULER": "garbage",
                    "KHATTRI-AUTO-UPDATER": 9999}
            _kit, ledger = make_supervised_kit(tmp, self.NOW, ages)
            runner = SuperviseRunner()
            receipt = self._run(
                ledger, runner,
                boot_utc=self.NOW - timedelta(seconds=10))
            self.assertEqual(receipt["state"], "boot_grace")
            self.assertEqual(runner.calls, [])

    def test_skipped_non_windows_and_non_kit(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            _kit, ledger = make_supervised_kit(tmp, self.NOW, dict(self.FRESH))
            runner = SuperviseRunner()
            receipt = W.supervise_sidecars(
                ledger, boot_utc=self.NOW - timedelta(seconds=3600),
                _runner=runner, _platform="posix", _now=self.NOW)
            self.assertEqual(receipt["state"], "skipped_non_windows")
            self.assertEqual(runner.calls, [])
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            ledger = Path(tmp) / "runtime" / "khattri_v11_ledger.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("{}\n")
            runner = SuperviseRunner()
            receipt = W.supervise_sidecars(
                ledger, boot_utc=self.NOW - timedelta(seconds=3600),
                _runner=runner, _platform="nt", _now=self.NOW)
            self.assertEqual(receipt["state"], "skipped_not_a_kit_layout")
            self.assertEqual(runner.calls, [])

    def test_keep_awake_unsupervised_by_design(self):
        titles = [t for t, _p, _k, _s, _c in W.SUPERVISE_TABLE]
        self.assertEqual(len(titles), 4)
        self.assertNotIn("KHATTRI-KEEP-AWAKE", titles)
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            _kit, ledger = make_supervised_kit(tmp, self.NOW, dict(self.FRESH))
            receipt = self._run(ledger, SuperviseRunner())
            self.assertNotIn("KHATTRI-KEEP-AWAKE", receipt["sidecars"])

    def test_epoch_refactor_behavior_identical(self):
        runner = SuperviseRunner()
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = Path(tmp) / "kit"
            (kit / "runtime").mkdir(parents=True)
            (kit / "app" / "scripts").mkdir(parents=True)
            (kit / "VERSION.json").write_text(json.dumps({"version": "11.23.0"}))
            (kit / "app" / "scripts" / "kit_version.py").write_text("# checker\n")
            for _title, rel, _tail in W.SIDECAR_TABLE:
                dest = kit / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text("# sidecar\n")
            ledger = kit / "runtime" / "khattri_v11_ledger.jsonl"
            ledger.write_text("{}\n")
            receipt = W.ensure_sidecar_epoch(
                ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt["state"], "refreshed")
            sched = runner.argv["KHATTRI-SCHEDULER"]
            self.assertEqual(sched[1:4],
                             ["-I", "-B", str(kit / "app/scripts/sovereign_scheduler.py")])
            self.assertIn("--watch", sched)
            self.assertNotIn("{kit}", " ".join(sched))
            receipt2 = W.ensure_sidecar_epoch(
                ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt2["state"], "already_current")

    def test_worker_overlay_targets_are_explicit(self):
        from tools import build_laptop_kit
        self.assertEqual(build_laptop_kit.WORKER_REPO_REL,
                         Path("deployment/ch1_ch2_worker/worker.py"))
        self.assertEqual(set(build_laptop_kit.WORKER_KIT_TARGETS), {
            Path("app/deployment/ch1_ch2_worker/worker.py"),
            Path("app/scripts/laptop_24x7_worker.py"),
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


def netstat_held(pid, port=8090):
    return ("  TCP    127.0.0.1:%d         0.0.0.0:0              LISTENING       %d\r\n"
            "  TCP    127.0.0.1:8080         0.0.0.0:0              LISTENING       9999\r\n"
            "  UDP    0.0.0.0:8090           *:*                                    5555\r\n"
            % (port, pid))


class FakePreflightRunner:
    def __init__(self, netstat_replies, images=None, sticky_port=False):
        self.netstat_replies = list(netstat_replies)
        self.images = dict(images or {})
        self.sticky_port = sticky_port
        self.calls = []

    def _netstat(self):
        if len(self.netstat_replies) > 1:
            return self.netstat_replies.pop(0)
        return self.netstat_replies[0] if self.netstat_replies else ""

    def __call__(self, op, payload):
        self.calls.append((op, payload))
        if op == "netstat":
            return True, self._netstat()
        if op == "tasklist":
            img = self.images.get(payload)
            if img is None:
                return True, "INFO: No tasks are running which match the criteria."
            return True, ("Image Name                     PID Session\n"
                          f"{img}  {payload} Console  1  10,000 K")
        if op in ("taskkill", "taskkill_force"):
            if not self.sticky_port:
                self.netstat_replies = [""]
            return True, "mock-killed"
        if op == "kill_title":
            return True, "mock-title-killed"
        return False, f"unknown_op:{op}"


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class V1123PreflightTests(unittest.TestCase):
    NOW = datetime(2026, 11, 21, 15, 0, 0, tzinfo=timezone.utc)

    @classmethod
    def setUpClass(cls):
        cls.pre = load_kit_module("boot_preflight.py")

    def _kit(self, base, pid=1111, age_s=30, live="11.23.0",
             running="11.23.0", heartbeat=True, version=True):
        kit = Path(base) / "kit"
        (kit / "runtime").mkdir(parents=True)
        (kit / "app" / "scripts").mkdir(parents=True)
        if version == "GARBAGE":
            (kit / "VERSION.json").write_text("{oops", encoding="utf-8")
        elif version:
            (kit / "VERSION.json").write_text(json.dumps({"version": live}))
        if heartbeat:
            doc = {"pid": pid,
                   "updated_at_utc": (self.NOW - timedelta(seconds=age_s)).isoformat()}
            if running != "MISSING":
                doc["sidecar_epoch"] = {"state": "already_current",
                                        "version": running}
            (kit / "runtime" / "heartbeat.json").write_text(json.dumps(doc))
        return kit

    def _run(self, kit, runner, **kw):
        clock = FakeClock()
        kw.setdefault("_platform", "nt")
        kw.setdefault("_now", self.NOW)
        kw.setdefault("_monotonic", clock)
        kw.setdefault("_sleep", clock.sleep)
        return self.pre.preflight(kit, kit / "runtime", 8090,
                                  _runner=runner, **kw)

    def _kills(self, runner):
        return [c for c in runner.calls
                if c[0] in ("taskkill", "taskkill_force", "kill_title")]

    def test_port_free_proceeds_no_kills(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp)
            runner = FakePreflightRunner([""])
            receipt = self._run(kit, runner)
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("proceed", 0))
            self.assertEqual(receipt["reason"], "port_free")
            self.assertEqual(self._kills(runner), [])

    def test_future_heartbeat_refuses_without_killing_process(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=-300)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual(receipt["decision"], "refused")
            self.assertEqual(receipt["reason"], "heartbeat_timestamp_in_future")
            self.assertEqual(self._kills(runner), [])

    def test_same_version_healthy_already_live(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("already_live", 2))
            self.assertEqual(self._kills(runner), [])

    def test_stale_same_version_replaced_graceful_first(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=3600)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("proceed", 0))
            self.assertEqual(receipt["reason"], "replaced_graceful")
            kills = self._kills(runner)
            self.assertEqual(kills[0], ("taskkill", 1111))
            self.assertNotIn(("taskkill_force", 1111), kills)
            titles = [p for op, p in kills if op == "kill_title"]
            self.assertEqual(titles, list(self.pre.SIDECAR_TITLES))

    def test_older_version_fresh_replaced(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=30, live="11.23.0", running="11.20.0")
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "pythonw.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("proceed", 0))
            self.assertIn(("taskkill", 1111), self._kills(runner))

    def test_pid_mismatch_other_kit_refused_zero_kills(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, pid=1111, age_s=3600)
            runner = FakePreflightRunner([netstat_held(2222)],
                                         images={2222: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("refused", 3))
            self.assertEqual(receipt["reason"], "other_kit_owns_port")
            self.assertEqual(self._kills(runner), [])

    def test_missing_heartbeat_port_held_refused(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, heartbeat=False)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual(receipt["reason"], "heartbeat_missing_port_held")
            self.assertEqual(receipt["exit_code"], 3)
            self.assertEqual(self._kills(runner), [])

    def test_squatter_non_python_refused(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=3600)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "chrome.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual(receipt["reason"], "squatter_not_python")
            self.assertEqual(self._kills(runner), [])

    def test_version_unverifiable_fresh_refused_fail_closed(self):
        for kw in ({"version": "GARBAGE"}, {"version": False},
                   {"running": "MISSING"}):
            with self.subTest(kw=kw), \
                    tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
                kit = self._kit(tmp, age_s=30, **kw)
                runner = FakePreflightRunner([netstat_held(1111)],
                                             images={1111: "python.exe"})
                receipt = self._run(kit, runner)
                self.assertEqual(receipt["reason"],
                                 "version_unverifiable_worker_alive")
                self.assertEqual(self._kills(runner), [])

    def test_halt_flags_forbid_any_kill(self):
        for flag, where in (("STOP", "app"), ("PAUSE.flag", "app"),
                            ("SECURITY-HALT.flag", "runtime")):
            with self.subTest(flag=flag), \
                    tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
                kit = self._kit(tmp, age_s=9999, live="11.23.0",
                                running="11.18.0")
                (kit / where / flag).write_text("halt\n")
                runner = FakePreflightRunner([netstat_held(1111)],
                                             images={1111: "python.exe"})
                receipt = self._run(kit, runner)
                self.assertEqual(receipt["reason"], "owner_halted_no_touch")
                self.assertEqual(receipt["exit_code"], 3)
                self.assertEqual(self._kills(runner), [])

    def test_port_never_freed_fails_loud_after_force(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=3600)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "python.exe"},
                                         sticky_port=True)
            receipt = self._run(kit, runner, grace=3, timeout=5)
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("failed", 1))
            self.assertEqual(receipt["reason"], "port_never_freed")
            kills = self._kills(runner)
            self.assertIn(("taskkill", 1111), kills)
            self.assertIn(("taskkill_force", 1111), kills)
            self.assertNotIn("sidecars", receipt["killed"])

    def test_port_owner_race_change_aborts_kill(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=3600)
            runner = FakePreflightRunner([netstat_held(1111), netstat_held(2222)],
                                         images={1111: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual(receipt["reason"], "port_owner_changed")
            self.assertEqual(self._kills(runner), [])

    def test_multi_pid_refused(self):
        held = netstat_held(1111) + netstat_held(2222)
        self.assertEqual(self.pre.parse_listening_pids(held, 8090), [1111, 2222])
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=3600)
            runner = FakePreflightRunner([held], images={1111: "python.exe"})
            receipt = self._run(kit, runner)
            self.assertEqual(receipt["reason"], "ambiguous_pids")
            self.assertEqual(self._kills(runner), [])

    def test_non_windows_proceeds(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp, age_s=3600)
            runner = FakePreflightRunner([netstat_held(1111)])
            receipt = self._run(kit, runner, _platform="posix")
            self.assertEqual((receipt["decision"], receipt["exit_code"]),
                             ("proceed", 0))
            self.assertEqual(runner.calls, [])

    def test_titles_pin_worker_sidecar_table_order_sensitive(self):
        self.assertEqual(list(self.pre.SIDECAR_TITLES),
                         [t for t, _r, _a in W.SIDECAR_TABLE])

    def test_cli_already_live_exit_code(self):
        with tempfile.TemporaryDirectory(prefix="t1123-") as tmp:
            kit = self._kit(tmp)
            runner = FakePreflightRunner([netstat_held(1111)],
                                         images={1111: "python.exe"})
            clock = FakeClock()
            rc = self.pre.main(
                ["--kit-root", str(kit), "--runtime", str(kit / "runtime"),
                 "--port", "8090"], _runner=runner, _platform="nt",
                _now=self.NOW, _monotonic=clock, _sleep=clock.sleep)
            self.assertEqual(rc, 2)

    def test_1start_invokes_preflight_with_rc_handling(self):
        raw = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("boot_preflight.py", text)
        self.assertIn('--kit-root "%KIT_DIR%." --runtime "%RUNTIME_DIR%" --port 8090',
                      text)
        self.assertIn('set "PREFLIGHT_RC=%ERRORLEVEL%"', text)
        self.assertIn('if "%PREFLIGHT_RC%"=="2"', text)
        self.assertIn('if not "%PREFLIGHT_RC%"=="0"', text)
        self.assertIn("Second window refused", text)
        self.assertIn("preflight.log", text)
        self.assertGreater(raw.count(b"\r\n"), 100)

    def test_app_files_40_includes_preflight(self):
        kit_version = load_kit_module("kit_version.py")
        self.assertEqual(len(kit_version.APP_FILES), 43)
        self.assertIn("app/scripts/boot_preflight.py", kit_version.APP_FILES)
        self.assertIn("app/scripts/ch1_launch_schedule_gate.py", kit_version.APP_FILES)

    def test_no_network_surface_in_preflight(self):
        src = (SCRIPTS / "boot_preflight.py").read_text(encoding="utf-8")
        for banned in ("urllib", "requests", "http.client", "socket.",
                       "urlopen", "place_order", "buy(", "sell("):
            self.assertNotIn(banned, src)


class V1123SpawnTests(unittest.TestCase):
    def test_start_cmd_exact_verbatim_string(self):
        # ONE string, byte-shape-identical to 1-START's live-proven launch
        # line. A list arg would let list2cmdline mangle the title quotes
        # (the live v11.22 bug: start \"TITLE\" -> same popup again).
        self.assertEqual(
            W._sidecar_start_cmd("KHATTRI-AUTO-UPDATER", ["-I", "x.py"]),
            'cmd /c start "KHATTRI-AUTO-UPDATER" /min -I x.py')
        self.assertEqual(
            W._sidecar_start_cmd(
                "KHATTRI-X", ["C:\\Python311\\python.exe", "-I", "-B",
                             "D:\\my dir\\s.py", "--runtime", "D:\\r"]),
            'cmd /c start "KHATTRI-X" /min C:\\Python311\\python.exe -I -B '
            '"D:\\my dir\\s.py" --runtime D:\\r')
        for title, _rel, _tail in W.SIDECAR_TABLE:
            cmd = W._sidecar_start_cmd(title, ["x"])
            self.assertIsInstance(cmd, str)
            self.assertTrue(cmd.startswith(f'cmd /c start "{title}" /min '))
            self.assertNotIn('"', title)
            self.assertNotIn(" ", title)
            self.assertNotIn('\\"', cmd)

    def test_epoch_spawned_summary(self):
        receipt = {"spawned": {"A": {"ok": True, "detail": "launched_verified"},
                               "B": {"ok": False, "detail": "x" * 100}}}
        summary = W._epoch_spawned_summary(receipt)
        self.assertEqual(summary,
                         {"A": "launched_verified", "B": "x" * 64})
        for garbage in (None, [], {}, {"spawned": None}, {"spawned": [1]},
                        {"spawned": {"": {"detail": "z"}}}, "nope"):
            self.assertEqual(W._epoch_spawned_summary(garbage), {})

    def test_default_runner_spawn_verified(self):
        seen = {}

        def fake_run(argv, **kw):
            seen["argv"] = argv
            m = mock.Mock()
            m.returncode = 0
            m.stdout = ("Image Name  PID\n"
                        "cmd.exe  7777 Console  KHATTRI-AUTO-UPDATER\n")
            return m

        with mock.patch("subprocess.Popen") as pop, \
                mock.patch("subprocess.run", side_effect=fake_run), \
                mock.patch("time.sleep", return_value=None):
            ok, detail = W._default_sidecar_runner(
                "spawn", ("KHATTRI-AUTO-UPDATER", ["-I", "x.py"]))
        self.assertEqual((ok, detail), (True, "launched_verified"))
        pop.assert_called_once()
        self.assertEqual(pop.call_args[0][0],
                         W._sidecar_start_cmd("KHATTRI-AUTO-UPDATER",
                                              ["-I", "x.py"]))
        self.assertEqual(seen["argv"][:2], ["tasklist", "/FI"])

    def test_default_runner_spawn_unverified_never_claims(self):
        def fake_run(argv, **kw):
            m = mock.Mock()
            m.returncode = 0
            m.stdout = "INFO: No tasks are running which match the criteria."
            return m

        with mock.patch("subprocess.Popen"), \
                mock.patch("subprocess.run", side_effect=fake_run), \
                mock.patch("time.sleep", return_value=None):
            ok, detail = W._default_sidecar_runner(
                "spawn", ("KHATTRI-X", ["x"]))
        self.assertEqual((ok, detail), (True, "launched_unverified"))

    def test_default_runner_spawn_popen_crash_reports(self):
        with mock.patch("subprocess.Popen",
                        side_effect=OSError("noexec")), \
                mock.patch("time.sleep", return_value=None):
            ok, detail = W._default_sidecar_runner("spawn", ("T", ["x"]))
        self.assertEqual((ok, detail), (False, "spawn_failed:OSError"))

    def test_window_present_edges(self):
        self.assertTrue(W._window_present("cmd.exe 1 KHATTRI-X", "KHATTRI-X"))
        self.assertFalse(W._window_present(
            "INFO: No tasks KHATTRI-X", "KHATTRI-X"))
        self.assertFalse(W._window_present("", "KHATTRI-X"))
        self.assertFalse(W._window_present(None, "KHATTRI-X"))
        self.assertFalse(W._window_present("cmd.exe 1 OTHER", "KHATTRI-X"))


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
