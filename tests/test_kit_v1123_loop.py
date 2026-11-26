"""v11.23 loop tests: RAM triage, stage-1/e4d loop, mirror, builder.

Runs against the versioned kit source (kit-source-v11.23/) plus a real
builder-produced kit. unittest-compatible (run_bounded_tests) and
pytest-compatible. Never writes bytecode caches into the kit source.
"""
import sys

sys.dont_write_bytecode = True

import errno
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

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


def _one_tap_task_xml(root, mirror):
    from xml.sax.saxutils import escape

    target = escape(str(root / mirror._START_LAUNCHER))
    return ('<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
            '<Settings><Enabled>true</Enabled></Settings>'
            '<Triggers><LogonTrigger/></Triggers>'
            f'<Actions><Exec><Command>"{target}"</Command></Exec></Actions></Task>')


@contextmanager
def _windows_stat_views(*, legacy=False, change_on_second_handle_read=False):
    """Model CPython's Windows stat views, not a native filesystem run.

    Path stats add execute bits for executable extensions. From 3.12, path
    stats retain creation time in st_ctime, while descriptors expose change
    time; both return st_birthtime_ns. File identity is still the real inode.
    """
    lstat = Path.lstat
    fstat = os.fstat
    def describe(info, *, suffix="", descriptor=False, changed=False):
        if not stat.S_ISREG(info.st_mode):
            return info
        fields = ("st_dev", "st_ino", "st_size", "st_nlink", "st_mtime_ns", "st_atime_ns")
        doc = {k: getattr(info, k) for k in fields}
        doc.update(st_mode=info.st_mode & ~0o111, st_ctime_ns=info.st_ctime_ns,
                   st_file_attributes=getattr(info, "st_file_attributes", 0),
                   st_reparse_tag=getattr(info, "st_reparse_tag", 0))
        if suffix.lower() in (".cmd", ".bat", ".com", ".exe"):
            doc["st_mode"] |= 0o111
        if not legacy:
            doc["st_birthtime_ns"] = getattr(info, "st_birthtime_ns", info.st_ctime_ns)
            doc["st_ctime_ns"] = doc["st_birthtime_ns"] + (100 if descriptor else 0) + (200 if changed else 0)
        return SimpleNamespace(**doc)

    def by_path(path, **kwargs):
        return describe(lstat(path, **kwargs), suffix=path.suffix)

    count = 0
    def by_handle(fd):
        nonlocal count
        count += 1
        return describe(fstat(fd), descriptor=True, changed=change_on_second_handle_read and count == 2)

    with mock.patch.object(Path, "lstat", by_path), mock.patch.object(os, "fstat", by_handle):
        yield


@contextmanager
def _windows_junction(alias, physical):
    """Model lstat/readlink without traversing an alias or creating a real junction."""
    alias.mkdir()
    before = alias.lstat()
    info = SimpleNamespace(
        st_mode=before.st_mode, st_dev=before.st_dev, st_ino=before.st_ino,
        st_mtime_ns=before.st_mtime_ns, st_ctime_ns=before.st_ctime_ns,
        st_file_attributes=0x400, st_reparse_tag=0xA0000003,
    )
    lstat = Path.lstat

    def junction_lstat(path, **kwargs):
        if path == alias:
            return info
        if path.is_relative_to(alias):
            raise AssertionError("must use the reviewed physical kit for child paths")
        return lstat(path, **kwargs)

    def readlink(path):
        if path != alias:
            raise AssertionError("must not inspect any other link")
        return "\\\\?\\" + str(physical)

    with (mock.patch.object(Path, "lstat", junction_lstat),
          mock.patch.object(os, "readlink", side_effect=readlink) as target):
        yield info, target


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

    def test_scheduled_storage_writes_capacity_only_receipt(self):
        receipt = json.loads((self.runtime / "storage-pool.json").read_text())
        self.assertEqual(receipt["mode"], "capacity_only")
        self.assertEqual(receipt["state"], "ok")
        self.assertIsNone(receipt["cold_target"])
        self.assertEqual(receipt["routing"]["moved"], 0)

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
        for name in ("stage1-suite.json", "legal-uploader-hook.json", "e4d-probe.json", "storage-pool.json"):
            path = cls.kit / "runtime" / name
            doc = path.read_text(encoding="utf-8")
            for tmp_path in (str(cls.kit), json.dumps(str(cls.kit))[1:-1]):
                doc = doc.replace(tmp_path, "fixture/kit")
            path.write_text(doc, encoding="utf-8")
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
        self.assertEqual(result["files"], 101)  # Prior 99 files and both 1-Tap entries.
        with zipfile.ZipFile(result["zip"]) as zf:
            names = zf.namelist()
            self.assertEqual(zf.read("KHATTRI-SUPREME-V1/SHA256-KHATTRI-SUPREME-V1.txt"),
                             Path(result["companion"]).read_bytes())
            for rel in ("0-ONE-TAP-V1.cmd", "1-TAP-START-HERE.md"):
                self.assertEqual(zf.read(f"KHATTRI-SUPREME-V1/{rel}"), (KIT_SOURCE / rel).read_bytes())
        self.assertEqual(len(names), 102)  # 101 files + SHA256-KHATTRI-SUPREME-V1.txt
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

    @unittest.skipUnless(os.name == "posix", "legacy swap rehearsal is POSIX-only")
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
                     self.runtime / "ROLLBACK-REQUESTED.flag", self.runtime / "RESTART-FOR-UPDATE.flag",
                     self.runtime / "UPDATE-HEALTH-REQUIRED.json"):
            with self.subTest(flag=flag.name):
                flag.write_bytes(b"unresolved marker")
                self.assertEqual(self._once(), (2, "paused"))
                self.assertIsNone(self._doc(self.receipt)["local_handoff_utc"])
                self.assertEqual(self.target.read_bytes(), before)
                self.assertEqual(flag.read_bytes(), b"unresolved marker")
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
        for member in ("app/config/operator-command-contract.json", "app/config/retention-policy.json"):
            with self.subTest(member=member):
                prefix = "KHATTRI-SUPREME-V1/"
                candidate = self.sync.parent / ("missing-shipped-policy-" + Path(member).stem)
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

    def _simulate_live_jobs(self, mirror, runtime, now):
        expected = {"worker": 201, "KHATTRI-DRIVE-MIRROR": 202,
                    "KHATTRI-SCHEDULER": 203, "KHATTRI-AUTO-UPDATER": 204}
        heartbeat = runtime / "heartbeat.json"
        heartbeat.write_text(json.dumps({**json.loads(heartbeat.read_bytes()), "pid": expected["worker"]}))
        (runtime / "core-supervisor-status.json").write_text(json.dumps({
            "schema": "KHATTRI_CORE_SUPERVISOR_V1", "loop": "watch", "supervisor_state": "running",
            "generated_utc": now.isoformat(), "publish_authorized": False,
            "sidecars": {name: {"state": "owned_running", "pid": pid} for name, pid in expected.items()},
        }))

        def job_probe(pids):
            self.assertEqual(pids, expected)
            return True

        probe = mock.Mock(side_effect=job_probe)
        patch = mock.patch.object(mirror, "_load_pinned_job_probe", return_value=probe)
        patch.start()
        self.addCleanup(patch.stop)
        return probe

    def test_one_tap_compares_bound_kit_but_not_a_live_claim_or_history_reader(self):
        m, runtime, proof, _now, cli, pins = self._bridge_readback_fixture()
        root, home = runtime.parent, proof.parent
        guide = home / "1-TAP-START-HERE.md"
        guide.write_bytes((KIT_SOURCE / guide.name).read_bytes())  # Inert V1-home pointer.
        historic = home / "09-VERSION-HISTORY" / self.zip.name
        historic.write_bytes(b"historic kit preserved")
        self.assertEqual(m.main(cli + pins), 0)
        binding = runtime / m.BRIDGE_BINDING
        fixed = (binding, historic, guide, root / "0-ONE-TAP-V1.cmd")
        before = {path: path.read_bytes() for path in fixed}
        real_open = Path.open

        def allow_only_reads(path, mode="r", *args, **kwargs):
            self.assertNotIn(mode, ("w", "wb", "x", "xb", "a", "ab"))
            self.assertFalse(path.is_relative_to(historic.parent))
            return real_open(path, mode, *args, **kwargs)

        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(root, m).encode()),
              mock.patch.object(m, "detect_bridge_dest", side_effect=AssertionError("no new route discovery")),
              mock.patch.object(m, "_bridge_writer", side_effect=AssertionError("no lock or writes")),
              mock.patch.object(Path, "open", allow_only_reads)):
            result = m._one_tap_status(root)
            self.assertEqual(result["install"], "installed_files_match_saved_pin_only")
            self.assertEqual(result["windows_logon_task"], "logon_target_matches_configuration_only")
            self.assertEqual(result, m._one_tap_status(root))
            self.assertEqual(result["execution_state"], "hold")
            self.assertEqual(result["review_scope"], "local_only")
            self.assertEqual(result["pending_actions_started"], 0)
            self.assertEqual(result["trading"], "protected_out_of_scope")
            for key in ("autostart_verified", "provider_delivery_verified", "live_deployment_verified",
                        "publish_authorized", "files_changed", "trading_accessed"):
                self.assertIs(result[key], False)
            with (mock.patch.object(m, "__file__", str(root / "app/scripts/laptop_runtime_mirror.py")),
                  mock.patch("builtins.print") as output):
                self.assertEqual(m.main(["--one-tap-status"]), 2)  # Never turn local matches into a GO.
            lines = [call.args[0] for call in output.call_args_list]
            self.assertIn("Install ki files: installed_files_match_saved_pin_only", lines)
            self.assertTrue(any(line.startswith("Trading: PROTECTED / UNTOUCHED.") for line in lines))
            self.assertTrue(any(line.startswith("Execution: HOLD.") for line in lines))
        self.assertEqual({path: path.read_bytes() for path in fixed}, before)
        self.assertEqual(list(proof.iterdir()), [])
        launcher = root / "0-ONE-TAP-V1.cmd"
        changed = before[launcher].replace(b"@echo off", b"@echo xyz", 1)
        self.assertEqual(len(changed), len(before[launcher]))
        launcher.write_bytes(changed)
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=b"")):
            self.assertEqual(m._one_tap_status(root)["install"], "installed_bytes_unconfirmed")
        self.assertEqual(launcher.read_bytes(), changed)

    def test_one_tap_runs_existing_content_recipes_once_on_a_pinned_running_fixture(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self._simulate_live_jobs(m, runtime, now)
        root = runtime.parent
        self.assertEqual(m.main(cli + pins), 0)
        topics = runtime / "stage1-topics.json"
        topics.write_text(json.dumps({"topics": ["rainy evening mystery", "rainy evening mystery"]}))
        (runtime / "stage1-ideas.json").write_text(json.dumps({"ideas": ["forest cabin mystery"]}))
        protected = runtime / ".stage1-older-unknown.tmp"
        protected.write_bytes(b"unknown older item; not owned by this pass")
        archive = proof.parent / "09-VERSION-HISTORY" / self.zip.name
        archive.write_bytes(b"archive is not a feed")
        (runtime / "stage1-tax.json").write_bytes(b"not part of this work")
        (runtime / "nightly-status.json").write_text(json.dumps({
            "schema": "KHATTRI_NIGHTLY_STATUS_V1", "generated_utc": now.isoformat(),
            "trading_paper_status": {"schema": "KHATTRI_TRADING_PAPER_STATUS_V1", "state": "reported",
                                     "mode": "paper", "paper_only": True, "reported": True,
                                     "fields": {"updated_utc": now.isoformat(), "positions": "DO NOT EXPORT"}},
        }))
        with mock.patch.object(m, "_native_windows", return_value=True):
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
        current_proof = proof / m.BRIDGE_PROOF_FILE
        self.assertEqual(json.loads(current_proof.read_bytes())["trading_observation"]["state"],
                         "fresh_paper_report_only")
        state_before = {p: p.read_bytes() for p in (*runtime.iterdir(), current_proof, archive)}
        before = set(runtime.iterdir())
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(root, m).encode()),
              mock.patch.object(m, "__file__", str(root / "app/scripts/laptop_runtime_mirror.py")),
              mock.patch("subprocess.Popen", side_effect=AssertionError("do not start startup/updater/jobs")),
              mock.patch("socket.socket.connect", side_effect=AssertionError("offline prep only")),
              mock.patch("builtins.print") as output):
            self.assertEqual(m.main(["--one-tap-resume"]), 0)
            self.assertIn("Pending prep: 2 completed", str(output.call_args_list))
            self.assertNotIn("DO NOT EXPORT", str(output.call_args_list))
            again = m._one_tap_status(root, resume=True)
        self.assertEqual(again["execution_state"], "no_new_prep")
        self.assertEqual(again["pending_actions_started"], 0)
        self.assertEqual([row["reused"] for row in again["prep"].values()], [1, 1])
        self.assertFalse(again["live_deployment_verified"])
        self.assertFalse(again["autostart_verified"])
        self.assertFalse(again["trading_observation"]["live_trading_verified"])
        self.assertNotIn("DO NOT EXPORT", current_proof.read_text())
        outputs = set(runtime.iterdir()) - before
        self.assertEqual({p.name for p in outputs}, {"igfb-prep-rainy-evening-mystery.json",
                                                      "pillar-package-forest-cabin-mystery.json"})
        for path in outputs:
            doc = json.loads(path.read_text())
            self.assertIs(doc["publish_authorized"], False)
            self.assertEqual(doc["uploads_performed"], 0)
            self.assertEqual(doc["network_calls"], 0)
        self.assertEqual({p: p.read_bytes() for p in state_before}, state_before)
        # A later tick of the existing scheduler consumes those same names,
        # and exports its counts through the original single summary route.
        scheduler = load_kit_module("sovereign_scheduler.py")
        scripts = root / "app" / "scripts"
        suite = scheduler._load_job_module(scripts, "stage1_suite.py")
        jobs = {"stage1": {"file": "stage1_suite.py", "every": 3600, "module": suite}}
        state = {"stage1": {"next_due": 0, "runs": 0}}
        pending = {"state": "pending"}
        original_outputs = {p: p.read_bytes() for p in outputs}
        with (mock.patch.object(suite, "_mem_percent", return_value=25),
              mock.patch.object(suite, "_run_tax", return_value=pending),
              mock.patch.object(suite, "_run_ch2", return_value=pending),
              mock.patch.object(suite.time, "sleep", return_value=None), mock.patch("builtins.print")):
            notes = scheduler._tick(jobs, state, kit_root=root, runtime_dir=runtime,
                                    scripts_dir=scripts, sync_dir=str(proof.parent / m.BRIDGE_UPDATE_DIR))
        self.assertEqual(notes, ["SCHEDULER_JOB_OK name=stage1 rc=0"])
        with mock.patch.object(m, "_native_windows", return_value=True):
            self.assertEqual(m._bridge_pass(runtime, None)[0], 0)
        manifest = json.loads(current_proof.read_bytes())
        prep = manifest["local_stage1_summary"]["content_prep"]
        self.assertEqual([prep[name]["reused"] for name in m._ONE_TAP_PREP], [1, 1])
        self.assertNotIn("rainy evening mystery", current_proof.read_text())
        self.assertNotIn("forest cabin mystery", current_proof.read_text())
        self.assertEqual({p: p.read_bytes() for p in outputs}, original_outputs)
        # Compare content files only; the regular summary is not another queue.
        self.assertEqual(set(runtime.glob("igfb-prep-*.json")) | set(runtime.glob("pillar-package-*.json")), outputs)

    def test_resume_accepts_windows_creation_time_and_open_file_change_time(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        self._simulate_live_jobs(m, runtime, now)
        root = runtime.parent
        (runtime / "stage1-topics.json").write_text(json.dumps({"topics": ["evening rain mystery"]}))
        (runtime / "stage1-ideas.json").write_text(json.dumps({"ideas": ["forest cabin mystery"]}))
        with (_windows_stat_views(),
              mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(root, m).encode())):
            self.assertEqual(m.main(cli + pins), 0)
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
            result = m._one_tap_status(root, resume=True)
        self.assertEqual(result["pending_actions_started"], 2, result)
        self.assertEqual(result["execution_state"], "prep_completed")
        self.assertFalse(result["live_deployment_verified"])
        self.assertTrue((proof / m.BRIDGE_PROOF_FILE).is_file())

    @unittest.skipUnless(os.name == "posix", "legacy swap rehearsal is POSIX-only")
    def test_reviewed_update_installs_one_tap_guide_and_keeps_previous_copy(self):
        guide = self.installed / "1-TAP-START-HERE.md"
        guide.write_bytes(b"previous guide")
        custom = self.installed / "personal-notes.md"
        custom.write_bytes(b"unrelated fixture")
        updater = load_kit_module("auto_updater.py")
        runtime = self.installed / "runtime"
        runtime.mkdir()
        rc, notes = updater.check_once(self.installed, runtime, self.sync)
        self.assertEqual(rc, 0, notes)
        self.assertEqual(guide.read_bytes(), (KIT_SOURCE / guide.name).read_bytes())
        backups = list(runtime.glob("backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / guide.name).read_bytes(), b"previous guide")
        self.assertEqual(custom.read_bytes(), b"unrelated fixture")

    def test_default_v1_watch_checks_bound_core_without_using_legacy_scanner_or_apply(self):
        m, runtime, proof, _now, cli, pins = self._bridge_readback_fixture()
        root = runtime.parent
        self.assertEqual(m.main(cli + pins), 0)
        updater = load_kit_module("auto_updater.py")
        argv = ["--watch", "--kit-root", str(root), "--runtime", str(runtime)]
        status = runtime / updater.STATUS_NAME
        before = (root / "VERSION.json").read_bytes()
        history = proof.parent / "09-VERSION-HISTORY"
        archived = history / self.zip.name
        archived.write_bytes(b"archive must stay untouched")
        load_observer = updater._load_v1_watch_observer

        def load_local_observer(path):
            observer = load_observer(path)
            observer.detect_bridge_dest = lambda: m.detect_bridge_dest()
            return observer

        with (_windows_stat_views(),
              mock.patch.object(updater, "__file__", str(root / "app/scripts/auto_updater.py")),
              mock.patch.object(updater, "_load_v1_watch_observer", side_effect=load_local_observer),
              mock.patch.object(updater, "find_candidates", side_effect=AssertionError("no broad scan")),
              mock.patch.object(updater, "detect_sync_dir", side_effect=AssertionError("no legacy fallback")),
              mock.patch.object(updater, "check_once", side_effect=AssertionError("watch must not apply")),
              mock.patch.object(updater.time, "sleep", side_effect=KeyboardInterrupt), mock.patch("builtins.print")):
            self.assertEqual(updater.main(argv), 0)
            report = json.loads(status.read_bytes())
            self.assertEqual(report["decision"], "up_to_date", report)
            self.assertEqual(report["sync_dir"], str(proof.parent / m.BRIDGE_UPDATE_DIR))
            self.assertIs(report["publish_authorized"], False)
            self.assertEqual(report["mode"], "watch")
            with mock.patch.object(m, "detect_bridge_dest", return_value=(None, "multiple_v1_homes")):
                self.assertEqual(updater.main(argv), 0)
            report = json.loads(status.read_bytes())
            self.assertEqual((report["decision"], report["detect_reason"]), ("refused", "multiple_v1_homes"))
            self.assertIsNone(report["sync_dir"])
            new_copy = proof.parent / self.zip.name
            new_copy.write_bytes(b"loose fixture collision")
            self.assertEqual(updater.main(argv), 0)
            report = json.loads(status.read_bytes())
            self.assertEqual(report["decision"], "refused", report)
        self.assertEqual((root / "VERSION.json").read_bytes(), before)
        self.assertEqual(archived.read_bytes(), b"archive must stay untouched")
        self.assertEqual(list(proof.iterdir()), [])
        self.assertEqual(list(runtime.glob("backup-*")), [])

    def _legacy_slot_fixture(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        alias = runtime.parent
        physical = alias.with_name("Khattri-Sovereign-Core-v11")
        alias.rename(physical)
        return m, alias, physical, proof, now, cli, pins

    def test_existing_windows_junction_runs_one_tap_and_continues_in_same_scheduler(self):
        m, alias, physical, proof, now, cli, pins = self._legacy_slot_fixture()
        runtime = physical / "runtime"
        self._simulate_live_jobs(m, runtime, now)
        topics = runtime / "stage1-topics.json"
        topics.write_text(json.dumps({"topics": ["rainy evening mystery"]}))
        (runtime / "stage1-ideas.json").write_text(json.dumps({"ideas": ["forest cabin mystery"]}))
        scripts = alias / "app" / "scripts"
        task = _one_tap_task_xml(alias, m).encode()
        with (_windows_junction(alias, physical),
              mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_CORE_LIVE_SLOT", str(alias.parent), create=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=task),
              mock.patch.object(m, "__file__", str(scripts / "laptop_runtime_mirror.py")),
              mock.patch("builtins.print")):
            self.assertEqual(m.main(cli + pins), 0)  # --source-dir uses the existing alias.
            self.assertEqual(m._bridge_pass(runtime, None, now), (0, "local_handoff_" + m.BRIDGE_PINNED_STATE))
            pin = m.parse_args(cli + pins).release_pin
            rc, receipt = m._capture_windows_receipt(str(alias / "runtime"), pin)
            self.assertEqual((rc, receipt["state"]), (0, "native_observer_readback_only"))
            self.assertFalse(receipt["files_written"])
            self.assertEqual(m.main(["--one-tap-resume"]), 0)
            result = m._one_tap_status(physical, resume=True)
            self.assertEqual(result["execution_state"], "no_new_prep", result)
            self.assertFalse(result["live_deployment_verified"])

            scheduler = load_kit_module("sovereign_scheduler.py")
            suite = scheduler._load_job_module(physical / "app/scripts", "stage1_suite.py")
            jobs = {"stage1": {"file": "stage1_suite.py", "every": 3600, "module": suite}}
            state = {"stage1": {"next_due": 0, "runs": 0}}
            kept = {p: p.read_bytes() for p in (*runtime.glob("igfb-prep-*.json"),
                                                *runtime.glob("pillar-package-*.json"))}
            self.assertEqual(len(kept), 2)
            topics.write_text(json.dumps({"topics": ["rainy evening mystery", "quiet mountain mystery"]}))
            pending = {"state": "pending"}
            with (mock.patch.object(suite, "_native_windows", return_value=True, create=True),
                  mock.patch.object(suite, "_CORE_LIVE_SLOT", str(alias.parent), create=True),
                  mock.patch.object(suite, "_mem_percent", return_value=25),
                  mock.patch.object(suite, "_run_tax", return_value=pending),
                  mock.patch.object(suite, "_run_ch2", return_value=pending),
                  mock.patch.object(suite.time, "sleep", return_value=None)):
                notes = scheduler._tick(jobs, state, kit_root=alias, runtime_dir=alias / "runtime",
                                        scripts_dir=scripts, sync_dir=None)
            self.assertEqual(notes, ["SCHEDULER_JOB_OK name=stage1 rc=0"])
            self.assertEqual(m._bridge_pass(runtime, None), (0, "local_handoff_" + m.BRIDGE_PINNED_STATE))
        self.assertEqual({p: p.read_bytes() for p in kept}, kept)
        self.assertTrue((runtime / "igfb-prep-quiet-mountain-mystery.json").is_file())
        report = json.loads((proof / m.BRIDGE_PROOF_FILE).read_text())
        prep = report["local_stage1_summary"]["content_prep"]
        self.assertEqual([prep[name]["reused"] for name in m._ONE_TAP_PREP], [1, 1])
        self.assertEqual(prep["igfb_prep"]["created"], 1)
        self.assertEqual(list(alias.iterdir()), [])  # No second install or runtime.

    def test_windows_junction_to_another_slot_is_not_followed(self):
        m, alias, physical, proof, _now, cli, pins = self._legacy_slot_fixture()
        suite = load_kit_module("stage1_suite.py")
        with (_windows_junction(alias, physical) as (info, target),
              mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_CORE_LIVE_SLOT", str(alias.parent), create=True),
              mock.patch.object(suite, "_native_windows", return_value=True, create=True),
              mock.patch.object(suite, "_CORE_LIVE_SLOT", str(alias.parent), create=True),
              mock.patch.object(suite, "build_summary", side_effect=AssertionError("must hold before any job")),
              mock.patch.object(m, "_local_logon_task_xml", side_effect=AssertionError("must hold before task query")),
              mock.patch("builtins.print")):
            target.side_effect = None
            for tag, link in ((0xA0000003, str(alias.parent / "Trading")),
                              (0xA000000C, str(physical))):  # A symlink is not the registered junction.
                with self.subTest(tag=tag, link=link):
                    info.st_reparse_tag = tag
                    target.return_value = "\\\\?\\" + link
                    self.assertEqual(m._one_tap_status(alias, resume=True)["install"],
                                     "reviewed_physical_install_required")
                    self.assertEqual(m.main(cli + pins), 2)
                    self.assertEqual(suite.main(["--kit-root", str(alias), "--runtime", "runtime"]), 2)
        self.assertEqual(list(alias.iterdir()), [])
        self.assertEqual(list(proof.iterdir()), [])
        self.assertFalse((physical / "runtime" / m.BRIDGE_BINDING).exists())

    def test_resume_rechecks_junction_after_loading_the_pinned_recipe(self):
        m, alias, physical, _proof, now, cli, pins = self._legacy_slot_fixture()
        runtime = physical / "runtime"
        self._simulate_live_jobs(m, runtime, now)
        (runtime / "stage1-topics.json").write_text(json.dumps({"topics": ["keep this original"]}))
        load = m._load_pinned_stage1
        with (_windows_junction(alias, physical) as (_info, target),
              mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_CORE_LIVE_SLOT", str(alias.parent), create=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(alias, m).encode())):
            self.assertEqual(m.main(cli + pins), 0)
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)

            def load_then_drift(*args):
                loaded = load(*args)
                target.side_effect = None
                target.return_value = "\\\\?\\" + str(alias.parent / "unknown")
                return loaded

            with mock.patch.object(m, "_load_pinned_stage1", side_effect=load_then_drift) as loader:
                result = m._one_tap_status(alias, resume=True)
            loader.assert_called_once()
        self.assertEqual(result["execution_state"], "hold")
        self.assertIs(result["files_changed"], False)
        self.assertEqual(list(runtime.glob("igfb-prep-*.json")), [])
        self.assertEqual(list(runtime.glob(".stage1-*")), [])

    def test_one_tap_holds_when_fresh_proof_outlives_the_runner(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        root = runtime.parent
        (runtime / "stage1-topics.json").write_text(json.dumps({"topics": ["local fixture"]}))
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(root, m).encode()),
              mock.patch.object(m, "_bridge_utc", return_value=now)):
            self.assertEqual(m.main(cli + pins), 0)
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
            proof_file = proof / m.BRIDGE_PROOF_FILE
            snapshot = proof_file.read_bytes()
            self.assertEqual(json.loads(snapshot)["state"], m.BRIDGE_PINNED_STATE)
            with mock.patch.object(m, "_load_pinned_stage1", side_effect=AssertionError("no prep without live runner")):
                for evidence in ("no_runner_receipt", "fresh_receipt_but_job_gone", "worker_pid_changed"):
                    with self.subTest(evidence=evidence):
                        if evidence == "fresh_receipt_but_job_gone":
                            probe = self._simulate_live_jobs(m, runtime, now)
                            probe.side_effect = None
                            probe.return_value = False
                        elif evidence == "worker_pid_changed":
                            probe.reset_mock()
                            heartbeat = runtime / "heartbeat.json"
                            heartbeat.write_text(json.dumps({**json.loads(heartbeat.read_bytes()), "pid": 409}))
                        result = m._one_tap_status(root, resume=True)
                        self.assertEqual(result["resume_reason"], "existing_owned_runner_not_current")
                        self.assertIs(result["files_changed"], False)
                        self.assertEqual(proof_file.read_bytes(), snapshot)
                probe.assert_not_called()  # The drifted receipt is not a process selector.
        self.assertFalse(list(runtime.glob("igfb-prep-*.json")))

    def test_one_tap_job_probe_loads_only_the_pinned_app_script(self):
        m, runtime, _proof, _now, _cli, _pins = self._bridge_readback_fixture()
        root = runtime.parent
        manifest = (root / "VERSION.json").read_bytes()
        self.assertTrue(callable(m._load_pinned_job_probe(root, manifest)))
        boot = root / "app/scripts/boot_preflight.py"
        boot.write_bytes(boot.read_bytes() + b"\n# Synthetic unpinned drift.\n")
        with self.assertRaisesRegex(ValueError, "app_script_pin_mismatch"):
            m._load_pinned_job_probe(root, manifest)

    def test_one_tap_rechecks_jobs_after_loading_the_pinned_recipe(self):
        m, runtime, _proof, now, cli, pins = self._bridge_readback_fixture()
        root = runtime.parent
        probe = self._simulate_live_jobs(m, runtime, now)
        (runtime / "stage1-topics.json").write_text(json.dumps({"topics": ["existing topic fixture"]}))
        load_stage1 = m._load_pinned_stage1

        def load_then_stop_runner(*args):
            loaded = load_stage1(*args)
            probe.side_effect = None
            probe.return_value = False
            return loaded

        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(root, m).encode()),
              mock.patch.object(m, "_bridge_utc", return_value=now),
              mock.patch.object(m, "_load_pinned_stage1", side_effect=load_then_stop_runner) as load):
            self.assertEqual(m.main(cli + pins), 0)
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
            result = m._one_tap_status(root, resume=True)
        load.assert_called_once()
        self.assertEqual(result["execution_state"], "hold", result)
        self.assertFalse(result["files_changed"])
        self.assertFalse(list(runtime.glob("igfb-prep-*.json")))
        self.assertFalse(list(runtime.glob(".stage1-*")))

    def test_resume_needs_fresh_exact_route_report_and_never_changes_binding(self):
        m, runtime, proof, now, cli, pins = self._bridge_readback_fixture()
        root = runtime.parent
        self.assertEqual(m.main(cli + pins), 0)
        binding = runtime / m.BRIDGE_BINDING
        before = binding.read_bytes()
        updater = runtime / "auto-updater-status.json"
        before_updater = updater.read_bytes()
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=_one_tap_task_xml(root, m).encode()),
              mock.patch.object(m, "_load_pinned_stage1", side_effect=AssertionError("must not start prep"))):
            self.assertEqual(m._one_tap_status(root, resume=True)["resume_reason"],
                             "fresh_native_observer_report_required")
            self.assertEqual(m._bridge_pass(runtime, None, now)[0], 0)
            state = json.loads(before_updater)
            state["sync_dir"] = str(proof.parent)  # Synthetic current route drift after capture.
            updater.write_text(json.dumps(state))
            self.assertEqual(m._one_tap_status(root, resume=True)["resume_reason"],
                             "existing_update_route_not_current")
            updater.write_bytes(before_updater)
            with mock.patch.object(m, "detect_bridge_dest", return_value=(None, "multiple_v1_homes")):
                self.assertEqual(m._one_tap_status(root, resume=True)["resume_reason"],
                                 "existing_v1_route_ambiguous_or_unavailable")
            with mock.patch.object(m, "_bridge_utc", return_value=now + timedelta(seconds=91)):
                self.assertEqual(m._one_tap_status(root, resume=True)["resume_reason"], "receipt_not_fresh")
        self.assertEqual(binding.read_bytes(), before)
        self.assertFalse(list(runtime.glob("igfb-prep-*.json")))

    def test_one_tap_leaves_existing_holds_and_split_feed_unchanged(self):
        m, runtime, proof, _now, cli, pins = self._bridge_readback_fixture()
        root = runtime.parent
        self.assertEqual(m.main(cli + pins), 0)
        for flag in (root / "app" / "STOP", runtime / "RESTART-FOR-UPDATE.flag",
                     runtime / "UPDATE-HEALTH-REQUIRED.json"):
            with (self.subTest(marker=flag.name),
                  mock.patch.object(m, "_native_windows", return_value=True),
                  mock.patch.object(m, "_local_logon_task_xml", side_effect=AssertionError("halt before query")),
                  mock.patch.object(m, "_one_tap_binding", side_effect=AssertionError("halt before binding")),
                  mock.patch.object(m, "detect_bridge_dest", side_effect=AssertionError("halt before feed probe"))):
                flag.write_bytes(b"hold fixture only")
                for resume in (False, True):
                    self.assertEqual(m._one_tap_status(root, resume=resume)["install"], "paused_or_halted")
                self.assertEqual(m.observe_bound_v1_update_feed(runtime, None), (None, "paused_or_halted"))
                self.assertEqual(flag.read_bytes(), b"hold fixture only")
                flag.unlink()  # Synthetic fixture only.
        loose = proof.parent / self.zip.name
        loose.write_bytes(b"stray fixture")
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=b""),
              mock.patch.object(m, "_readback_matches", side_effect=AssertionError("split feed holds before bytes"))):
            for resume in (False, True):
                self.assertEqual(m._one_tap_status(root, resume=resume)["install"], "release_outside_core_feed")
        self.assertEqual(loose.read_bytes(), b"stray fixture")
        self.assertEqual(list(proof.iterdir()), [])

    def test_one_tap_rejects_a_linked_local_binding(self):
        m, runtime, proof, _now, _cli, _pins = self._bridge_readback_fixture()
        unrelated = runtime.parent / "not-a-binding.json"
        unrelated.write_bytes(b"synthetic private fixture")
        try:
            os.link(unrelated, runtime / m.BRIDGE_BINDING)
        except OSError:
            self.skipTest("hard links unavailable")
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(m, "_local_logon_task_xml", return_value=b""),
              mock.patch.object(Path, "open", side_effect=AssertionError("no linked binding read"))):
            self.assertEqual(m._one_tap_status(runtime.parent)["install"], "existing_pinned_binding_required")
        self.assertEqual(unrelated.read_bytes(), b"synthetic private fixture")
        self.assertEqual(list(proof.iterdir()), [])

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

    def test_same_installed_bytes_match_in_both_windows_stat_views(self):
        home, _core, installed, _files = self._installed_v1_layout()
        for legacy in (True, False):
            with self.subTest(legacy=legacy), _windows_stat_views(legacy=legacy):
                rc, notes = self._verify_installation(installed, home)
                self.assertEqual(rc, 0, notes)

    def test_windows_cross_view_does_not_ignore_change_during_open_read(self):
        home, _core, installed, _files = self._installed_v1_layout()
        with _windows_stat_views(change_on_second_handle_read=True):
            rc, notes = self._verify_installation(installed, home)
            self.assertEqual(rc, 1)
            self.assertIn("reason=installed_file_changed file=VERSION.json", notes[0])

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


class V1PendingPrepTests(unittest.TestCase):
    def setUp(self):
        self.s = load_kit_module("stage1_suite.py")
        tmp = tempfile.TemporaryDirectory(prefix="v1-pending-prep-")
        self.addCleanup(tmp.cleanup)
        self.runtime = Path(tmp.name).resolve()

    def _topics(self, *topics):
        (self.runtime / "stage1-topics.json").write_text(json.dumps({"topics": topics}))

    def test_distinct_slug_conflict_preserves_original_and_preps_independent_item(self):
        self._topics("Same Name", "same name", "different item", "older output")
        occupied = self.runtime / "igfb-prep-older-output.json"
        occupied.write_bytes(b"original not ours")
        state = self.s._run_igfb(SCRIPTS, self.runtime)
        self.assertEqual((state["state"], state["created"], state["conflict"]), ("partial", 1, 2))
        self.assertEqual(occupied.read_bytes(), b"original not ours")
        self.assertFalse((self.runtime / "igfb-prep-same-name.json").exists())
        self.assertTrue((self.runtime / "igfb-prep-different-item.json").is_file())
        self.assertFalse(list(self.runtime.glob(".stage1-*.tmp")))

    def test_transient_input_sharing_failure_recovers_and_reuses_existing_output(self):
        self._topics("sample topic")
        topics = self.runtime / "stage1-topics.json"
        original_read = self.s._read_stable_file
        tries = 0

        def read(path, limit):
            nonlocal tries
            if path == topics:
                tries += 1
                if tries == 1:
                    raise BlockingIOError(errno.EAGAIN, "fixture sharing failure")
            return original_read(path, limit)

        with (mock.patch.object(self.s, "_read_stable_file", side_effect=read),
              mock.patch.object(self.s.time, "sleep") as sleep):
            state = self.s._run_igfb(SCRIPTS, self.runtime)
        self.assertEqual((state["state"], state["created"]), ("ok", 1))
        self.assertEqual(sleep.call_count, 1)
        output = self.runtime / "igfb-prep-sample-topic.json"
        original = output.read_bytes()
        self.assertEqual(self.s._run_igfb(SCRIPTS, self.runtime)["reused"], 1)
        self.assertEqual(output.read_bytes(), original)

    def test_retry_does_not_resume_on_changed_input_or_halt(self):
        self._topics("sample topic")
        topics = self.runtime / "stage1-topics.json"
        original_read = self.s._read_stable_file
        for issue in ("input_changed", "paused"):
            with self.subTest(issue=issue):
                calls = []

                def read(path, limit):
                    calls.append(path)
                    if len(calls) == 1:
                        raise BlockingIOError(errno.EAGAIN, "fixture sharing failure")
                    return original_read(path, limit)

                def during_backoff(_):
                    if issue == "input_changed":
                        # Replace the fixture generation atomically; do not rely
                        # on rapid same-size writes getting distinct mtimes.
                        replacement = self.runtime / "fixture-replacement.json"
                        replacement.write_text('{"topics":["sample other"]}')
                        replacement.replace(topics)
                    else:
                        (self.runtime / "PAUSE.flag").write_bytes(b"fixture pause")

                with (mock.patch.object(self.s, "_read_stable_file", side_effect=read),
                      mock.patch.object(self.s.time, "sleep", side_effect=during_backoff)):
                    state = self.s._run_igfb(SCRIPTS, self.runtime)
                self.assertEqual(state["created"], 0)
                self.assertEqual(calls, [topics])
                self.assertFalse(list(self.runtime.glob("igfb-prep-*.json")))
        self.assertEqual((self.runtime / "PAUSE.flag").read_bytes(), b"fixture pause")

    def test_busy_budget_only_defers_affected_recipe_then_reenters(self):
        self._topics("sample topic")
        (self.runtime / "stage1-ideas.json").write_text('{"ideas":["safe local idea"]}')
        original_read = self.s._read_stable_file
        pins = {name: hashlib.sha256((SCRIPTS / f"{name}.py").read_bytes()).hexdigest()
                for name in ("igfb_prep", "pillar_package")}

        def read(path, limit):
            if path.name == "stage1-topics.json":
                raise BlockingIOError(errno.EAGAIN, "fixture sharing failure")
            return original_read(path, limit)

        with (mock.patch.object(self.s, "_read_stable_file", side_effect=read),
              mock.patch.object(self.s.time, "sleep") as sleep):
            report = self.s.resume_pending_content(KIT_SOURCE, self.runtime, guard=lambda: True, pins=pins)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual((report["igfb_prep"]["state"], report["igfb_prep"]["reason"]),
                         ("pending", "content_input_busy"))
        self.assertEqual(report["pillar_package"]["created"], 1)
        report = self.s.resume_pending_content(KIT_SOURCE, self.runtime, guard=lambda: True, pins=pins)
        self.assertEqual(report["igfb_prep"]["created"], 1)
        self.assertEqual(report["pillar_package"]["reused"], 1)

    def test_reuses_release_era_recipe_output_without_rewriting(self):
        old_topic = '\"a rainy evening\"'
        legacy = self.runtime / "igfb-prep-a-rainy-evening.json"
        recipe = load_kit_module("igfb_prep.py")
        with mock.patch("builtins.print"):
            self.assertEqual(recipe.main(["--topic", old_topic, "--runtime", str(self.runtime),
                                          "--out", str(legacy)]), 0)
        before = legacy.read_bytes()
        self._topics(old_topic, old_topic)
        state = self.s._run_igfb(SCRIPTS, self.runtime)
        self.assertEqual((state["state"], state["created"], state["reused"]), ("ok", 0, 1))
        self.assertEqual(legacy.read_bytes(), before)

    def test_malformed_idea_does_not_block_an_eligible_idea_with_same_slug(self):
        ideas = self.runtime / "stage1-ideas.json"
        ideas.write_text(json.dumps({"ideas": ["one-two three", "one two three", "one  two three"]}))
        before = ideas.read_bytes()
        state = self.s._run_pillar(SCRIPTS, self.runtime)
        self.assertEqual((state["created"], state["invalid"], state["conflict"]), (1, 1, 0))
        self.assertEqual(ideas.read_bytes(), before)
        self.assertEqual(len(list(self.runtime.glob("pillar-package-*.json"))), 1)

    def test_input_bytes_change_during_staging_holds_without_replacing_or_claiming_match(self):
        self._topics("sample topic")
        topics = self.runtime / "stage1-topics.json"
        stage = self.s.tempfile.mkstemp

        def change_input(**kwargs):
            staged = stage(**kwargs)
            self._topics("sample other")  # Same length and file identity; new bytes.
            return staged

        with mock.patch.object(self.s.tempfile, "mkstemp", side_effect=change_input):
            state = self.s._run_igfb(SCRIPTS, self.runtime)
        self.assertEqual((state["created"], state["held"]), (0, 1))
        self.assertEqual(list(self.runtime.iterdir()), [topics])
        self.assertEqual(json.loads(topics.read_bytes())["topics"], ["sample other"])

    def test_new_pause_after_scratch_creation_blocks_publication_and_cleans_only_owned_temp(self):
        self._topics("sample topic")
        flag = self.runtime / "PAUSE.flag"
        prior = self.runtime / ".stage1-old.tmp"
        prior.write_bytes(b"preserve")
        stage = self.s.tempfile.mkstemp

        def pause(**kwargs):
            staged = stage(**kwargs)
            flag.write_bytes(b"fixture pause")
            return staged

        with mock.patch.object(self.s.tempfile, "mkstemp", side_effect=pause):
            state = self.s._run_igfb(SCRIPTS, self.runtime)
        self.assertEqual((state["created"], state["held"]), (0, 1))
        self.assertEqual(list(self.runtime.glob(".stage1-*.tmp")), [prior])
        self.assertEqual(prior.read_bytes(), b"preserve")
        self.assertEqual(flag.read_bytes(), b"fixture pause")
        self.assertFalse((self.runtime / "igfb-prep-sample-topic.json").exists())

    def test_racing_existing_output_is_never_replaced(self):
        self._topics("sample topic")
        target = self.runtime / "igfb-prep-sample-topic.json"
        real_link = os.link if os.name != "nt" else os.rename
        promote_name = "link" if os.name != "nt" else "rename"

        def race(src, dst, **kwargs):
            target.write_bytes(b"independent writer")
            return real_link(src, dst, **kwargs)

        with mock.patch.object(self.s.os, promote_name, side_effect=race):
            state = self.s._run_igfb(SCRIPTS, self.runtime)
        self.assertEqual((state["created"], state["conflict"]), (0, 1))
        self.assertEqual(target.read_bytes(), b"independent writer")
        self.assertFalse(list(self.runtime.glob(".stage1-*.tmp")))

    def test_does_not_read_hardlinked_input_or_run_changed_pinned_recipe(self):
        original = self.runtime / "original.json"
        original.write_text('{"topics": ["protected content"]}')
        topics = self.runtime / "stage1-topics.json"
        try:
            os.link(original, topics)
        except OSError:
            self.skipTest("hard links unavailable")
        with mock.patch.object(self.s.os, "open", side_effect=AssertionError("linked input not readable")):
            self.assertEqual(self.s._run_igfb(SCRIPTS, self.runtime)["state"], "error")
        topics.unlink()  # Fixture only.
        self._topics("safe topic")
        result = self.s._run_content(SCRIPTS, self.runtime, "igfb_prep", pins={"igfb_prep": "0" * 64})
        self.assertEqual(result["reason"], "content_recipe_unavailable")
        self.assertFalse(list(self.runtime.glob("igfb-prep-*.json")))
        self.assertEqual(original.read_text(), '{"topics": ["protected content"]}')


class V1OneTapTests(unittest.TestCase):
    def setUp(self):
        self.m = load_kit_module("laptop_runtime_mirror.py")

    def test_launcher_only_invokes_the_bounded_resume_and_is_crlf(self):
        raw = (KIT_SOURCE / "0-ONE-TAP-V1.cmd").read_bytes()
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        actions = [line for line in raw.decode("ascii").splitlines() if not line.startswith("rem ")]
        self.assertEqual(actions, [
            "@echo off",
            "setlocal EnableExtensions DisableDelayedExpansion",
            'set "NoDefaultCurrentDirectoryInExePath=1"',
            r'python -I -B "%~dp0app\scripts\laptop_runtime_mirror.py" --one-tap-resume',
            'set "V1_RC=%ERRORLEVEL%"',
            'if "%V1_RC%"=="9009" echo HOLD: Trusted Python not available. Nothing was started.',
            r'"%SystemRoot%\System32\timeout.exe" /T 15 /NOBREAK >nul 2>&1',
            "exit /b %V1_RC%",
        ])

    def test_no_device_no_read_or_write_and_no_pin_override(self):
        m = self.m
        with (mock.patch.object(m, "_native_windows", return_value=False),
              mock.patch.object(m, "_local_logon_task_xml", side_effect=AssertionError("no native query")),
              mock.patch.object(m, "_one_tap_binding", side_effect=AssertionError("no binding read")),
              mock.patch.object(m, "_bridge_writer", side_effect=AssertionError("no writer")),
              mock.patch("builtins.print") as output):
            self.assertEqual(m.main(["--one-tap-status"]), 2)
            self.assertEqual(m.main(["--one-tap-resume"]), 2)
        self.assertIn("Install ki files: native_windows_required", [call.args[0] for call in output.call_args_list])
        for extra in (["--watch"], ["--source-dir", "unused"], ["--dest-dir", "unused"],
                      ["--release-sha256", "1" * 64], ["--receipt-sha256", "2" * 64]):
            for mode in ("--one-tap-status", "--one-tap-resume"):
                with self.subTest(mode=mode, extra=extra), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                    m.main([mode, *extra])

    def test_receipt_time_requires_a_known_well_formed_offset(self):
        now = datetime(2026, 11, 25, 13, 0, tzinfo=timezone.utc)
        for raw in ("2026-11-25T13:00:00Z", "2026-11-25T18:30:00+05:30", "2026-11-25T13:00:00+00:00"):
            with self.subTest(valid=raw):
                self.assertEqual(self.m._read_utc(raw), now)
        for raw in ("2026-11-25T13:00:00-00:00", "2026-11-25T18:30:00+04:90",
                    "2026-11-25 13:00:00Z", "2026-11-25T13:00:00+0000",
                    "2026-11-25T13:00:00", "2026-11-25T25:00:00Z"):
            with self.subTest(invalid=raw):
                self.assertEqual(self.m._sample(raw, now, 90)["state"], "unknown")
        self.assertEqual(self.m._sample("2026-11-25T13:00:01Z", now, 90)["state"], "unknown")

    def test_global_stop_holds_bridge_and_prep_without_probing_files(self):
        suite = load_kit_module("stage1_suite.py")
        runtime = Path.cwd() / "runtime"
        with (mock.patch.dict(os.environ, {"CONTROL_PLANE_STOP": "true"}),
              mock.patch.object(Path, "lstat", side_effect=AssertionError("stop before checking paths"))):
            self.assertTrue(self.m._bridge_halted(runtime))
            self.assertFalse(suite._content_running(runtime.parent, runtime))

    def test_one_tap_does_not_even_probe_a_trading_install_route(self):
        m = self.m
        root = Path.cwd() / "Trading" / "Khattri-Supreme-V1" / "CORE-LIVE" / "KHATTRI-SUPREME-V1"
        with (mock.patch.object(m, "_native_windows", return_value=True),
              mock.patch.object(Path, "lstat", side_effect=AssertionError("protected path must not be probed")),
              mock.patch.object(m, "_local_logon_task_xml", side_effect=AssertionError("must hold before native query"))):
            result = m._one_tap_status(root)
        self.assertEqual(result["install"], "reviewed_physical_install_required")
        self.assertEqual(result["execution_state"], "hold")
        self.assertIs(result["trading_accessed"], False)

    def test_one_tap_modes_do_not_write_a_sidecar_crash_receipt(self):
        m = self.m
        with (mock.patch.object(m, "_replace_bridge_report") as writer, mock.patch("builtins.print"),
              mock.patch.object(m, "_one_tap_status", side_effect=RuntimeError("fixture"))):
            for mode in ("--one-tap-status", "--one-tap-resume"):
                self.assertEqual(m._guarded_main([mode]), 1)
        writer.assert_not_called()

    def test_quotes_only_current_paper_report_time_not_refresh_or_trade_details(self):
        m = self.m
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp).resolve()
            report = runtime / "nightly-status.json"
            now = datetime.now(timezone.utc)
            self.assertEqual(m._trading_observation(runtime, now)["state"], "paper_report_unavailable")
            doc = {"schema": "KHATTRI_NIGHTLY_STATUS_V1", "generated_utc": now.isoformat(),
                   "trading_paper_status": {"schema": "KHATTRI_TRADING_PAPER_STATUS_V1", "reported": True,
                                            "state": "reported", "mode": "paper", "paper_only": True,
                                            "fields": {"updated_utc": (now - timedelta(seconds=181)).isoformat(),
                                                       "note": "not status metadata"}}}
            report.write_text(json.dumps(doc))
            hit = m._trading_observation(runtime, now)
            self.assertEqual(hit["state"], "paper_report_not_current")
            self.assertNotIn("not status metadata", json.dumps(hit))
            doc["trading_paper_status"]["fields"]["updated_utc"] = (now + timedelta(seconds=1)).isoformat()
            report.write_text(json.dumps(doc))
            self.assertEqual(m._trading_observation(runtime, now)["state"], "paper_report_time_unconfirmed")
            doc["trading_paper_status"]["mode"] = "live"
            report.write_text(json.dumps(doc))
            self.assertEqual(m._trading_observation(runtime, now)["state"], "paper_report_unconfirmed")
            doc["trading_paper_status"]["state"] = "not_reported"
            report.write_text(json.dumps(doc))
            self.assertEqual(m._trading_observation(runtime, now)["state"], "paper_report_not_seen")

    def test_local_query_uses_system_executable_and_exact_existing_task_only(self):
        import ctypes

        with tempfile.TemporaryDirectory() as tmp:
            m = self.m
            system = Path(tmp).resolve() / "System32"

            def get_system_directory(buf, _size):
                buf.value = str(system)
                return len(buf.value)

            with (mock.patch.object(m, "_native_windows", return_value=True),
                  mock.patch.object(ctypes, "windll", create=True) as native,
                  mock.patch("subprocess.run") as run):
                native.kernel32.GetSystemDirectoryW.side_effect = get_system_directory
                run.return_value = subprocess.CompletedProcess([], 0, stdout=b"xml")
                self.assertEqual(m._local_logon_task_xml(), b"xml")
                argv = run.call_args.args[0]
                self.assertEqual(argv, [str(system / "schtasks.exe"), "/Query", "/TN", m._LOGON_TASK, "/XML"])
                self.assertEqual(run.call_args.kwargs["cwd"], system)
                self.assertEqual(run.call_args.kwargs["timeout"], 5)
                self.assertFalse(run.call_args.kwargs.get("shell", False))
                run.side_effect = subprocess.TimeoutExpired(argv, 5)
                self.assertEqual(m._local_logon_task_xml(), b"")

    def test_matching_xml_is_config_only_other_tasks_hold(self):
        m = self.m
        root = Path("D:/Khattri-Supreme-V1/CORE-LIVE/KHATTRI-SUPREME-V1")
        xml = _one_tap_task_xml(root, m)
        expected = "logon_target_matches_configuration_only"
        for raw in (xml.encode(), xml.encode("utf-16"), xml.encode("utf-16-le")):
            self.assertEqual(m._logon_task_config(raw, root), expected)
        for changed in (
            xml.replace("<Enabled>true</Enabled>", "<Enabled>false</Enabled>"),
            xml.replace("LogonTrigger", "BootTrigger"),
            xml.replace(m._START_LAUNCHER, "other.cmd"),
            xml.replace("</Command>", "</Command><Arguments>/run</Arguments>"),
            xml.replace("</Command>", "</Command><WorkingDirectory>C:/other</WorkingDirectory>"),
            xml.replace("</Actions>", "<Exec><Command>extra</Command></Exec></Actions>"),
            "<!DOCTYPE Task SYSTEM 'file:///example'>" + xml,
            "x" * (m._TASK_XML_LIMIT + 1),
        ):
            with self.subTest(changed=changed[:80]):
                self.assertNotEqual(m._logon_task_config(changed.encode(), root), expected)


class V1123LoopManifestTests(unittest.TestCase):
    def test_app_files_has_probe_and_one_tap(self):
        kit_version = load_kit_module("kit_version.py")
        self.assertIn("app/scripts/e4d_probe.py", kit_version.APP_FILES)
        self.assertIn("app/scripts/ch1_launch_schedule_gate.py", kit_version.APP_FILES)
        self.assertIn("0-ONE-TAP-V1.cmd", kit_version.APP_FILES)
        self.assertIn("1-TAP-START-HERE.md", kit_version.APP_FILES)
        self.assertEqual(len(kit_version.APP_FILES), 45)

    def test_start_routes_to_single_owner_and_is_crlf(self):
        raw = (KIT_SOURCE / "1-START-LIVE-24X7-CORE-V11.cmd").read_bytes()
        self.assertIn(b'core_supervisor.py" --watch', raw)
        self.assertNotIn(b'boot_preflight.py', raw)  # No out-of-lease standalone preflight.
        self.assertEqual(raw.count(b"\r\n"), raw.count(b"\n"))

    def test_readme_documents_v1114(self):
        text = (KIT_SOURCE / "README-START-HERE-V11.txt").read_text(encoding="utf-8")
        self.assertIn("WHAT CHANGED IN v11.23", text)
        self.assertIn("WHAT CHANGED IN v11.22", text)
        self.assertIn("WHAT CHANGED IN v11.21", text)
        self.assertIn("tools/build_laptop_kit.py", text)


if __name__ == "__main__":
    unittest.main()
