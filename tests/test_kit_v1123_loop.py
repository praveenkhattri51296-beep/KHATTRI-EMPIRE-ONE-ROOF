"""v11.23 loop tests: RAM triage, stage-1/e4d loop, mirror, builder.

Runs against the versioned kit source (kit-source-v11.23/) plus a real
builder-produced kit. unittest-compatible (run_bounded_tests) and
pytest-compatible. Never writes bytecode caches into the kit source.
"""
import sys

sys.dont_write_bytecode = True

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile
from datetime import datetime, timedelta, timezone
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
        cls.dest.mkdir()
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

    def test_rebuild_preserves_the_existing_release_trio(self):
        result = self._build("preserved")
        before = {Path(result[k]): Path(result[k]).read_bytes() for k in ("zip", "companion", "readme")}
        out = Path(result["zip"]).parent
        with self.assertRaisesRegex(FileExistsError, "release_output_already_exists"):
            self.builder.build(kit_source=KIT_SOURCE, version="11.23.0", main_commit="new-build",
                               notes="different candidate", timestamp=FIXED_TS, out_dir=out)
        self.assertEqual({path: path.read_bytes() for path in out.iterdir()}, before)

    def test_single_case_or_legacy_alias_blocks_entire_trio(self):
        for index, name in enumerate(("sha256-khattri-supreme-v1.23.txt",
                                      "Khattri-Sovereign-Core-v11.23-Laptop-Kit.zip")):
            with self.subTest(name=name):
                out = Path(self.tmp.name) / f"alias-{index}"
                out.mkdir()
                retained = out / name
                retained.write_bytes(b"historical record")
                with self.assertRaisesRegex(FileExistsError, "release_output_already_exists"):
                    self.builder.build(kit_source=KIT_SOURCE, version="11.23.0", main_commit="test-build",
                                       notes="test", timestamp=FIXED_TS, out_dir=out)
                self.assertEqual(list(out.iterdir()), [retained])
                self.assertEqual(retained.read_bytes(), b"historical record")

    def test_unsuccessful_self_verify_does_not_publish_output_members(self):
        out = Path(self.tmp.name) / "failed-self-verify"
        original_load = self.builder._load
        def load(path, tag):
            if tag == "auto_updater":
                return mock.Mock(verify_zip_against_index=lambda *_: (False, "synthetic_check_failure"))
            return original_load(path, tag)
        with mock.patch.object(self.builder, "_load", side_effect=load):
            with self.assertRaisesRegex(RuntimeError, "self-verify failed"):
                self.builder.build(kit_source=KIT_SOURCE, version="11.23.0", main_commit="test-build",
                                   notes="test", timestamp=FIXED_TS, out_dir=out)
        self.assertFalse(out.exists(), "failed build must not expose a partial trio")

    def test_failed_git_status_does_not_mark_a_tree_clean(self):
        failed = subprocess.CompletedProcess(args=["git", "status"], returncode=128, stdout="", stderr="error")
        with mock.patch.object(self.builder.subprocess, "run", return_value=failed):
            self.assertTrue(self.builder._git_dirty())

    def test_clean_pin_mode_refuses_mismatched_head_before_output(self):
        out = Path(self.tmp.name) / "wrong-source-pin"
        with (mock.patch.object(self.builder, "_git_head", return_value="a" * 40),
              mock.patch.object(self.builder, "_git_dirty", return_value=False)):
            with self.assertRaisesRegex(RuntimeError, "build_source_commit_or_path_mismatch"):
                self.builder.build(kit_source=KIT_SOURCE, version="11.9004.0", main_commit="b" * 40,
                                   notes="QA", timestamp=FIXED_TS, out_dir=out, require_clean_pin=True)
            self.assertFalse(out.exists())

    def test_default_qa_build_cannot_claim_clean_under_a_mismatched_pin(self):
        out = Path(self.tmp.name) / "mislabeled-source-pin"
        with (mock.patch.object(self.builder, "_git_head", return_value="a" * 40),
              mock.patch.object(self.builder, "_git_dirty", return_value=False)):
            result = self.builder.build(kit_source=KIT_SOURCE, version="11.9004.0", main_commit="b" * 40,
                                        notes="QA", timestamp=FIXED_TS, out_dir=out)
        with zipfile.ZipFile(result["zip"]) as archive:
            manifest = json.loads(archive.read("KHATTRI-SUPREME-V1/VERSION.json"))
        self.assertIs(manifest["tree_dirty"], True)

    def test_clean_pin_mode_refuses_if_source_changes_before_output(self):
        out = Path(self.tmp.name) / "late-source-change"

        def fixture_stage(source, staged, _pin):
            shutil.copytree(source, staged, ignore=shutil.ignore_patterns(".gitkeep"))
            return (REPO_ROOT / self.builder.WORKER_REPO_REL).read_bytes()

        with (mock.patch.object(self.builder, "_git_head", return_value="a" * 40),
              mock.patch.object(self.builder, "_git_dirty", side_effect=[False, False, True]),
              mock.patch.object(self.builder, "_stage_pinned_inputs", side_effect=fixture_stage)):
            with self.assertRaisesRegex(RuntimeError, "build_source_changed_before_output"):
                self.builder.build(kit_source=KIT_SOURCE, version="11.9004.0", main_commit="a" * 40,
                                   notes="QA", timestamp=FIXED_TS, out_dir=out, require_clean_pin=True)
        self.assertFalse(out.exists())

    def _pinned_input_fixture(self, root, *, stale_policy=None):
        source = root / "kit-source-v11.23"
        regular = {
            source / "README.txt": b"tracked kit fixture\n",
            root / self.builder.WORKER_REPO_REL: b"tracked worker fixture\n",
        }
        for rel in self.builder.MIRRORED_POLICY_RELS:
            regular[root / rel] = b"{}\n"
            regular[source / "app" / rel] = b"{ }\n" if rel == stale_policy else b"{}\n"
        entries = []
        for path, raw in regular.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            oid = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw, usedforsecurity=False).hexdigest()
            entries.append(f"100644 blob {oid}\t{path.relative_to(root).as_posix()}\0".encode())
        return source, b"".join(entries)

    def test_pinned_stage_reads_only_committed_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, tree = self._pinned_input_fixture(root)
            ignored = source / "runtime" / "not-for-release.txt"
            ignored.parent.mkdir()
            ignored.write_bytes(b"synthetic local-only file")
            read_bytes = Path.read_bytes

            def read_checked(path):
                self.assertNotEqual(path, ignored, "strict staging must not even read local-only bytes")
                self.assertNotIn(path, {root / rel for rel in self.builder.MIRRORED_POLICY_RELS},
                                 "root policy blobs are checked via Git metadata only")
                return read_bytes(path)

            stage = root / "stage"
            with (mock.patch.object(self.builder, "REPO_ROOT", root),
                  mock.patch.object(self.builder.subprocess, "run", return_value=mock.Mock(stdout=tree)),
                  mock.patch.object(Path, "read_bytes", read_checked)):
                worker = self.builder._stage_pinned_inputs(source, stage, "a" * 40)
            self.assertEqual(worker, b"tracked worker fixture\n")
            self.assertEqual({f.relative_to(stage).as_posix() for f in stage.rglob("*") if f.is_file()},
                             {"README.txt", *(f"app/{rel}" for rel in self.builder.MIRRORED_POLICY_RELS)})
            self.assertEqual((stage / "README.txt").read_bytes(), b"tracked kit fixture\n")
            self.assertEqual(ignored.read_bytes(), b"synthetic local-only file")

    def test_pinned_stage_rejects_bytes_hidden_from_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, tree = self._pinned_input_fixture(root)
            for rel in (source / "README.txt", root / self.builder.WORKER_REPO_REL):
                with self.subTest(path=rel.name):
                    original = rel.read_bytes()
                    rel.write_bytes(b"changed despite clean status")
                    with (mock.patch.object(self.builder, "REPO_ROOT", root),
                          mock.patch.object(self.builder.subprocess, "run", return_value=mock.Mock(stdout=tree))):
                        with self.assertRaisesRegex(RuntimeError, "build_pinned_input_bytes_mismatch"):
                            self.builder._stage_pinned_inputs(source, root / "stage", "a" * 40)
                    self.assertFalse((root / "stage").exists())
                    rel.write_bytes(original)

    def test_clean_pin_mode_refuses_missing_or_drifted_policy_mirror(self):
        rel = "config/operator-command-contract.json"
        for problem in ("missing", "drifted"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                source, tree = self._pinned_input_fixture(root, stale_policy=rel if problem == "drifted" else None)
                if problem == "missing":
                    # The root comparison is anchored to the commit, not the
                    # worktree, where the matching root file still exists.
                    tree = b"\0".join(entry for entry in tree.split(b"\0")
                                      if entry.partition(b"\t")[2] != rel.encode())
                out = root / "publish-never"
                pin = "a" * 40
                with (mock.patch.object(self.builder, "REPO_ROOT", root),
                      mock.patch.object(self.builder, "_git_head", return_value=pin),
                      mock.patch.object(self.builder, "_git_dirty", return_value=False),
                      mock.patch.object(self.builder.subprocess, "run", return_value=mock.Mock(stdout=tree)),
                      mock.patch.object(Path, "read_bytes", side_effect=AssertionError("bytes opened"))):
                    with self.assertRaisesRegex(RuntimeError, "build_pinned_policy_mirror_mismatch"):
                        self.builder.build(kit_source=source, version="11.9004.0", main_commit=pin,
                                           notes="fixture", timestamp=FIXED_TS, out_dir=out,
                                           require_clean_pin=True)
                self.assertFalse(out.exists())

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

    def test_core_supervisor_loads_the_shipped_worker_under_isolated_python(self):
        result = self._build("supervisor-import")
        extracted = Path(result["zip"]).parent / "extracted"
        with zipfile.ZipFile(result["zip"]) as package:
            package.extractall(extracted)
        kit = extracted / "KHATTRI-SUPREME-V1"
        for name in ("ch1-youtube-launch-schedule", "operator-command-contract",
                     "laptop-owner-approval-bridge-contract", "owner-intervention-budget",
                     "owner-operator-charter"):
            with self.subTest(packaged_policy=name):
                policy = Path("config") / f"{name}.json"
                self.assertEqual((kit / "app" / policy).read_bytes(),
                                 (REPO_ROOT / policy).read_bytes(),
                                 "packaged policy drifted from the repository source")
        # Run the real packaged loader without any source-checkout imports or
        # Windows task creation. Both worker paths must identify the same app root.
        probe = """
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
kit = Path(sys.argv[1]).resolve()
spec = spec_from_file_location('built_supervisor', kit / 'app/scripts/core_supervisor.py')
supervisor = module_from_spec(spec)
spec.loader.exec_module(supervisor)
rel = sys.argv[2]
assert rel in supervisor.WORKER_RELS
supervisor.WORKER_RELS = (rel,)
worker = supervisor._load_worker(kit)
assert Path(worker.__file__).resolve() == kit / rel
app = worker.parse_args(['--once']).root
assert app == kit / 'app'
review = worker.probe_ch1(app)
assert review['ok'], review['failures']
assert review['publish_authorized'] is False
assert review['auto_upload_enabled'] is False
"""
        for rel in ("app/scripts/laptop_24x7_worker.py",
                    "app/deployment/ch1_ch2_worker/worker.py"):
            with self.subTest(entrypoint=rel):
                run = subprocess.run(
                    [sys.executable, "-I", "-B", "-c", probe, str(kit), rel],
                    cwd=extracted, capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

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


class V1CanonicalBridgeTests(unittest.TestCase):
    def setUp(self):
        self.mirror = load_kit_module("laptop_runtime_mirror.py")
        tmp = tempfile.TemporaryDirectory(prefix="single-v1-bridge-")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.runtime = self.folder / "existing-kit" / "runtime"
        self.runtime.mkdir(parents=True)
        self.root = self.folder / "My Drive"
        self.proof = self.root / "KHATTRI SUPREME V1" / "03-RUNTIME-PROOF"
        self.proof.mkdir(parents=True)
        self.core_kit = self.proof.parent / "01-CORE-KIT"
        self.core_kit.mkdir()
        self.history = self.proof.parent / "09-VERSION-HISTORY"
        self.history.mkdir()
        for name in ("KHATTRI-SUPREME-V1.45-Laptop-Kit.zip", "SHA256-KHATTRI-SUPREME-V1.45.txt",
                     "README-KHATTRI-SUPREME-V1.45.txt"):
            (self.core_kit / name).write_bytes(b"layout fixture only, not a release")
        self.old = self.root / "old-kit" / "runtime"
        self.old.mkdir(parents=True)
        self.old_result = self.old / "old-test-result.txt"
        self.old_result.write_bytes(b"prior test, preserved\n")
        self.roots = [self.root]
        patch = mock.patch.object(self.mirror, "candidate_roots", side_effect=lambda: self.roots)
        patch.start()
        self.addCleanup(patch.stop)
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        stamp = self.now.isoformat()
        self._write("../VERSION.json", {
            "schema": "KHATTRI_KIT_VERSION_MANIFEST_V1", "version": "11.45.0",
            "main_commit": "d" * 40, "tree_dirty": False, "publish_authorized": False,
        })
        self._write("heartbeat.json", {
            "schema_version": 11, "ok": True, "updated_at_utc": stamp,
            "sidecar_epoch": {"version": "11.45.0"}, "pid": 4678,
            "publish_authorized": True, "private_note": "NEVER COPY ME",
        })
        self._write("scheduler-status.json", {
            "schema": "KHATTRI_SCHEDULER_STATUS_V1", "kit_version": "11.45.0", "tick_utc": stamp,
        })
        self._write("auto-updater-status.json", {
            "schema": "KHATTRI_AUTO_UPDATER_STATUS_V1", "current_version": "11.45.0",
            "updated_utc": stamp, "mode": "watch", "sync_dir": str(self.core_kit),
            "notes_tail": ["NEVER COPY ME"],
        })
        self._write("stage1-suite.json", {
            "schema": "KHATTRI_STAGE1_SUITE_V1", "generated_utc": stamp, "state": "partial",
            "modules": {"private": "NEVER COPY ME"},
        })
        (self.runtime / "old-unique.log").write_bytes(b"keep whole log locally\n")
        self.target = self.proof / "SYSTEM-MANIFEST.json"
        self.receipt = self.runtime / ".mirror-status.json"
        self.binding = self.runtime / self.mirror.BRIDGE_BINDING
        self.assertEqual(self.mirror._bind_bridge_dest(self.runtime, self.proof), (0, "destination_bound"))

    def _write(self, name, value):
        (self.runtime / name).write_text(json.dumps(value), encoding="utf-8")

    def _once(self):
        return self.mirror._bridge_pass(self.runtime, None, self.now)

    def _doc(self, path=None):
        return json.loads((path or self.target).read_text(encoding="utf-8"))

    def test_single_sanitized_summary_replaces_in_place_only_on_change(self):
        before = {p.name: p.read_bytes() for p in self.runtime.iterdir()}
        self.assertEqual(self._once(), (0, "local_handoff_matching_local_reports"))
        self.assertEqual(list(self.proof.iterdir()), [self.target])
        doc = self._doc()
        self.assertEqual(doc["kit_version"], "11.45.0")
        self.assertEqual(doc["update_route"], "reported_v1_core_kit")
        self.assertEqual(doc["update_layout_audit"], "single_core_trio_names_only")
        self.assertFalse(doc["release_bytes_verified"])
        self.assertGreater(doc["signals"]["scheduler"]["fresh_through_utc"], self.now.isoformat())
        self.assertEqual(doc["local_stage1_summary"]["result"], "partial")
        self.assertFalse(doc["publish_authorized"])
        self.assertFalse(doc["provider_delivery_verified"])
        self.assertFalse(doc["remote_device_access"])
        self.assertNotIn("NEVER COPY ME", self.target.read_text(encoding="utf-8"))
        self.assertNotIn("last_pass_utc", self._doc(self.receipt))  # No fake cloud receipt.
        self.assertEqual({n: (self.runtime / n).read_bytes() for n in before}, before)
        with mock.patch.object(self.mirror, "_replace_bridge_report",
                               wraps=self.mirror._replace_bridge_report) as write:
            self.assertEqual(self._once()[0], 0)
            self.assertEqual([call.args[1] for call in write.call_args_list], [self.receipt.name])
        self.assertEqual(self.old_result.read_bytes(), b"prior test, preserved\n")

    def test_watcher_samples_clock_after_a_runtime_report_written_during_the_pass(self):
        observed = self.now
        read_report = self.mirror._read_bridge_report
        scheduler = self.runtime / "scheduler-status.json"
        ist = timezone(timedelta(hours=5, minutes=30))

        def read(path):
            nonlocal observed
            if path == scheduler:
                observed = self.now + timedelta(seconds=1)
                self._write(scheduler.name, {
                    "schema": "KHATTRI_SCHEDULER_STATUS_V1", "kit_version": "11.45.0",
                    "tick_utc": observed.astimezone(ist).isoformat(),
                })
            return read_report(path)

        clock = mock.Mock(wraps=datetime)
        clock.now.side_effect = lambda tz: observed.astimezone(tz)
        with (mock.patch.object(self.mirror, "datetime", clock),
              mock.patch.object(self.mirror, "_read_bridge_report", side_effect=read)):
            self.assertEqual(self.mirror.main(["--source-dir", str(self.runtime), "--once"]), 0)
        doc = self._doc()
        self.assertEqual(doc["state"], "matching_local_reports")
        self.assertEqual(doc["signals"]["scheduler"]["at_utc"], observed.isoformat())
        self.assertEqual(self._doc(self.receipt)["watcher_utc"], observed.isoformat())

    def test_mismatched_and_future_dated_versions_are_never_current(self):
        self._write("scheduler-status.json", {
            "schema": "KHATTRI_SCHEDULER_STATUS_V1", "kit_version": "11.38.0", "tick_utc": self.now.isoformat(),
        })
        self.assertEqual(self._once(), (0, "local_handoff_version_mismatch"))
        self.assertEqual(self._doc()["state"], "version_mismatch")
        self._write("scheduler-status.json", {
            "schema": "KHATTRI_SCHEDULER_STATUS_V1", "kit_version": "11.45.0", "tick_utc": "2099-01-01T00:00:00+00:00",
        })
        self.assertEqual(self._once(), (0, "local_handoff_waiting_for_matching_reports"))
        self.assertEqual(self._doc()["signals"]["scheduler"]["state"], "unknown")
        self._write("scheduler-status.json", {
            "schema": "KHATTRI_SCHEDULER_STATUS_V1", "kit_version": "11.45.0",
            "tick_utc": self.now.isoformat(),
        })
        self.assertEqual(self._once(), (0, "local_handoff_matching_local_reports"))

    def test_current_versions_do_not_hide_an_old_updater_route(self):
        status = self._doc(self.runtime / "auto-updater-status.json")
        status["sync_dir"] = str(self.old)
        self._write("auto-updater-status.json", status)
        with mock.patch.object(self.mirror, "_audit_update_layout",
                               side_effect=AssertionError("must not audit a different route")):
            self.assertEqual(self._once(), (0, "local_handoff_update_route_unconfirmed"))
        self.assertEqual(self._doc()["update_route"], "not_v1_core_kit")
        self.assertEqual(self._doc()["update_layout_audit"], "not_checked")
        self.assertNotIn(str(self.old), self.target.read_text(encoding="utf-8"))

    def test_automatic_updater_root_discovery_is_not_the_exact_core_feed(self):
        status = self._doc(self.runtime / "auto-updater-status.json")
        status["sync_dir"] = str(self.proof.parent)
        self._write("auto-updater-status.json", status)
        with mock.patch.object(self.mirror, "_audit_update_layout", side_effect=AssertionError("unconfirmed route")):
            self.assertEqual(self._once(), (0, "local_handoff_update_route_unconfirmed"))
        self.assertEqual(self._doc()["update_route"], "whole_v1_home_not_core_feed")

    def test_missing_layout_checker_holds_and_recovers_on_recheck(self):
        with mock.patch.object(self.mirror, "_load_layout_audit", side_effect=ImportError):
            self.assertEqual(self._once(), (0, "local_handoff_update_layout_unconfirmed"))
            self.assertEqual(self._doc()["update_layout_audit"], "layout_checker_unavailable")
            self.assertFalse(self._doc()["release_bytes_verified"])
        self.assertEqual(self._once(), (0, "local_handoff_matching_local_reports"))
        self.assertEqual(list(self.proof.iterdir()), [self.target])

    def test_binding_is_local_review_only_and_cannot_be_silently_replaced(self):
        self.binding.unlink()  # Clear only this fixture's binding.
        args = ["--source-dir", str(self.runtime)]
        self.assertEqual(self.mirror.main(args + ["--once", "--dest-dir", str(self.proof)]), 2)
        self.assertEqual(self._doc(self.receipt)["state"], "destination_not_bound")
        self.assertFalse(self.target.exists())
        self.assertEqual(self.mirror.main(args + ["--bind-dest", str(self.proof)]), 0)
        initial = self.binding.read_bytes()
        self.assertFalse(self.target.exists())
        other = self.folder / "other-mount" / "My Drive" / self.proof.parent.name / self.proof.name
        other.mkdir(parents=True)
        self.roots[:] = [other.parent.parent]
        self.assertEqual(self.mirror.main(args + ["--bind-dest", str(other)]), 1)
        self.assertEqual(self.binding.read_bytes(), initial)
        self.assertEqual(list(other.iterdir()), [])

    def test_replacement_folder_at_same_path_is_not_the_bound_folder(self):
        parked = self.proof.with_name("temp-disconnect")
        self.proof.rename(parked)
        self.proof.mkdir()
        self.assertEqual(self._once(), (2, "bound_destination_changed"))
        self.assertFalse(self.target.exists())
        self.proof.rmdir()
        parked.rename(self.proof)
        self.assertEqual(self._once(), (0, "local_handoff_matching_local_reports"))

    def test_two_release_names_hold_without_selecting_one(self):
        extra = self.core_kit / "KHATTRI-SUPREME-V1.43-Laptop-Kit.zip"
        extra.write_bytes(b"second release name only")
        self.assertEqual(self._once(), (0, "local_handoff_update_layout_unconfirmed"))
        self.assertEqual(self._doc()["update_layout_audit"], "core_feed_zip_missing_or_ambiguous")
        self.assertEqual(extra.read_bytes(), b"second release name only")

    def test_manual_preflight_requires_full_commit_pin_before_inspecting_the_route(self):
        checker = load_kit_module("kit_version.py")
        with mock.patch.object(checker, "audit_v1_home_layout") as audit:
            self.assertEqual(checker.review_v1_home(
                self.runtime.parent, self.proof.parent, version="11.45.0", zip_sha256="2" * 64,
            ), (1, ["V1_HOME_REVIEW_REFUSED reason=main_commit_pin_required"]))
            for pin in ("", "a" * 7, "g" * 40, "b" * 41):
                with self.subTest(pin=pin):
                    self.assertEqual(checker.review_v1_home(
                        self.runtime.parent, self.proof.parent, version="11.45.0",
                        zip_sha256="2" * 64, expected_main_commit=pin,
                    ), (1, ["V1_HOME_REVIEW_REFUSED reason=main_commit_pin_required"]))
            audit.assert_not_called()

    def test_manual_preflight_still_requires_the_exact_requested_trio(self):
        checker = load_kit_module("kit_version.py")
        home = self.proof.parent
        with mock.patch.object(checker, "review_update_source", return_value=(0, [])) as pinned:
            self.assertEqual(checker.review_v1_home(
                self.runtime.parent, home, version="11.43.0", zip_sha256="1" * 64,
                expected_main_commit="a" * 40,
            ), (1, ["V1_HOME_REVIEW_REFUSED reason=unexpected_core_feed_entries"]))
            pinned.assert_not_called()
            self.assertEqual(checker.review_v1_home(
                self.runtime.parent, home, version="11.45.0", zip_sha256="2" * 64,
                expected_main_commit="a" * 40,
            )[0], 0)
            pinned.assert_called_once_with(self.runtime.parent, self.core_kit, version="11.45.0",
                                           zip_sha256="2" * 64, verify_readme=True,
                                           expected_main_commit="a" * 40)

    def test_absent_folder_preserves_old_and_never_creates_fallback(self):
        self.proof.rmdir()
        self.assertEqual(self._once(), (2, "v1_proof_folder_missing"))
        self.assertIsNone(self._doc(self.receipt)["local_handoff_utc"])
        self.assertFalse((self.root / "runtime").exists())
        self.assertFalse(self.proof.exists())
        self.assertEqual(list(self.old.iterdir()), [self.old_result])

    def test_linked_proof_folder_is_refused(self):
        other = self.folder / "not-the-proof-folder"
        self.proof.rename(other)
        try:
            self.proof.symlink_to(other, target_is_directory=True)
        except OSError:
            self.skipTest("test environment does not allow directory symlinks")
        self.assertEqual(self._once(), (2, "linked_or_invalid_v1_proof_folder"))
        self.assertEqual(list(other.iterdir()), [])

    def test_duplicate_report_keys_cannot_hide_a_version_mismatch(self):
        (self.runtime / "scheduler-status.json").write_text(
            '{"schema":"KHATTRI_SCHEDULER_STATUS_V1","kit_version":"11.38.0",'
            f'"kit_version":"11.45.0","tick_utc":"{self.now.isoformat()}"}}', encoding="utf-8",
        )
        self.assertEqual(self._once(), (0, "local_handoff_waiting_for_matching_reports"))
        self.assertIsNone(self._doc()["signals"]["scheduler"]["version"])

    def test_multiple_v1_homes_refused_even_if_one_lacks_a_proof_folder(self):
        second = self.folder / "another-mount" / "My Drive"
        (second / "KHATTRI SUPREME V1").mkdir(parents=True)
        self.roots.append(second)
        self.assertEqual(self._once(), (2, "multiple_v1_homes"))
        self.assertFalse(self.target.exists())

    def test_conflicts_never_overwritten_or_duplicated(self):
        conflict = self.proof / "SYSTEM-MANIFEST (1).json"
        conflict.write_bytes(b"preserve this earlier copy")
        self.assertEqual(self._once(), (1, "status_name_conflict"))
        self.assertEqual(conflict.read_bytes(), b"preserve this earlier copy")
        self.assertFalse(self.target.exists())
        conflict.unlink()  # Fixture only.
        self.target.write_bytes(b"{\"schema\": \"another-writer\"}")
        self.assertEqual(self._once(), (1, "unknown_status_owner"))
        self.assertEqual(self._doc()["schema"], "another-writer")

    def test_halt_markers_leave_the_last_status_unchanged(self):
        self.assertEqual(self._once()[0], 0)
        before = self.target.read_bytes()
        app = self.runtime.parent / "app"
        app.mkdir()
        for flag in (app / "STOP", app / "PAUSE.flag", self.runtime / "SECURITY-HALT.flag",
                     self.runtime / "ROLLBACK-REQUESTED.flag"):
            with self.subTest(flag=flag.name):
                flag.touch()
                self.assertEqual(self._once(), (2, "paused"))
                self.assertIsNone(self._doc(self.receipt)["local_handoff_utc"])
                self.assertEqual(self.target.read_bytes(), before)
                flag.unlink()  # Fixture only.

    def test_busy_drive_file_remains_intact_and_the_next_pass_retries(self):
        self.assertEqual(self._once()[0], 0)
        original = self.target.read_bytes()
        worker = self._doc(self.runtime / "heartbeat.json")
        worker["ok"] = False
        self._write("heartbeat.json", worker)
        replace = self.mirror.os.replace

        def busy(source, target):
            if target == self.target:
                raise PermissionError("Drive is temporarily busy")
            return replace(source, target)

        with mock.patch.object(self.mirror.os, "replace", side_effect=busy):
            self.assertEqual(self._once(), (2, "handoff_unavailable"))
        self.assertIsNone(self._doc(self.receipt)["local_handoff_utc"])
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(list(self.proof.iterdir()), [self.target])
        self.assertEqual(self._once(), (0, "local_handoff_waiting_for_matching_reports"))
        self.assertEqual(list(self.proof.iterdir()), [self.target])

    def test_detector_does_not_create_watcher_artifacts(self):
        self.assertEqual(self.mirror.main(["--detect-only"]), 0)
        self.assertFalse(self.receipt.exists())
        self.assertFalse((self.runtime / self.mirror.BRIDGE_LOCK).exists())
        self.assertFalse(self.target.exists())

    def test_watcher_retries_after_drive_disconnect_and_resumes_one_file(self):
        self.assertEqual(self._once()[0], 0)
        original = self.target.read_bytes()
        other = self.folder / "other-mount" / "My Drive" / self.proof.parent.name / self.proof.name
        other.mkdir(parents=True)
        self.roots.clear()
        seen = []

        def wait(seconds):
            self.assertEqual(seconds, 30)  # No spin or wait beyond proof cadence.
            seen.append(self._doc(self.receipt)["state"])
            self.assertEqual(list(other.iterdir()), [])
            if len(seen) == 1:
                self.roots.append(other.parent.parent)
            elif len(seen) == 2:
                self.roots[:] = [self.root]
            else:
                self.assertEqual(list(self.proof.iterdir()), [self.target])
                self.assertEqual(self.target.read_bytes(), original)
                raise KeyboardInterrupt

        with mock.patch.object(self.mirror.time, "sleep", side_effect=wait):
            self.assertEqual(self.mirror.main([
                "--source-dir", str(self.runtime), "--watch", "--interval", "60",
            ]), 0)
        self.assertEqual(seen, ["v1_home_missing", "bound_destination_changed",
                                "local_handoff_matching_local_reports"])

    def test_watch_rechecks_split_feed_without_nag_or_touching_release_bytes(self):
        home = self.proof.parent
        loose = home / "SHA256-KHATTRI-SUPREME-V1.42.txt"
        loose.write_bytes(b"old loose companion")
        archived = self.history / "keep-old-evidence.txt"
        archived.write_bytes(b"history unchanged")
        before_binding = self.binding.read_bytes()
        states = []
        iterdir, open_path = Path.iterdir, Path.open

        def check_entries(path):
            self.assertIn(path, (home, self.core_kit, self.proof))
            return iterdir(path)

        def check_open(path, *args, **kwargs):
            self.assertNotIn(path.parent, (home, self.core_kit, self.history))
            return open_path(path, *args, **kwargs)

        def tick(seconds):
            self.assertEqual(seconds, 30)
            report = self._doc()
            states.append((report["state"], report.get("update_layout_audit")))
            self.assertFalse(report["publish_authorized"])
            self.assertFalse(report["provider_delivery_verified"])
            self.assertEqual(report["uploads_performed"], 0)
            if len(states) == 2:
                self.assertTrue(loose.exists())
                # Simulate the reviewed layout returning. The watcher itself
                # never moves, deletes or repairs a kit or archived file.
                loose.rename(self.history / loose.name)
            if len(states) == 3:
                raise KeyboardInterrupt

        with (mock.patch.object(Path, "iterdir", check_entries),
              mock.patch.object(Path, "open", check_open),
              mock.patch.object(self.mirror.time, "sleep", side_effect=tick),
              mock.patch("builtins.print") as console):
            self.assertEqual(self.mirror.main([
                "--source-dir", str(self.runtime), "--watch",
            ]), 0)
        self.assertEqual(states, [
            ("update_layout_unconfirmed", "release_outside_core_feed"),
            ("update_layout_unconfirmed", "release_outside_core_feed"),
            ("matching_local_reports", "single_core_trio_names_only"),
        ])
        self.assertEqual([call.args[0] for call in console.call_args_list], [
            "V1_BRIDGE_STATUS state=local_handoff_update_layout_unconfirmed",
            "V1_BRIDGE_STATUS state=local_handoff_matching_local_reports",
        ])
        self.assertEqual(self.binding.read_bytes(), before_binding)
        self.assertEqual(archived.read_bytes(), b"history unchanged")
        self.assertEqual((self.history / loose.name).read_bytes(), b"old loose companion")
        self.assertEqual(list(self.proof.iterdir()), [self.target])

    def test_second_local_watcher_refuses_concurrent_write(self):
        with self.mirror._bridge_writer(self.runtime):
            self.assertEqual(self.mirror.main(["--source-dir", str(self.runtime), "--once"]), 2)
        self.assertFalse(self.target.exists())
        self.assertEqual(self.mirror.main(["--source-dir", str(self.runtime), "--once"]), 0)

    def test_different_local_kit_cannot_take_over_status_file(self):
        self.assertEqual(self._once()[0], 0)
        before = self.target.read_bytes()
        second_runtime = self.folder / "another-kit" / "runtime"
        second_runtime.mkdir(parents=True)
        self.assertEqual(self.mirror._bind_bridge_dest(second_runtime, self.proof)[0], 0)
        self.assertEqual(self.mirror._bridge_pass(second_runtime, None, self.now), (1, "unknown_status_owner"))
        self.assertEqual(self.target.read_bytes(), before)

    def test_historical_helper_refuses_to_create_missing_destination(self):
        # No fallback even if an old caller still imports the retired API.
        self.assertEqual(self.mirror.detect_dest(), (None, "no_existing_runtime_target"))
        fallback = self.root / "runtime"
        self.assertEqual(self.mirror.mirror_once(self.runtime, fallback)[0], 1)
        self.assertFalse(fallback.exists())

    def test_override_cannot_select_legacy_folder(self):
        self.assertEqual(self.mirror._bridge_pass(self.runtime, self.old, self.now),
                         (1, "destination_not_canonical"))
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.old.iterdir()), [self.old_result])


class CanonicalUpdateReviewTests(unittest.TestCase):
    VERSION = "11.44.0"
    COMMIT = "b" * 40

    @classmethod
    def setUpClass(cls):
        cls.kit_version = load_kit_module("kit_version.py")
        cls.builder = load_builder()
        cls.build_tmp = tempfile.TemporaryDirectory(prefix="canonical-release-")
        cls.addClassCleanup(cls.build_tmp.cleanup)
        # A clean synthetic fixture has its own internally matching source
        # pin. This does not make the fake SHA a releasable GitHub commit.
        with (mock.patch.object(cls.builder, "_git_dirty", return_value=False),
              mock.patch.object(cls.builder, "_git_head", return_value=cls.COMMIT)):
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
        # A different candidate belongs in a different scratch folder; the
        # builder deliberately refuses to replace the prior fixture trio.
        dirty_dir = self.sync.parent / "dirty-only"
        with mock.patch.object(self.builder, "_git_dirty", return_value=True):
            dirty = self.builder.build(
                kit_source=KIT_SOURCE, version=self.VERSION, main_commit=self.COMMIT,
                notes="scratch build", timestamp=FIXED_TS, out_dir=dirty_dir)
        rc, notes = self.kit_version.review_update_source(
            self.installed, dirty_dir, version=self.VERSION, zip_sha256=dirty["zip_sha256"])
        self.assertEqual(rc, 1)
        self.assertIn("reason=candidate_manifest_not_clean_or_version_mismatch", notes[0])

    def test_matching_hash_does_not_hide_duplicate_manifest_fields(self):
        prefix = "KHATTRI-SUPREME-V1/"
        member = "VERSION.json"
        embedded_index = self.kit_version.SHA_INDEX_NAME
        candidate = self.sync.parent / "ambiguous-manifest"
        candidate.mkdir()
        rebuilt_zip = candidate / self.zip.name
        with zipfile.ZipFile(self.zip) as source:
            raw = source.read(prefix + member).lstrip()
            self.assertTrue(raw.startswith(b"{"))
            ambiguous = b'{"tree_dirty":true,' + raw[1:]
            # A naïve last-key-wins parser would discard the dirty value.
            self.assertIs(json.loads(ambiguous)["tree_dirty"], False)
            updated_index = "\n".join(
                (f"{hashlib.sha256(ambiguous).hexdigest()}  {member}"
                 if line.endswith(f"  {member}") else line)
                for line in self.companion.read_text(encoding="utf-8").splitlines()
            ).encode("utf-8") + b"\n"
            (candidate / self.companion.name).write_bytes(updated_index)
            replaced = {prefix + member: ambiguous, prefix + embedded_index: updated_index}
            with zipfile.ZipFile(rebuilt_zip, "x", compression=zipfile.ZIP_DEFLATED) as target:
                for name in source.namelist():
                    target.writestr(name, replaced[name] if name in replaced else source.read(name))
        rc, notes = self.kit_version.review_update_source(
            self.installed, candidate, version=self.VERSION,
            zip_sha256=hashlib.sha256(rebuilt_zip.read_bytes()).hexdigest(), expected_main_commit=self.COMMIT,
        )
        self.assertEqual(rc, 1)
        self.assertIn("reason=candidate_manifest_duplicate_field", notes[0])

    def test_matching_release_hash_does_not_hide_a_missing_shipped_policy(self):
        member = "app/config/operator-command-contract.json"
        prefix = "KHATTRI-SUPREME-V1/"
        candidate = self.sync.parent / "missing-shipped-policy"
        candidate.mkdir()
        candidate_zip = candidate / self.zip.name
        lines = self.companion.read_text(encoding="utf-8").splitlines(keepends=True)
        index = "".join(line for line in lines if not line.rstrip("\n").endswith(f"  {member}")).encode()
        self.assertEqual(len(index.splitlines()), len(lines) - 1)
        (candidate / self.companion.name).write_bytes(index)
        with (zipfile.ZipFile(self.zip) as source,
              zipfile.ZipFile(candidate_zip, "x", compression=zipfile.ZIP_DEFLATED) as target):
            for name in source.namelist():
                if name != prefix + member:
                    data = index if name == prefix + self.kit_version.SHA_INDEX_NAME else source.read(name)
                    target.writestr(name, data)
        rc, notes = self.kit_version.review_update_source(
            self.installed, candidate, version=self.VERSION,
            zip_sha256=hashlib.sha256(candidate_zip.read_bytes()).hexdigest(),
            expected_main_commit=self.COMMIT,
        )
        self.assertEqual(rc, 1)
        self.assertIn("reason=required_policy_member_missing", notes[0])

    def test_duplicate_index_entry_refused(self):
        before = self.companion.read_bytes()
        self.companion.write_bytes(before + before.splitlines(keepends=True)[0])
        rc, notes = self._review()
        self.assertEqual(rc, 1)
        self.assertIn("reason=index_entry_invalid_or_duplicate", notes[0])

    def test_same_version_legacy_alias_refused_but_old_archive_preserved(self):
        history = self.sync / "09-VERSION-HISTORY"
        history.mkdir()
        minor = self.VERSION.split(".")[1]
        alias = history / f"Khattri-Sovereign-Core-v11.{minor}-Laptop-Kit.zip"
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

    def _v1_layout(self):
        home = self.sync.parent.resolve() / "My Drive" / "KHATTRI SUPREME V1"
        core = home / "01-CORE-KIT"
        core.mkdir(parents=True)
        (home / "03-RUNTIME-PROOF").mkdir()
        (home / "09-VERSION-HISTORY").mkdir()
        for key in ("zip", "companion", "readme"):
            source = Path(self.release[key])
            shutil.copyfile(source, core / source.name)
        return home, core

    def _review_home(self, home, *, expected_main_commit=None):
        return self.kit_version.review_v1_home(
            self.installed, home, version=self.VERSION, zip_sha256=self.release["zip_sha256"],
            expected_main_commit=self.COMMIT if expected_main_commit is None else expected_main_commit)

    def test_v1_home_rejects_exact_bytes_with_a_different_reviewed_main_commit(self):
        home, core = self._v1_layout()
        different_commit = ("a" if not self.COMMIT.startswith("a") else "b") * 40
        before = {path: path.read_bytes() for path in core.iterdir()}
        rc, notes = self._review_home(home, expected_main_commit=different_commit)
        self.assertEqual(rc, 1)
        self.assertIn("reason=candidate_main_commit_mismatch", notes[0])
        self.assertEqual(self._review_home(home)[0], 0)
        self.assertEqual({path: path.read_bytes() for path in core.iterdir()}, before)
        self.assertEqual(list((home / "03-RUNTIME-PROOF").iterdir()), [])

    def test_v1_home_cli_checks_exact_trio_and_never_enumerates_history(self):
        home, core = self._v1_layout()
        history = home / "09-VERSION-HISTORY"
        preserved = history / self.zip.name
        preserved.write_bytes(b"old revision and test evidence")
        before = {p: p.read_bytes() for p in (*core.iterdir(), preserved, self.manifest)}
        iterdir = Path.iterdir

        def bounded(path):
            self.assertIn(path, (home, core))
            return iterdir(path)

        with mock.patch.object(Path, "iterdir", bounded), mock.patch("builtins.print") as output:
            self.assertEqual(self.kit_version.main([
                "--kit-root", str(self.installed), "--review-v1-home", str(home),
                "--expect-version", self.VERSION, "--release-sha256", self.release["zip_sha256"],
                "--expect-main-commit", self.COMMIT,
            ]), 0)
        report = output.call_args_list[-1].args[0]
        self.assertIn("V1_HOME_REVIEW_ONLY feed=01-CORE-KIT proof=03-RUNTIME-PROOF", report)
        self.assertIn("history=09-VERSION-HISTORY history_contents_verified=false", report)
        self.assertIn("release_commit_matches_pin=true installed_bytes_verified=false", report)
        self.assertIn("updater_changed=false provider_delivery_verified=false", report)
        self.assertTrue(all(p.read_bytes() == data for p, data in before.items()))
        self.assertEqual(list((home / "03-RUNTIME-PROOF").iterdir()), [])

    def _installed_v1_layout(self, populate=True):
        home, core = self._v1_layout()
        installed = home.parents[1] / "Khattri-Supreme-V1" / "CORE-LIVE" / "KHATTRI-SUPREME-V1"
        installed.mkdir(parents=True)
        policies = tuple(f"app/{rel}" for rel in self.builder.MIRRORED_POLICY_RELS)
        files = (*self.kit_version.APP_FILES, "VERSION.json", "app/scripts/kit_version.py",
                 "app/scripts/laptop_24x7_worker.py", "app/scripts/telegram_status_notifier.py", *policies)
        if populate:
            with zipfile.ZipFile(self.release["zip"]) as archive:
                for name in files:
                    path = installed / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.read(f"KHATTRI-SUPREME-V1/{name}"))
        return home, core, installed, files

    def _verify_installation(self, installed, home, *, commit=None):
        return self.kit_version.verify_installed_v1_home(
            installed, home, version=self.VERSION, zip_sha256=self.release["zip_sha256"],
            expected_main_commit=self.COMMIT if commit is None else commit)

    def _bridge_readback_fixture(self):
        home, core, installed, _files = self._installed_v1_layout()
        runtime = installed / "runtime"
        runtime.mkdir()
        mirror = load_kit_module("laptop_runtime_mirror.py")
        patch = mock.patch.object(mirror, "candidate_roots", return_value=[home.parent])
        patch.start()
        self.addCleanup(patch.stop)
        proof = home / mirror.BRIDGE_PROOF_DIR
        now = datetime.now(timezone.utc).replace(microsecond=0)
        stamp = now.isoformat()
        for name, body in {
            "heartbeat.json": {"schema_version": 11, "ok": True, "updated_at_utc": stamp,
                               "sidecar_epoch": {"version": self.VERSION}, "publish_authorized": False},
            "scheduler-status.json": {"schema": "KHATTRI_SCHEDULER_STATUS_V1",
                                      "tick_utc": stamp, "kit_version": self.VERSION,
                                      "publish_authorized": False},
            "auto-updater-status.json": {"schema": "KHATTRI_AUTO_UPDATER_STATUS_V1",
                                         "updated_utc": stamp, "current_version": self.VERSION,
                                         "publish_authorized": False,
                                         "mode": "watch", "decision": "up_to_date", "sync_dir": str(core)},
        }.items():
            (runtime / name).write_text(json.dumps(body), encoding="utf-8")
        cli = ["--source-dir", str(runtime), "--bind-dest", str(proof)]
        pins = ["--expect-version", self.VERSION, "--expect-main-commit", self.COMMIT,
                "--release-sha256", self.release["zip_sha256"]]
        return mirror, runtime, proof, now, cli, pins

    def test_windows_receipt_refuses_other_os_before_reading_any_route(self):
        m = load_kit_module("laptop_runtime_mirror.py")
        with (mock.patch.object(m, "_native_windows", return_value=False),
              mock.patch.object(m, "detect_bridge_dest", side_effect=AssertionError("cannot inspect a route")),
              mock.patch.object(m, "_bridge_writer", side_effect=AssertionError("cannot be a writer")),
              mock.patch("builtins.print") as output):
            rc = m.main(["--capture-windows-receipt", "--expect-version", self.VERSION,
                         "--expect-main-commit", self.COMMIT, "--release-sha256", self.release["zip_sha256"]])
        self.assertEqual(rc, 2)
        doc = json.loads(output.call_args.args[0])
        self.assertEqual(doc["state"], "native_windows_required")
        self.assertIsNone(doc[m.WINDOWS_RUN_FIELD])
        self.assertFalse(doc["files_written"])

    def test_fixture_windows_run_correlates_exact_bytes_across_provider_algorithms(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        target = proof / m.BRIDGE_PROOF_FILE
        with mock.patch.object(m, "_native_windows", return_value=True):
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
            raw = target.read_bytes()
            report = json.loads(raw)
            run_id = report[m.WINDOWS_RUN_FIELD]
            self.assertRegex(run_id, r"^win-[0-9a-f]{32}$")
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
            self.assertEqual(target.read_bytes(), raw)
            with (mock.patch.object(m, "_bridge_writer", side_effect=AssertionError("capture must not lock or write")),
                  mock.patch.object(m, "_replace_bridge_report", side_effect=AssertionError("capture must not write")),
                  mock.patch("builtins.print") as output):
                self.assertEqual(m.main(["--capture-windows-receipt", "--source-dir", str(runtime), *pins]), 0)
            captured = json.loads(output.call_args.args[0])
        digest = hashlib.sha256(raw)
        self.assertEqual(captured["receipt_sha256"], digest.hexdigest())
        self.assertEqual(captured[m.WINDOWS_RUN_FIELD], run_id)
        self.assertEqual(captured["state"], "native_observer_readback_only")
        for flag in ("files_written", "device_identity_verified", "process_identity_verified",
                     "provider_delivery_verified", "live_deployment_verified", "publish_authorized"):
            self.assertFalse(captured[flag])
        common = ["--review-proof", str(target), *pins, "--provider-modified-utc", now.isoformat(),
                  "--expect-windows-run-id", run_id, "--expect-local-receipt-sha256", digest.hexdigest()]
        for option, metadata in (("--receipt-sha256", digest.hexdigest()),
                                 ("--receipt-dropbox-content-hash", hashlib.sha256(digest.digest()).hexdigest())):
            with self.subTest(option=option), mock.patch("builtins.print") as output:
                self.assertEqual(m.main(common + [option, metadata]), 0)
                self.assertIn("windows_run_id_matches=true local_capture_matches=true", output.call_args.args[0])
        expected = captured["release"]
        block = hashlib.sha256(digest.digest()).hexdigest()
        self.assertEqual(m._review_bridge_proof(target, expected, block, now.isoformat(), now),
                         (1, "receipt_hash_mismatch"))
        self.assertEqual(m._review_bridge_proof(target, expected, digest.hexdigest(), now.isoformat(), now,
                                                expected_windows_run_id="win-" + "0" * 32),
                         (1, "windows_observer_run_id_mismatch"))
        self.assertEqual(m._review_bridge_proof(target, expected, None, now.isoformat(), now,
                                                receipt_dropbox_content_hash=block,
                                                expected_windows_run_id=run_id,
                                                expected_local_receipt_sha256="0" * 64),
                         (1, "local_capture_hash_mismatch"))
        self.assertEqual(target.read_bytes(), raw)

    def test_native_capture_does_not_mint_missing_id_or_bypass_stop(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        pin = m.parse_args(cli + pins).release_pin
        target = proof / m.BRIDGE_PROOF_FILE
        with mock.patch.object(m, "_native_windows", return_value=False):
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
        raw = target.read_bytes()
        with mock.patch.object(m, "_native_windows", return_value=True):
            rc, doc = m._capture_windows_receipt(str(runtime), pin)
            self.assertEqual((rc, doc["state"]), (2, "windows_observer_run_id_missing_or_invalid"))
            self.assertIsNone(doc[m.WINDOWS_RUN_FIELD])
            (runtime / "PAUSE.flag").touch(exist_ok=False)
            rc, doc = m._capture_windows_receipt(str(runtime), pin)
            self.assertEqual((rc, doc["state"]), (2, "paused"))
        self.assertEqual(target.read_bytes(), raw)

    def test_native_watcher_withholds_run_id_when_publisher_boundary_unconfirmed(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        worker_path = runtime / "heartbeat.json"
        heartbeat = json.loads(worker_path.read_bytes())
        heartbeat["publish_authorized"] = True
        worker_path.write_text(json.dumps(heartbeat), encoding="utf-8")
        with mock.patch.object(m, "_native_windows", return_value=True):
            self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_publisher_boundary_unconfirmed"))
        proof_doc = json.loads((proof / m.BRIDGE_PROOF_FILE).read_bytes())
        self.assertNotIn(m.WINDOWS_RUN_FIELD, proof_doc)
        self.assertFalse(proof_doc["release_bytes_verified"])
        self.assertFalse(proof_doc["publish_authorized"])

    def test_capture_crash_log_path_is_read_only(self):
        m = load_kit_module("laptop_runtime_mirror.py")
        argv = ["--capture-windows-receipt", "--expect-version", self.VERSION,
                "--expect-main-commit", self.COMMIT, "--release-sha256", self.release["zip_sha256"]]
        with (mock.patch.object(m, "_local_runtime") as local,
              mock.patch.object(m, "_replace_bridge_report") as writer,
              mock.patch.object(m, "_capture_windows_receipt", side_effect=RuntimeError("fixture"))):
            self.assertEqual(m._guarded_main(argv), 1)
        local.assert_not_called()
        writer.assert_not_called()

    def test_pinned_bridge_round_trip_refuses_drift_and_can_recover(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        binding = runtime / m.BRIDGE_BINDING
        target = proof / m.BRIDGE_PROOF_FILE
        self.assertEqual(m.main(cli), 0)
        first = json.loads(binding.read_bytes())
        self.assertEqual(m.main(cli + pins), 0)
        self.assertEqual(list(proof.iterdir()), [])
        pinned = binding.read_bytes()
        self.assertEqual(json.loads(pinned)["writer_id"], first["writer_id"])
        bad_pins = pins[:-1] + ["1" * 64]
        self.assertEqual(m.main(cli + bad_pins), 1)
        self.assertEqual(binding.read_bytes(), pinned)
        self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_pinned_local_reports_match"))
        report = json.loads(target.read_bytes())
        self.assertTrue(report["release_bytes_verified"])
        self.assertEqual(report["installed_readback"]["release_sha256"], self.release["zip_sha256"])
        self.assertFalse(report["provider_delivery_verified"])
        self.assertFalse(report["remote_device_access"])
        self.assertFalse(report["publish_authorized"])
        path = runtime.parent / "app/scripts/core_supervisor.py"
        original = path.read_bytes()
        path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_installed_readback_unconfirmed"))
        self.assertFalse(json.loads(target.read_bytes())["release_bytes_verified"])
        path.write_bytes(original)
        self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_pinned_local_reports_match"))
        self.assertEqual(list(proof.iterdir()), [target])
        self.assertEqual(binding.read_bytes(), pinned)

    def test_bridge_proof_review_binds_provider_bytes_and_never_refreshes_a_stale_signal(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        target = proof / m.BRIDGE_PROOF_FILE
        self.assertEqual(m.main(cli + pins), 0)
        self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
        payload = target.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        metadata = ["--provider-modified-utc", now.isoformat(), "--receipt-sha256", digest]
        review = ["--review-proof", str(target), *pins, *metadata]
        with (mock.patch.object(m, "_local_runtime", side_effect=AssertionError("proof review is offline")),
              mock.patch.object(m, "_replace_bridge_report", side_effect=AssertionError("no writes")),
              mock.patch("builtins.print") as output):
            self.assertEqual(m.main(review), 0)
            self.assertIn("state=fresh_pinned_report", output.call_args.args[0])
            self.assertIn("device_identity_verified=false", output.call_args.args[0])
            self.assertIn("publish_authorized=false", output.call_args.args[0])
            self.assertEqual(m.main(review[:-1] + ["2" * 64]), 1)
            self.assertIn("state=receipt_hash_mismatch", output.call_args.args[0])
        self.assertEqual(target.read_bytes(), payload)
        pin = {"version": self.VERSION, "main_commit": self.COMMIT,
               "release_sha256": self.release["zip_sha256"]}
        later = now + timedelta(minutes=5)
        self.assertEqual(m._review_bridge_proof(target, pin, digest, later.isoformat(), later),
                         (1, "receipt_not_fresh"))
        report = json.loads(payload)
        report["installed_readback"]["checked_utc"] = later.isoformat()
        target.write_text(json.dumps(report), encoding="utf-8")
        self.assertEqual(m._review_bridge_proof(target, pin, hashlib.sha256(target.read_bytes()).hexdigest(),
                                                later.isoformat(), later),
                         (1, "runtime_signals_not_current"))

    def test_pinned_readback_refuses_a_late_conflict_or_stop(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        readback = m._readback_matches
        conflict = proof / "SYSTEM-MANIFEST (1).json"
        stop = runtime / "STOP"
        for marker, expected in ((conflict, (1, "status_name_conflict")), (stop, (2, "paused"))):
            with self.subTest(marker=marker.name):
                def interrupted(*args):
                    self.assertTrue(readback(*args))
                    marker.write_bytes(b"fixture activity during a comparison")
                    return True

                with mock.patch.object(m, "_readback_matches", side_effect=interrupted):
                    self.assertEqual(m._bridge_pass(runtime, None, now), expected)
                self.assertFalse((proof / m.BRIDGE_PROOF_FILE).exists())
                self.assertEqual(marker.read_bytes(), b"fixture activity during a comparison")
                marker.unlink()  # Fixture cleanup only.

    def test_pinned_readback_rechecks_trio_if_a_loose_release_arrives_mid_pass(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        readback = m._readback_matches
        loose = proof.parent / "SHA256-KHATTRI-SUPREME-V1.42.txt"

        def split_layout(*args):
            self.assertTrue(readback(*args))
            loose.write_bytes(b"fixture conflict landed during comparison")
            return True

        with mock.patch.object(m, "_readback_matches", side_effect=split_layout):
            self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_update_layout_unconfirmed"))
        report = json.loads((proof / m.BRIDGE_PROOF_FILE).read_bytes())
        self.assertEqual(report["update_layout_audit"], "release_outside_core_feed")
        self.assertFalse(report["release_bytes_verified"])
        self.assertEqual(loose.read_bytes(), b"fixture conflict landed during comparison")

    def test_watcher_does_not_publish_a_match_if_clock_changes_or_reports_expire_mid_pass(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        readback = m._readback_matches
        scheduler = runtime / "scheduler-status.json"
        report = json.loads(scheduler.read_bytes())
        report["tick_utc"] = (now - timedelta(seconds=119)).isoformat()
        scheduler.write_text(json.dumps(report), encoding="utf-8")
        for elapsed, state in ((2, "waiting_for_matching_reports"), (-2, "installed_readback_time_unconfirmed")):
            with self.subTest(elapsed=elapsed):
                observed = now

                def slow_readback(*args):
                    nonlocal observed
                    self.assertTrue(readback(*args))
                    observed = now + timedelta(seconds=elapsed)
                    return True

                clock = mock.Mock(wraps=datetime)
                clock.now.side_effect = lambda tz: observed.astimezone(tz)
                with (mock.patch.object(m, "datetime", clock),
                      mock.patch.object(m, "_readback_matches", side_effect=slow_readback)):
                    self.assertEqual(m.main(["--source-dir", str(runtime), "--once"]), 0)
                summary = json.loads((proof / m.BRIDGE_PROOF_FILE).read_bytes())
                self.assertEqual(summary["state"], state)
                self.assertFalse(summary["release_bytes_verified"])
                self.assertNotIn("checked_utc", summary["installed_readback"])

    def test_review_uses_time_after_reading_and_reports_clock_order_failures_separately(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
        target = proof / m.BRIDGE_PROOF_FILE
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        expected_pin = {"version": self.VERSION, "main_commit": self.COMMIT,
                        "release_sha256": self.release["zip_sha256"]}
        ist = timezone(timedelta(hours=5, minutes=30))
        self.assertEqual(m._review_bridge_proof(target, expected_pin, digest, now.astimezone(ist).isoformat(),
                                                now + timedelta(seconds=90)), (0, "fresh_pinned_report"))
        self.assertEqual(m._review_bridge_proof(target, expected_pin, digest, now.replace(tzinfo=None).isoformat(),
                                                now), (1, "receipt_input_invalid"))
        self.assertEqual(m._review_bridge_proof(target, expected_pin, digest,
                                                (now + timedelta(seconds=1)).isoformat(), now),
                         (1, "provider_time_ahead"))
        self.assertEqual(m._review_bridge_proof(target, expected_pin, digest,
                                                (now - timedelta(seconds=1)).isoformat(), now),
                         (1, "provider_time_precedes_readback"))
        observed = now + timedelta(seconds=89)
        read_bytes = m._read_bridge_bytes

        def slow_receipt(path):
            nonlocal observed
            observed = now + timedelta(seconds=91)
            return read_bytes(path)

        clock = mock.Mock(wraps=datetime)
        clock.now.side_effect = lambda tz: observed.astimezone(tz)
        with (mock.patch.object(m, "datetime", clock),
              mock.patch.object(m, "_read_bridge_bytes", side_effect=slow_receipt),
              mock.patch("builtins.print") as output):
            self.assertEqual(m.main(["--review-proof", str(target), *pins,
                                     "--receipt-sha256", digest, "--provider-modified-utc", now.isoformat()]), 1)
            self.assertIn("state=receipt_not_fresh", output.call_args.args[0])

    def test_bridge_proof_does_not_treat_updater_refusal_as_pinned_match(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self.assertEqual(m.main(cli + pins), 0)
        updater = runtime / "auto-updater-status.json"
        doc = json.loads(updater.read_bytes())
        doc["decision"] = "refused"
        updater.write_text(json.dumps(doc), encoding="utf-8")
        with mock.patch.object(m, "_readback_matches", side_effect=AssertionError("updater has not settled")):
            self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_updater_attention"))
        report = json.loads((proof / m.BRIDGE_PROOF_FILE).read_bytes())
        self.assertFalse(report["release_bytes_verified"])
        self.assertEqual(report["installed_readback"]["state"], "not_checked")

    def test_installed_v1_cli_checks_exact_code_without_enumerating_installed_or_private_data(self):
        home, core, installed, files = self._installed_v1_layout()
        private = installed / "app/.secure/fixture.key"
        private.parent.mkdir()
        private.write_bytes(b"never read outside the fixed comparison set")
        local_settings = installed / "app/config/fixture-local-settings.json"
        local_settings.write_bytes(b"not a shipped policy; never open")
        originals = {installed / name: (installed / name).read_bytes() for name in files}
        originals.update({path: path.read_bytes() for path in core.iterdir()})
        open_file, iterdir, open_fd = Path.open, Path.iterdir, os.open
        opened_install_files = []

        def bounded_open(path, *args, **kwargs):
            self.assertIn(path, originals)
            return open_file(path, *args, **kwargs)

        def bounded_descriptor(path, flags):
            self.assertIn(path, originals)
            self.assertIn(installed, path.parents)
            self.assertEqual(flags & (os.O_WRONLY | os.O_RDWR), os.O_RDONLY)
            opened_install_files.append(path)
            return open_fd(path, flags)

        def bounded_listing(path):
            self.assertIn(path, (home, core))
            return iterdir(path)

        with (mock.patch.object(Path, "open", bounded_open),
              mock.patch.object(os, "open", bounded_descriptor),
              mock.patch.object(Path, "iterdir", bounded_listing),
              mock.patch("builtins.print") as output):
            self.assertEqual(self.kit_version.main([
                "--verify-installed-v1-home", str(home), "--kit-root", str(installed),
                "--expect-version", self.VERSION, "--expect-main-commit", self.COMMIT,
                "--release-sha256", self.release["zip_sha256"],
            ]), 0)
        self.assertIn("V1_INSTALLED_FILES_MATCH", output.call_args_list[0].args[0])
        self.assertCountEqual(opened_install_files, [installed / name for name in files])
        boundary = output.call_args_list[-1].args[0]
        for flag in ("scope=fixed_kit_files", "updater_changed=false", "live_runtime_verified=false",
                     "device_identity_verified=false", "provider_delivery_verified=false",
                     "publish_authorized=false"):
            self.assertIn(flag, boundary)
        self.assertTrue(all(path.read_bytes() == data for path, data in originals.items()))
        self.assertEqual(private.read_bytes(), b"never read outside the fixed comparison set")
        self.assertEqual(local_settings.read_bytes(), b"not a shipped policy; never open")
        self.assertEqual(list((home / "03-RUNTIME-PROOF").iterdir()), [])
        self.assertIn("reason=candidate_not_newer", self.kit_version.review_v1_home(
            installed, home, version=self.VERSION, zip_sha256=self.release["zip_sha256"],
            expected_main_commit=self.COMMIT)[1][0])

    def test_installed_v1_refuses_drift_even_if_manifest_and_version_match(self):
        home, _core, installed, _files = self._installed_v1_layout()
        policies = tuple(f"app/{rel}" for rel in self.builder.MIRRORED_POLICY_RELS)
        for rel in ("app/scripts/auto_updater.py", "app/scripts/laptop_24x7_worker.py",
                    "app/scripts/telegram_status_notifier.py", "VERSION.json", *policies):
            with self.subTest(path=rel):
                path = installed / rel
                original = path.read_bytes()
                changed = bytes([original[0] ^ 1]) + original[1:]
                path.write_bytes(changed)  # Same size, fixture only.
                self.assertIn("reason=installed_file_mismatch file=" + rel,
                              self._verify_installation(installed, home)[1][0])
                self.assertEqual(path.read_bytes(), changed)
                path.write_bytes(original)

    def test_installed_v1_refuses_file_changed_after_it_was_hashed(self):
        home, _core, installed, _files = self._installed_v1_layout()
        manifest = installed / "VERSION.json"
        before = manifest.stat()
        open_fd, changed = os.open, False

        def mutate_on_next_open(path, flags):
            nonlocal changed
            if path != manifest and not changed:
                os.utime(manifest, ns=(before.st_atime_ns, before.st_mtime_ns + 10_000_000_000))
                changed = True  # Fixture only; simulate a concurrent replacement/write.
            return open_fd(path, flags)

        with mock.patch.object(os, "open", mutate_on_next_open):
            self.assertIn("reason=installed_file_changed file=VERSION.json",
                          self._verify_installation(installed, home)[1][0])
        self.assertTrue(changed)

    def test_installed_v1_ignores_unrelated_directory_updates(self):
        home, _core, installed, _files = self._installed_v1_layout()
        extra = installed.parent / "fixture-background.tmp"
        open_fd = os.open

        def background_on_next_open(path, flags):
            if path != installed / "VERSION.json" and not extra.exists():
                extra.write_bytes(b"unrelated data")  # Fixture activity, not verifier output.
            return open_fd(path, flags)

        with mock.patch.object(os, "open", background_on_next_open):
            self.assertEqual(self._verify_installation(installed, home)[0], 0)
        self.assertEqual(extra.read_bytes(), b"unrelated data")

    def test_installed_v1_requires_the_full_release_before_reading_local_files(self):
        home, _core, installed, _files = self._installed_v1_layout(populate=False)
        wrong = ("a" if not self.COMMIT.startswith("a") else "b") * 40
        with mock.patch.object(self.kit_version, "_compare_installed_files",
                               side_effect=AssertionError("must not inspect installed files")):
            self.assertIn("reason=candidate_main_commit_mismatch",
                          self._verify_installation(installed, home, commit=wrong)[1][0])
            (home / self.zip.name).write_bytes(b"another release in the wrong folder")
            self.assertIn("reason=release_outside_core_feed", self._verify_installation(installed, home)[1][0])

    def test_installed_v1_refuses_linked_parent_without_following_it(self):
        home, _core, installed, _files = self._installed_v1_layout()
        scripts = installed / "app/scripts"
        parked = installed / "app/fixture-parked"  # Mock a link into another local tree.
        scripts.rename(parked)
        try:
            scripts.symlink_to(parked, target_is_directory=True)
        except OSError:
            self.skipTest("directory symlinks unavailable")
        real_open = Path.open

        def refuse_child(path, *args, **kwargs):
            self.assertNotIn(scripts, path.parents)
            self.assertNotIn(parked, path.parents)
            return real_open(path, *args, **kwargs)

        open_fd = os.open

        def refuse_child_descriptor(path, flags):
            self.assertNotIn(scripts, path.parents)
            self.assertNotIn(parked, path.parents)
            return open_fd(path, flags)

        with (mock.patch.object(Path, "open", refuse_child),
              mock.patch.object(os, "open", refuse_child_descriptor)):
            self.assertIn("reason=installed_directory_unsafe", self._verify_installation(installed, home)[1][0])
        self.assertTrue(scripts.is_symlink())

    def test_installed_v1_refuses_hardlinked_file_even_when_bytes_match(self):
        home, _core, installed, _files = self._installed_v1_layout()
        path = installed / "VERSION.json"
        alias = installed.parent / "fixture-other-manifest.json"
        try:
            os.link(path, alias)
        except OSError:
            self.skipTest("hard links unavailable")
        with mock.patch.object(os, "open", side_effect=AssertionError("must not open a hard link")):
            self.assertIn("reason=installed_file_unsafe file=VERSION.json",
                          self._verify_installation(installed, home)[1][0])
        self.assertTrue(os.path.samefile(path, alias))

    def test_installed_v1_rejects_roots_in_feed_or_protected_ancestors_before_probing(self):
        home, _core, installed, _files = self._installed_v1_layout(populate=False)
        tail = Path(*installed.parts[-3:])
        with mock.patch.object(self.kit_version, "audit_v1_home_layout") as audit:
            for root in (tail, home / tail, home.parent.parent / "PERSONAL_ENCRYPTED_VAULT" / tail):
                with self.subTest(root=root):
                    self.assertEqual(self._verify_installation(root, home), (1, [
                        "V1_INSTALLED_REVIEW_REFUSED reason=installed_root_not_reviewable"]))
            audit.assert_not_called()

    def test_v1_home_does_not_accept_a_second_release_at_root(self):
        home, _core = self._v1_layout()
        other = home / "KHATTRI-SUPREME-V1.42-Laptop-Kit.zip"
        other.write_bytes(b"preserve outside feed")
        with mock.patch.object(self.kit_version, "review_update_source",
                               side_effect=AssertionError("must not read the package")):
            self.assertEqual(self._review_home(home), (1, [
                "V1_HOME_REVIEW_REFUSED reason=release_outside_core_feed"]))
        self.assertEqual(other.read_bytes(), b"preserve outside feed")

    def test_v1_feed_holds_on_a_conflict_copy_or_missing_file(self):
        home, core = self._v1_layout()
        extra = core / f"{self.zip.stem} (1).zip"
        extra.write_bytes(b"sync conflict")
        self.assertIn("reason=unexpected_core_feed_entries", self._review_home(home)[1][0])
        self.assertEqual(extra.read_bytes(), b"sync conflict")
        extra.unlink()  # Fixture only.
        (core / self.companion.name).unlink()
        self.assertIn("reason=release_trio_incomplete", self._review_home(home)[1][0])

    def test_v1_feed_rejects_wrong_or_duplicate_release_details_in_readme(self):
        home, core = self._v1_layout()
        readme = core / Path(self.release["readme"]).name
        original = readme.read_text(encoding="utf-8")
        replacements = {
            "version": f"11.1.0 (previous: {self.VERSION})",
            "main_commit": "a" * 40,
            "zip": "KHATTRI-SUPREME-V1.1-Laptop-Kit.zip",
            "zip_bytes": "1",
            "zip_sha256": "0" * 64,
            "companion_index": "SHA256-KHATTRI-SUPREME-V1.1.txt (1 entry)",
        }
        for key, value in replacements.items():
            with self.subTest(key=key):
                changed = "\n".join(f"{key}: {value}" if s.startswith(f"{key}: ") else s
                                    for s in original.splitlines()) + "\n"
                self.assertNotEqual(original, changed)
                readme.write_text(changed, encoding="utf-8")
                self.assertIn("reason=release_readme_mismatch", self._review_home(home)[1][0])
                self.assertEqual(readme.read_text(encoding="utf-8"), changed)
        repeated = original + f"ZIP_SHA256: {self.release['zip_sha256']}\n"
        readme.write_text(repeated, encoding="utf-8")
        self.assertIn("reason=release_readme_duplicate_field", self._review_home(home)[1][0])
        self.assertEqual(readme.read_text(encoding="utf-8"), repeated)

    def test_v1_proof_and_history_must_exist_and_not_be_linked(self):
        home, _core = self._v1_layout()
        for folder in (home / "03-RUNTIME-PROOF", home / "09-VERSION-HISTORY"):
            with self.subTest(folder=folder.name):
                folder.rmdir()
                self.assertIn("reason=route_unavailable", self._review_home(home)[1][0])
                self.assertFalse(folder.exists())
                try:
                    folder.symlink_to(self.sync, target_is_directory=True)
                except OSError:
                    self.skipTest("directory symlinks unavailable")
                self.assertIn("reason=linked_or_invalid_route", self._review_home(home)[1][0])
                folder.unlink()  # Fixture only.
                folder.mkdir()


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
