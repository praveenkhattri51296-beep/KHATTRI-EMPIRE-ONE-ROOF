"""v11.23 loop tests: RAM triage, stage-1/e4d loop, mirror, builder.

Runs against the versioned kit source (kit-source-v11.23/) plus a real
builder-produced kit. unittest-compatible (run_bounded_tests) and
pytest-compatible. Never writes bytecode caches into the kit source.
"""
import sys

sys.dont_write_bytecode = True

import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
KIT_SOURCE = REPO_ROOT / "kit-source-v11.23"
SCRIPTS = KIT_SOURCE / "app" / "scripts"
FIXED_TS = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)


def load_kit_module(name):
    path = SCRIPTS / name
    spec = importlib.util.spec_from_file_location(f"_t1123loop_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_builder():
    path = REPO_ROOT / "tools" / "build_laptop_kit.py"
    spec = importlib.util.spec_from_file_location("_t1123loop_builder", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class V1123LoopThermalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tg = load_kit_module("thermal_guard.py")

    def test_parse_wmic_process_list_canned(self):
        canned = ("Name=chrome.exe\r\nWorkingSetSize=500000000\r\n\r\n"
                  "Name=python.exe\r\nWorkingSetSize=100000000\r\n\r\n"
                  "Name=\r\nWorkingSetSize=10\r\n\r\n"
                  "Name=ghost.exe\r\nWorkingSetSize=0\r\n\r\n")
        self.assertEqual(self.tg.parse_wmic_process_list(canned),
                         [("chrome.exe", 500000000), ("python.exe", 100000000)])

    def test_parse_wmic_process_list_empty(self):
        self.assertEqual(self.tg.parse_wmic_process_list(""), [])
        self.assertEqual(self.tg.parse_wmic_process_list(None), [])

    def test_top_processes_shape(self):
        tops = self.tg.top_processes_by_memory(5)
        self.assertIsInstance(tops, list)
        self.assertLessEqual(len(tops), 5)
        for entry in tops:
            self.assertIn("name", entry)
            self.assertIn("working_set_mb", entry)
            self.assertIsInstance(entry["working_set_mb"], (int, float))
        amounts = [e["working_set_mb"] for e in tops]
        self.assertEqual(amounts, sorted(amounts, reverse=True))

    def test_relief_never_kills(self):
        relief = self.tg.apply_memory_relief(95.5)
        self.assertTrue(relief["attempted"])
        self.assertEqual(relief["killed_processes"], 0)
        self.assertFalse(relief["touched_other_processes"])
        self.assertEqual(relief["mem_before"], 95.5)
        if sys.platform != "win32":
            self.assertFalse(relief["working_set_trimmed"])

    def test_no_kill_apis_in_thermal_source(self):
        src = (SCRIPTS / "thermal_guard.py").read_text(encoding="utf-8")
        for banned in ("os.kill", "TerminateProcess", "taskkill", "pkill",
                       "SIGKILL", "SIGTERM", "NtTerminate", "subprocess.run([\"kill"):
            self.assertNotIn(banned, src)

    def test_build_report_carries_triage_keys(self):
        with tempfile.TemporaryDirectory(prefix="t1123loop-thermal-") as tmp:
            runtime = Path(tmp) / "runtime"
            runtime.mkdir()
            report = self.tg.build_report(runtime, SCRIPTS)
            self.assertIn("top_processes", report["sample"])
            self.assertIn("memory_relief", report)
            self.assertEqual(report["network_calls"], 0)
            self.assertFalse(report["publish_authorized"])


class V1123LoopLoopTests(unittest.TestCase):
    """Scheduler --once on a real built kit: all six jobs, live reports."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="t1123loop-loop-")
        cls.builder = load_builder()
        out = Path(cls.tmp.name) / "dist"
        cls.build = cls.builder.build(
            kit_source=KIT_SOURCE, version="11.23.0", main_commit="test-loop",
            notes="test", timestamp=FIXED_TS, out_dir=out)
        cls.kit = Path(cls.tmp.name) / "kit"
        with zipfile.ZipFile(cls.build["zip"]) as zf:
            zf.extractall(Path(cls.tmp.name) / "extracted")
        # Zip wraps the kit in one top-level folder.
        inner = [p for p in (Path(cls.tmp.name) / "extracted").iterdir() if p.is_dir()]
        assert len(inner) == 1
        shutil.move(str(inner[0]), str(cls.kit))
        cls.sched = load_kit_module("sovereign_scheduler.py")
        with mock.patch("time.sleep", return_value=None):
            rc = cls.sched.main(["--once", "--kit-root", str(cls.kit),
                                 "--runtime", str(cls.kit / "runtime")])
        assert rc == 0
        cls.runtime = cls.kit / "runtime"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _job_status(self):
        return json.loads((self.runtime / "scheduler-status.json").read_text())

    def test_six_jobs_all_rc0(self):
        jobs = self._job_status()["jobs"]
        self.assertEqual(sorted(jobs), ["backup", "e4d", "integrity", "stage1", "storage", "suite", "thermal"])
        for name, state in jobs.items():
            self.assertEqual(state["last_rc"], 0, f"job {name} failed: {state}")

    def test_stage1_partial_ch2_ok(self):
        doc = json.loads((self.runtime / "stage1-suite.json").read_text())
        self.assertEqual(doc["state"], "partial")
        modules = {k: v["state"] for k, v in doc["modules"].items()}
        self.assertEqual(len(modules), 6)
        self.assertEqual(modules["ch2_prep"], "ok")
        for name, state in modules.items():
            if name != "ch2_prep":
                self.assertEqual(state, "pending", name)

    def test_probe_discovers_ready_slot_live_blocked(self):
        probe = json.loads((self.runtime / "e4d-probe.json").read_text())
        self.assertEqual(probe["state"], "probed")
        self.assertEqual(probe["slot"], "S04_NEW")
        self.assertEqual(probe["slot_source"], "worker_ready")
        self.assertEqual(probe["hook_rc"], 3)
        self.assertEqual(probe["hook_state"], "BLOCKED_CONSENT")
        hook = json.loads((self.runtime / "legal-uploader-hook.json").read_text())
        self.assertFalse(hook["upload_authorized"])
        self.assertFalse(hook["upload_executed"])
        self.assertEqual(hook["network_calls"] if "network_calls" in hook else 0, 0)


class V1123LoopMirrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="t1123loop-mirror-")
        cls.mirror = load_kit_module("laptop_runtime_mirror.py")
        # Reuse a real scheduler --once runtime as the mirror source.
        sched = load_kit_module("sovereign_scheduler.py")
        builder = load_builder()
        out = Path(cls.tmp.name) / "dist"
        build = builder.build(kit_source=KIT_SOURCE, version="11.23.0",
                              main_commit="test-mirror", notes="test",
                              timestamp=FIXED_TS, out_dir=out)
        with zipfile.ZipFile(build["zip"]) as zf:
            zf.extractall(Path(cls.tmp.name) / "extracted")
        inner = [p for p in (Path(cls.tmp.name) / "extracted").iterdir() if p.is_dir()]
        cls.kit = Path(cls.tmp.name) / "kit"
        shutil.move(str(inner[0]), str(cls.kit))
        with mock.patch("time.sleep", return_value=None):
            rc = sched.main(["--once", "--kit-root", str(cls.kit),
                             "--runtime", str(cls.kit / "runtime")])
        assert rc == 0
        (cls.kit / "runtime" / "heartbeat.json").write_text('{"cycle":1,"ok":true}\n')
        (cls.kit / "runtime" / "khattri_v11_ledger.jsonl").write_text('{"test":1}\n')
        cls.dest = Path(cls.tmp.name) / "mdest"
        rc, cls.notes = cls.mirror.mirror_once(
            cls.kit / "runtime", cls.dest, allow_any_dest=True)
        assert rc == 0, cls.notes

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_mirrorable_covers_stage1_e4d(self):
        self.assertIn("stage1-suite.json", self.mirror.MIRRORABLE)
        self.assertIn("legal-uploader-hook.json", self.mirror.MIRRORABLE)
        self.assertIn("e4d-probe.json", self.mirror.MIRRORABLE)
        self.assertEqual(len(self.mirror.MIRRORABLE), 17)
        self.assertIn("SYSTEM-MANIFEST.json", self.mirror.MIRRORABLE)
        self.assertIn("legal-uploader-result.json", self.mirror.MIRRORABLE_OPTIONAL)

    def test_mirror_once_copies_new_reports(self):
        for name in ("stage1-suite.json", "legal-uploader-hook.json", "e4d-probe.json",
                   "storage-pool.json"):
            self.assertTrue((self.dest / name).is_file(), name)
        status = json.loads((self.dest / ".mirror-status.json").read_text())
        self.assertEqual(status["failed"], 0)
        self.assertEqual(status["secrets_copied"], 0)


class V1123LoopBuilderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="t1123loop-build-")
        cls.builder = load_builder()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _build(self, tag):
        out = Path(self.tmp.name) / tag
        return self.builder.build(kit_source=KIT_SOURCE, version="11.23.0",
                                  main_commit="test-build", notes="test",
                                  timestamp=FIXED_TS, out_dir=out)

    def test_deterministic_bytes(self):
        first = self._build("a")
        second = self._build("b")
        self.assertEqual(first["zip_sha256"], second["zip_sha256"])
        self.assertEqual(Path(first["zip"]).read_bytes(), Path(second["zip"]).read_bytes())

    def test_trio_layout_and_counts(self):
        result = self._build("trio")
        self.assertTrue(Path(result["zip"]).name.endswith("-Laptop-Kit.zip"))
        self.assertEqual(result["files"], 99)  # Includes the v11.43 notifier source.
        with zipfile.ZipFile(result["zip"]) as zf:
            names = zf.namelist()
            self.assertEqual(zf.read("KHATTRI-SUPREME-V1/SHA256-KHATTRI-SUPREME-V1.txt"),
                             Path(result["companion"]).read_bytes())
        self.assertEqual(len(names), 100)  # 99 files + SHA256-KHATTRI-SUPREME-V1.txt
        self.assertEqual(len({n.casefold() for n in names}), len(names))
        self.assertTrue(all(n.startswith("KHATTRI-SUPREME-V1/") for n in names))
        self.assertIn("KHATTRI-SUPREME-V1/app/scripts/telegram_status_notifier.py", names)

    def test_no_caches_in_zip(self):
        result = self._build("clean")
        with zipfile.ZipFile(result["zip"]) as zf:
            names = zf.namelist()
        self.assertFalse([n for n in names if "__pycache__" in n or n.endswith((".pyc", ".pyo"))])

    def test_worker_overlay_matches_repo(self):
        result = self._build("worker")
        repo_worker = (REPO_ROOT / "deployment/ch1_ch2_worker/worker.py").read_bytes()
        with zipfile.ZipFile(result["zip"]) as zf:
            for rel in ("app/deployment/ch1_ch2_worker/worker.py",
                        "app/scripts/laptop_24x7_worker.py"):
                self.assertEqual(
                    zf.read(f"KHATTRI-SUPREME-V1/{rel}"), repo_worker, rel)

    def test_updater_applies_1113_to_1114(self):
        result = self._build("update")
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
        manifest = kit_version.build_manifest(old_kit, version="11.22.0",
                                              main_commit="test-old", previous=None, notes="")
        kit_version.write_manifest(old_kit, manifest)
        runtime = old_kit / "runtime"
        runtime.mkdir(exist_ok=True)
        sync = Path(self.tmp.name) / "sync"
        sync.mkdir(exist_ok=True)
        for key in ("zip", "companion"):
            shutil.copy(result[key], sync / Path(result[key]).name)
        rc, notes = updater.check_once(old_kit, runtime, sync)
        self.assertEqual(rc, 0, notes)
        applied = json.loads((runtime / "AUTO-UPDATE-APPLIED.json").read_text())
        self.assertEqual((applied["from_version"], applied["to_version"]), ("11.22.0", "11.23.0"))
        live_manifest = json.loads((old_kit / "VERSION.json").read_text())
        self.assertEqual(live_manifest["version"], "11.23.0")
        self.assertTrue((runtime / "RESTART-FOR-UPDATE.flag").is_file())


class CanonicalUpdateReviewTests(unittest.TestCase):
    VERSION = "11.44.0"
    COMMIT = "b" * 40

    @classmethod
    def setUpClass(cls):
        cls.kit_version = load_kit_module("kit_version.py")
        cls.builder = load_builder()
        cls.build_tmp = tempfile.TemporaryDirectory(prefix="canonical-release-")
        cls.addClassCleanup(cls.build_tmp.cleanup)
        with mock.patch.object(cls.builder, "_git_dirty", return_value=False):
            cls.release = cls.builder.build(
                kit_source=KIT_SOURCE, version=cls.VERSION, main_commit=cls.COMMIT,
                notes="synthetic release", timestamp=FIXED_TS, out_dir=Path(cls.build_tmp.name))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="update-review-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.installed = root / "existing kit"
        self.installed.mkdir()
        self.manifest = self.installed / "VERSION.json"
        self.manifest.write_text(json.dumps({"schema": self.kit_version.SCHEMA,
                                             "version": "11.38.0"}), encoding="utf-8")
        self.sync = root / "KHATTRI SUPREME V1"
        self.sync.mkdir()
        self.zip = self.sync / Path(self.release["zip"]).name
        self.companion = self.sync / Path(self.release["companion"]).name
        shutil.copyfile(self.release["zip"], self.zip)
        shutil.copyfile(self.release["companion"], self.companion)

    def _review(self, digest=None):
        return self.kit_version.review_update_source(
            self.installed, self.sync, version=self.VERSION,
            zip_sha256=self.release["zip_sha256"] if digest is None else digest)

    def test_canonical_pair_review_with_legacy_installed_version_is_read_only(self):
        before = {p: p.read_bytes() for p in (self.manifest, self.zip, self.companion)}
        with mock.patch("builtins.print") as output:
            self.assertEqual(self.kit_version.main([
                "--kit-root", str(self.installed), "--review-update", str(self.sync),
                "--expect-version", self.VERSION, "--release-sha256", self.release["zip_sha256"],
            ]), 0)
        self.assertIn("KIT_UPDATE_SOURCE_VERIFIED", output.call_args_list[0].args[0])
        self.assertIn("live_bridge_verified=false", output.call_args_list[1].args[0])
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(set(self.installed.iterdir()), {self.manifest})
        self.assertEqual(set(self.sync.iterdir()), {self.zip, self.companion})

    def test_wrong_zip_hash_is_refused(self):
        rc, notes = self._review("0" * 64)
        self.assertEqual(rc, 1)
        self.assertIn("reason=zip_hash_mismatch", notes[0])

    def test_index_disagrees_with_package(self):
        original = self.companion.read_bytes()
        replacement = b"0" if original[:1] != b"0" else b"1"
        self.companion.write_bytes(replacement + original[1:])
        rc, notes = self._review()
        self.assertEqual(rc, 1)
        self.assertIn("reason=embedded_index_mismatch", notes[0])

    def test_incomplete_pair_is_refused(self):
        self.companion.unlink()
        self.assertEqual(self._review()[0], 1)

    def test_matching_hash_does_not_make_a_dirty_build_eligible(self):
        with mock.patch.object(self.builder, "_git_dirty", return_value=True):
            dirty = self.builder.build(
                kit_source=KIT_SOURCE, version=self.VERSION, main_commit=self.COMMIT,
                notes="scratch build", timestamp=FIXED_TS, out_dir=self.sync)
        rc, notes = self._review(dirty["zip_sha256"])
        self.assertEqual(rc, 1)
        self.assertIn("reason=candidate_manifest_not_clean_or_version_mismatch", notes[0])

    def test_duplicate_index_entry_refused(self):
        before = self.companion.read_bytes()
        self.companion.write_bytes(before + before.splitlines(keepends=True)[0])
        rc, notes = self._review()
        self.assertEqual(rc, 1)
        self.assertIn("reason=index_entry_invalid_or_duplicate", notes[0])

    def test_same_version_legacy_alias_refused_but_old_archive_preserved(self):
        history = self.sync / "09-VERSION-HISTORY"
        history.mkdir()
        alias = history / "Khattri-Sovereign-Core-v11.44-Laptop-Kit.zip"
        alias.write_bytes(b"history")
        self.assertEqual(self._review()[0], 0)
        shutil.copyfile(alias, self.sync / alias.name)
        rc, notes = self._review()
        self.assertEqual(rc, 1)
        self.assertIn("reason=same_version_alias", notes[0])
        self.assertEqual(alias.read_bytes(), b"history")

    def test_no_update_when_version_matches(self):
        self.manifest.write_text(json.dumps({"schema": self.kit_version.SCHEMA,
                                             "version": self.VERSION}), encoding="utf-8")
        rc, notes = self._review()
        self.assertEqual(rc, 1)
        self.assertIn("reason=candidate_not_newer", notes[0])


class V1123LoopManifestTests(unittest.TestCase):
    def test_app_files_has_probe(self):
        kit_version = load_kit_module("kit_version.py")
        self.assertIn("app/scripts/e4d_probe.py", kit_version.APP_FILES)
        self.assertIn("app/scripts/ch1_launch_schedule_gate.py", kit_version.APP_FILES)
        self.assertEqual(len(kit_version.APP_FILES), 43)

    def test_start_guard_present_and_crlf(self):
        raw = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("smart preflight", text)
        self.assertIn("boot_preflight.py", text)
        self.assertIn('--port 8090', text)
        self.assertIn("v11.", text)
        self.assertGreater(raw.count(b"\r\n"), 100)

    def test_readme_documents_v1114(self):
        text = (KIT_SOURCE / "README-START-HERE-V11.txt").read_text(encoding="utf-8")
        self.assertIn("WHAT CHANGED IN v11.23", text)
        self.assertIn("WHAT CHANGED IN v11.22", text)
        self.assertIn("WHAT CHANGED IN v11.21", text)
        self.assertIn("tools/build_laptop_kit.py", text)


if __name__ == "__main__":
    unittest.main()
