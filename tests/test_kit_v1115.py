"""v11.15 laptop-kit tests: worker sidecar-epoch refresh (activation release).

unittest-compatible (run_bounded_tests) and pytest-compatible. Never writes
bytecode caches into the kit source.
"""
import sys

sys.dont_write_bytecode = True

import importlib.util
import json
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
KIT_SOURCE = REPO_ROOT / "kit-source-v11.15"
SCRIPTS = KIT_SOURCE / "app" / "scripts"
FIXED_TS = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)

from deployment.ch1_ch2_worker import worker as W  # noqa: E402


def load_kit_module(name):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(f"_t1115_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_builder():
    path = REPO_ROOT / "tools" / "build_laptop_kit.py"
    spec = importlib.util.spec_from_file_location("_t1115_builder", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_fake_kit(base, version="11.15.0"):
    """Minimal positive kit layout: runtime/ + VERSION + checker + sidecars."""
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
    return kit, ledger


class FakeRunner:
    def __init__(self, fail_spawns=(), crash_on=()):
        self.calls = []
        self.fail_spawns = set(fail_spawns)
        self.crash_on = set(crash_on)

    def __call__(self, op, payload):
        title = payload if op == "kill" else payload[0]
        self.calls.append((op, title))
        if (op, title) in self.crash_on:
            raise RuntimeError("boom")
        if op == "spawn" and title in self.fail_spawns:
            return False, "mock-spawn-failed"
        return True, "mock-ok"


class V1115EpochTests(unittest.TestCase):
    def test_table_pinned_against_1_start(self):
        """SIDECAR_TABLE must equal the 1-START `start` lines (zero drift)."""
        text = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_text(encoding="utf-8")
        rows = re.findall(r'^start "([^"]+)" /min python -I -B "([^"]+)"(.*)$',
                          text, flags=re.M)
        self.assertEqual(len(rows), 5)
        kit_dir = "%KIT_DIR%"; app_dir = "%APP_DIR%"; rt_dir = "%RUNTIME_DIR%"
        by_title = {}
        for title, script, tail in rows:
            rel = script.replace(kit_dir, "").replace(app_dir, "app").replace("\\", "/").lstrip("/")
            argv = tail.strip().split()
            argv = [a.replace(f"{kit_dir}.", "{kit}").replace(rt_dir, "{runtime}").strip('"')
                   for a in argv]
            by_title[title] = (rel, argv)
        self.assertEqual(set(by_title), {t for t, _r, _a in W.SIDECAR_TABLE})
        for title, rel, tail in W.SIDECAR_TABLE:
            want_rel, want_argv = by_title[title]
            self.assertEqual(rel, want_rel, title)
            self.assertEqual(list(tail), want_argv, title)

    def test_updater_killed_last(self):
        titles = [t for t, _r, _a in W.SIDECAR_TABLE]
        self.assertEqual(titles[-1], "KHATTRI-AUTO-UPDATER")
        self.assertEqual(len(titles), 5)

    def test_skipped_outside_kit_layout(self):
        with tempfile.TemporaryDirectory(prefix="t1115-nope-") as tmp:
            ledger = Path(tmp) / "runtime" / "khattri_v11_ledger.jsonl"
            ledger.parent.mkdir(parents=True)
            ledger.write_text("{}\n")
            runner = FakeRunner()
            receipt = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt["state"], "skipped_not_a_kit_layout")
            self.assertEqual(runner.calls, [])

    def test_skipped_non_windows(self):
        with tempfile.TemporaryDirectory(prefix="t1115-posix-") as tmp:
            _kit, ledger = make_fake_kit(tmp)
            runner = FakeRunner()
            receipt = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="posix")
            self.assertEqual(receipt["state"], "skipped_non_windows")
            self.assertEqual(receipt["version"], "11.15.0")
            self.assertEqual(runner.calls, [])

    def test_refresh_then_already_current(self):
        with tempfile.TemporaryDirectory(prefix="t1115-ok-") as tmp:
            kit, ledger = make_fake_kit(tmp)
            runner = FakeRunner()
            receipt = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt["state"], "refreshed")
            self.assertTrue(receipt["written"])
            kills = [t for o, t in runner.calls if o == "kill"]
            spawns = [t for o, t in runner.calls if o == "spawn"]
            self.assertEqual(len(kills), 5)
            self.assertEqual(len(spawns), 5)
            self.assertEqual(kills[-1], "KHATTRI-AUTO-UPDATER")
            # Kill phase completes before any spawn.
            ops = [o for o, _t in runner.calls]
            self.assertEqual(ops, ["kill"] * 5 + ["spawn"] * 5)
            # Receipt persisted next to the ledger.
            disk = json.loads((kit / "runtime" / "SIDECAR-EPOCH.json").read_text())
            self.assertEqual((disk["state"], disk["version"]), ("refreshed", "11.15.0"))
            # Second boot: silent no-op.
            receipt2 = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt2["state"], "already_current")
            self.assertEqual(len(runner.calls), 10)

    def test_spawn_argv_shape(self):
        seen = {}

        def runner(op, payload):
            if op == "spawn":
                seen[payload[0]] = payload[1]
            return True, "mock-ok"

        with tempfile.TemporaryDirectory(prefix="t1115-argv-") as tmp:
            kit, ledger = make_fake_kit(tmp)
            receipt = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt["state"], "refreshed")
            sched = seen["KHATTRI-SCHEDULER"]
            self.assertEqual(sched[1:4],
                             ["-I", "-B", str(kit / "app/scripts/sovereign_scheduler.py")])
            self.assertIn("--watch", sched)
            self.assertIn(str(kit / "runtime"), sched)
            self.assertNotIn("{kit}", " ".join(sched))
            self.assertNotIn("{runtime}", " ".join(sched))
            mirror = seen["KHATTRI-DRIVE-MIRROR"]
            self.assertIn("--source-dir", mirror)

    def test_partial_retry_then_abandoned_no_storm(self):
        with tempfile.TemporaryDirectory(prefix="t1115-retry-") as tmp:
            _kit, ledger = make_fake_kit(tmp)
            runner = FakeRunner(fail_spawns=("KHATTRI-SCHEDULER",))
            states = []
            for _ in range(5):
                r = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
                states.append(r["state"])
            self.assertEqual(states[:3], ["refresh_partial"] * 3)
            self.assertEqual(states[3], "refresh_abandoned")
            self.assertEqual(states[4], "already_current")
            # 3 attempts x 10 calls, then silence.
            self.assertEqual(len(runner.calls), 30)

    def test_missing_script_fails_closed(self):
        with tempfile.TemporaryDirectory(prefix="t1115-miss-") as tmp:
            kit, ledger = make_fake_kit(tmp)
            (kit / "app/scripts/sovereign_scheduler.py").unlink()
            runner = FakeRunner()
            receipt = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt["state"], "refresh_partial")
            self.assertEqual(receipt["spawned"]["KHATTRI-SCHEDULER"]["detail"], "script_missing")
            self.assertNotIn(("spawn", "KHATTRI-SCHEDULER"), runner.calls)

    def test_runner_crash_recorded_not_fatal(self):
        with tempfile.TemporaryDirectory(prefix="t1115-crash-") as tmp:
            _kit, ledger = make_fake_kit(tmp)
            runner = FakeRunner(crash_on={("kill", "KHATTRI-MIRROR")})
            receipt = W.ensure_sidecar_epoch(ledger, _runner=runner, _platform="nt")
            self.assertEqual(receipt["state"], "refreshed")

    def test_main_once_reports_epoch_line(self):
        proc = subprocess.run(
            [sys.executable, "-B", str(REPO_ROOT / "deployment/ch1_ch2_worker/worker.py"),
             "--root", str(REPO_ROOT), "--once", "--summary-only"],
            capture_output=True, text=True, timeout=300, cwd=REPO_ROOT)
        self.assertIn("CH1_CH2_WORKER_SIDECAR_EPOCH state=skipped_not_a_kit_layout", proc.stdout)


class V1115KitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="t1115-kit-")
        cls.builder = load_builder()
        out = Path(cls.tmp.name) / "dist"
        cls.build = cls.builder.build(kit_source=KIT_SOURCE, version="11.15.0",
                                      main_commit="test-1115", notes="test",
                                      timestamp=FIXED_TS, out_dir=out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_v1114_features_carried_zero_regression(self):
        sched_src = (SCRIPTS / "sovereign_scheduler.py").read_text()
        self.assertIn("stage1_suite.py", sched_src)
        self.assertIn("e4d_probe.py", sched_src)
        thermal_src = (SCRIPTS / "thermal_guard.py").read_text()
        self.assertIn("top_processes_by_memory", thermal_src)
        self.assertIn("apply_memory_relief", thermal_src)
        mirror = load_kit_module("laptop_runtime_mirror.py")
        self.assertEqual(len(mirror.MIRRORABLE), 12)
        kit_version = load_kit_module("kit_version.py")
        self.assertEqual(len(kit_version.APP_FILES), 37)

    def test_build_counts_and_manifest(self):
        self.assertEqual(self.build["files"], 89)
        self.assertEqual(self.build["version"], "11.15.0")
        with zipfile.ZipFile(self.build["zip"]) as zf:
            manifest = json.loads(zf.read("Khattri-Sovereign-Core-v11/VERSION.json"))
        self.assertEqual(manifest["version"], "11.15.0")
        self.assertEqual(len(manifest["expected_files"]), 37)

    def test_worker_overlay_matches_repo(self):
        repo_worker = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        self.assertIn(b"ensure_sidecar_epoch", repo_worker)
        with zipfile.ZipFile(self.build["zip"]) as zf:
            for rel in ("app/deployment/ch1_ch2_worker/worker.py",
                        "app/scripts/laptop_24x7_worker.py"):
                self.assertEqual(
                    zf.read(f"Khattri-Sovereign-Core-v11/{rel}"), repo_worker, rel)

    def test_updater_applies_1114_to_1115(self):
        updater = load_kit_module("auto_updater.py")
        kit_version = load_kit_module("kit_version.py")
        old_kit = Path(self.tmp.name) / "oldkit"
        shutil.copytree(KIT_SOURCE, old_kit,
                        ignore=shutil.ignore_patterns(".gitkeep", "__pycache__"))
        for target in ("app/deployment/ch1_ch2_worker/worker.py",
                       "app/scripts/laptop_24x7_worker.py"):
            dest = old_kit / target
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes((REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes())
        manifest = kit_version.build_manifest(old_kit, version="11.14.0",
                                              main_commit="test-old", previous=None, notes="")
        kit_version.write_manifest(old_kit, manifest)
        runtime = old_kit / "runtime"
        runtime.mkdir(exist_ok=True)
        sync = Path(self.tmp.name) / "sync"
        sync.mkdir(exist_ok=True)
        for key in ("zip", "companion"):
            shutil.copy(self.build[key], sync / Path(self.build[key]).name)
        rc, notes = updater.check_once(old_kit, runtime, sync)
        self.assertEqual(rc, 0, notes)
        applied = json.loads((runtime / "AUTO-UPDATE-APPLIED.json").read_text())
        self.assertEqual((applied["from_version"], applied["to_version"]), ("11.14.0", "11.15.0"))

    def test_start_banner_and_guard(self):
        raw = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("v11.15", text)
        self.assertIn("double-launch guard", text)
        self.assertGreater(raw.count(b"\r\n"), 100)


if __name__ == "__main__":
    unittest.main()
