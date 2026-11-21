"""v11.16 laptop-kit tests: storage pool, pagefile watch, low-RAM stagger.

Plus zero-regression pins for the v11.15 sidecar epoch-restart and the
standing locks (RULE 10 no-pem, no wipe semantics, no trading hooks).
unittest-compatible (run_bounded_tests) and pytest-compatible.
"""
import sys

sys.dont_write_bytecode = True

import gzip
import importlib.util
import json
import os
import re
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
KIT_SOURCE = REPO_ROOT / "kit-source-v11.16"
SCRIPTS = KIT_SOURCE / "app" / "scripts"

from deployment.ch1_ch2_worker import worker as W  # noqa: E402


def load_kit_module(name, tag="t1116"):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(f"_{tag}_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def backdate(path, days):
    past = time.time() - days * 86400.0
    os.utime(path, (past, past))


class V1116PoolTests(unittest.TestCase):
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
        with tempfile.TemporaryDirectory(prefix="t1116-gz-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-safe-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-fw-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-dd-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-route-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-noroute-") as tmp:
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


class V1116PagefileTests(unittest.TestCase):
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
        with tempfile.TemporaryDirectory(prefix="t1116-pf-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            report = self.tg.build_report(runtime, SCRIPTS)
            self.assertIn("pagefile", report["sample"])
            self.assertIn("pagefile_note", report)

    def test_note_when_low_ram_and_no_pagefile(self):
        with tempfile.TemporaryDirectory(prefix="t1116-note-") as tmp:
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


class V1116StaggerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s1 = load_kit_module("stage1_suite.py")

    def test_ram_gate_defers_heavy_keeps_ch2(self):
        with tempfile.TemporaryDirectory(prefix="t1116-ram-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-noinp-") as tmp:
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
        with tempfile.TemporaryDirectory(prefix="t1116-ok-") as tmp:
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


class V1116EpochRegressionTests(unittest.TestCase):
    def test_sidecar_table_still_pins_1_start(self):
        text = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        rows = re.findall(r'^start "([^"]+)" /min python -I -B "([^"]+)"(.*)$', text, flags=re.M)
        self.assertEqual([r[0] for r in rows],
                         ["KHATTRI-KEEP-AWAKE", "KHATTRI-DRIVE-MIRROR",
                          "KHATTRI-NIGHTLY-STATUS", "KHATTRI-AUTO-UPDATER",
                          "KHATTRI-SCHEDULER"])
        table_titles = {t for t, _r, _a in W.SIDECAR_TABLE}
        self.assertEqual({r[0] for r in rows}, table_titles)

    def test_epoch_code_carried(self):
        repo_worker = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        self.assertIn(b"def ensure_sidecar_epoch", repo_worker)
        kit_worker = (KIT_SOURCE / "app/scripts/laptop_24x7_worker.py").read_bytes()
        self.assertEqual(kit_worker, repo_worker)

    def test_start_banner_v1116_guard_intact(self):
        raw = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("v11.16", text)
        self.assertIn("double-launch guard", text)
        self.assertGreater(raw.count(b"\r\n"), 100)


class V1116LockTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
