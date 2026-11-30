"""Single existing V1 runner: simulated ownership and optional native Job checks."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
import zipfile
from unittest import mock
from uuid import uuid4
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "kit-source-v11.23"
SCRIPTS = KIT / "app/scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SUP = load("core_supervisor")
BOOT = load("boot_preflight")
MIRROR = load("laptop_runtime_mirror")
UPDATER = load("auto_updater")


class OwnedModel:
    """Virtual monotonic time and explicit job handles; no host process API."""
    def __init__(self, root):
        self.kit = root / "kit"
        self.runtime = self.kit / "runtime"
        self.runtime.mkdir(parents=True)
        (self.kit / "VERSION.json").write_text('{"version":"11.9999.0"}')
        self.roles = [(role, rel, []) for role, rel in (
            ("KHATTRI-KEEP-AWAKE", "keep_awake.py"),
            ("KHATTRI-DRIVE-MIRROR", "app/scripts/laptop_runtime_mirror.py"),
            ("KHATTRI-NIGHTLY-STATUS", "app/scripts/nightly_status.py"),
            ("KHATTRI-SCHEDULER", "app/scripts/sovereign_scheduler.py"),
            ("KHATTRI-AUTO-UPDATER", "app/scripts/auto_updater.py"),
        )]
        for rel in (SUP.WORKER_RELS[0], "app/scripts/integrity_guard.py", *(r[1] for r in self.roles)):
            path = self.kit / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# isolated fixture\n")
        self.worker = SimpleNamespace(__file__=self.kit / SUP.WORKER_RELS[0],
                                      WINDOWS_PROCESS_MODEL=BOOT.PROCESS_MODEL,
                                      _active_sidecar_table=lambda kit: self.roles,
                                      _active_supervise_table=lambda kit: [])
        self.events, self.receipts = [], []
        self.jobs = {}
        self.integrity_rc = 0
        self.now = 0
        self.heartbeat = self.runtime / "heartbeat.json"
        self.inventory = None
        self.fail_spawn = set()

    def write_heartbeat(self, cycle, *, pid=619, utc="2026-11-25T17:08:22Z"):
        # ok:false is a policy observation and still represents worker progress.
        self.heartbeat.write_text(json.dumps({"pid": pid, "cycle": cycle, "updated_at_utc": utc, "ok": False}))

    def OwnedJob(self, role, argv, cwd):
        assert role not in self.jobs, "replacement before drain"
        assert argv[1:3] == ["-I", "-B"] and Path(argv[3]).is_relative_to(self.kit)
        assert cwd == self.kit.parent
        if role in self.fail_spawn:
            self.events.append(("refused_spawn", role, self.now))
            raise OSError("atomic_job_assignment_failed")
        tree = SimpleNamespace(pid=619 if role == "worker" else 200 + len(self.events),
                               code=self.integrity_rc if role == "integrity" else None,
                               drained=False, fails_drain=False)

        def drain():
            self.events.append(("drain", role, self.now))
            if tree.fails_drain:
                raise OSError("simulated drain failure")
            tree.drained = True

        def close():
            self.events.append(("close", role, self.now))
            self.jobs.pop(role)

        tree.poll = lambda: tree.code
        tree.drain, tree.close = drain, close
        self.jobs[role] = tree
        self.events.append(("spawn", role, self.now))
        return tree

    def run(self, step):
        def sleep(dt):
            self.now += dt
            assert self.now < 750, "expected bounded fixture stop did not happen"
            step(self)

        def save(_runtime, state, jobs, _restarts, reason=None):
            self.receipts.append((state, tuple(jobs), reason))

        return SUP._watch(self.kit, self.runtime, self.worker, self, lambda: self.inventory,
                          lambda: True, clock=lambda: self.now, sleep=sleep, status=save)

    def events_for(self, op, role):
        return [at for event, found, at in self.events if (event, found) == (op, role)]

    def interrupt(self):
        raise KeyboardInterrupt


class SupervisorReportParsingTests(unittest.TestCase):
    def test_any_cutover_journal_presence_holds_without_reading_or_clearing(self):
        with tempfile.TemporaryDirectory() as td:
            kit=Path(td);runtime=kit/'runtime';runtime.mkdir()
            for folder in (kit,kit/'app',runtime):
                folder.mkdir(exist_ok=True)
                marker=folder/'CUTOVER-JOURNAL.json'
                marker.write_text('{not trusted json')
                self.assertEqual(SUP.halt_reason(kit,runtime),'cutover_recovery_required')
                self.assertEqual(marker.read_text(),'{not trusted json')
                marker.unlink()
            marker=runtime/'CUTOVER-JOURNAL.json';marker.symlink_to(runtime/'absent')
            self.assertEqual(SUP.halt_reason(kit,runtime),'cutover_recovery_required')

    def test_status_write_failure_is_visible_and_next_write_recovers(self):
        with tempfile.TemporaryDirectory() as td:
            runtime = Path(td)
            target = runtime / SUP.STATUS_NAME
            target.write_text('{"supervisor_state":"running","synthetic_old":true}')
            before = target.read_bytes()
            with mock.patch.object(SUP.os, 'replace', side_effect=OSError('synthetic-private-path')), mock.patch('builtins.print') as output:
                SUP._receipt(runtime, 'stopped', {}, 3, 'process_or_route_failure')
            self.assertEqual(target.read_bytes(), before)
            output.assert_called_once_with('V1_STATUS_HOLD reason=status_write_failed', flush=True)
            self.assertEqual(list(runtime.glob('.core-supervisor-*.tmp')), [])
            SUP._receipt(runtime, 'stopped', {}, 3, 'process_or_route_failure')
            recovered = json.loads(target.read_text())
            self.assertEqual(recovered['supervisor_state'], 'stopped')
            self.assertEqual(recovered['reason'], 'process_or_route_failure')
            self.assertEqual(recovered['respawns_total'], 3)
            self.assertFalse(recovered['publish_authorized'])

    def test_status_unsafe_target_is_visible_and_never_replaced(self):
        with tempfile.TemporaryDirectory() as td:
            runtime = Path(td)
            target = runtime / SUP.STATUS_NAME
            target.mkdir()
            with mock.patch('builtins.print') as output:
                SUP._receipt(runtime, 'running', {}, 0)
            output.assert_called_once_with('V1_STATUS_HOLD reason=status_target_not_plain', flush=True)
            self.assertTrue(target.is_dir())

    def test_duplicate_progress_fields_are_not_accepted_as_worker_progress(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'heartbeat.json'
            for raw in (
                '{"pid":10,"pid":20,"cycle":1,"updated_at_utc":"2026-11-25T00:00:00Z"}',
                '{"pid":10,"cycle":0,"cycle":1,"updated_at_utc":"2026-11-25T00:00:00Z"}',
                '{"pid":10,"cycle":1,"updated_at_utc":"invalid","updated_at_utc":"2026-11-25T00:00:00Z"}',
            ):
                with self.subTest(raw=raw):
                    path.write_text(raw)
                    self.assertIsNone(SUP._heartbeat(path))
                    self.assertEqual(SUP._read_report(path),{})
                    self.assertEqual(path.read_text(),raw)

    def test_duplicate_nested_fields_refused_but_normal_progress_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'report.json'
            path.write_text('{"jobs":{"stage1":{"runs":1,"runs":2}}}')
            self.assertEqual(SUP._read_report(path),{})
            raw={'pid':10,'cycle':1,'updated_at_utc':'2026-11-25T00:00:00Z'}
            path.write_text(json.dumps(raw))
            self.assertEqual(SUP._read_report(path),raw)
            pid,cycle,_stamp=SUP._heartbeat(path)
            self.assertEqual((pid,cycle),(10,1))


class WatchOwnershipTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.model = OwnedModel(Path(directory.name).resolve())

    def test_old_or_recycled_pid_receipt_cannot_start_sidecars(self):
        model = self.model
        model.write_heartbeat(9)  # same PID as managed worker, from past fixture

        def step(m):
            if m.now <= 10:
                self.assertEqual(set(m.jobs), {"worker"})
            if m.now == 10:
                m.write_heartbeat(1, utc="2026-11-25T17:08:30+00:00")
            if m.now == 12:
                self.assertEqual(len(m.jobs), 6)
                m.interrupt()

        self.assertEqual(model.run(step), 0)
        self.assertEqual(model.jobs, {})
        for role, _rel, _args in model.roles:
            self.assertEqual(model.events_for("spawn", role), [10])
            self.assertEqual(model.events_for("drain", role), [12])

    def test_transient_inventory_wait_clears_on_owned_progress_without_removing_old_records(self):
        model = self.model
        model.inventory = "process_inventory_unavailable"
        model.write_heartbeat(12, pid=619)  # Could have been a recycled PID.
        previous_hb = model.heartbeat.read_bytes()

        def step(m):
            if m.now == 4:
                self.assertEqual(m.receipts[-1], ("holding", (), "process_inventory_unavailable"))
                self.assertEqual(m.jobs, {})
                m.inventory = None
            if m.now == 8:
                self.assertEqual(m.events_for("spawn", "worker"), [6])
                self.assertEqual(m.receipts[-1], ("worker_starting", ("worker",), None))
                self.assertEqual(m.heartbeat.read_bytes(), previous_hb)
                m.write_heartbeat(1, utc="2026-11-25T17:09:00Z")
            if m.now == 10:
                self.assertEqual(m.receipts[-1], ("running", tuple(m.jobs), None))
                self.assertEqual(len(m.jobs), 6)
                m.interrupt()

        self.assertEqual(model.run(step), 0)

    def test_integrity_refusal_starts_no_worker_or_watcher(self):
        self.model.integrity_rc = 2
        self.assertEqual(self.model.run(lambda m: self.fail("no sleeper expected")), 2)
        self.assertEqual([e[1] for e in self.model.events if e[0] == "spawn"], ["integrity"])
        self.assertEqual(self.model.receipts[-1], ("stopped", (), "integrity_or_halt"))

    def test_worker_exit_drains_all_and_backs_off_before_replacement(self):
        previous = {}

        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now == 4:
                previous.update(m.jobs)
                m.jobs["worker"].code = 1
            if m.now in (6, 8):
                self.assertEqual(m.jobs, {})
                self.assertTrue(all(tree.drained for tree in previous.values()))
            if m.now == 12:
                self.assertEqual(set(m.jobs), {"worker"})
                self.assertEqual(m.events_for("spawn", "worker"), [0, 10])
                m.write_heartbeat(1, utc="2026-11-25T17:12:00+00:00")
            if m.now == 14:
                self.assertEqual(len(m.jobs), 6)
                m.interrupt()

        self.assertEqual(self.model.run(step), 0)
        self.assertFalse(self.model.jobs)

    def test_hung_known_worker_drained_and_foreign_port_not_taken(self):
        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now == 300:
                m.inventory = "worker_port_in_use_or_unavailable"
            if m.now == 640:
                self.assertFalse(m.jobs)
                self.assertEqual(m.events_for("spawn", "worker"), [0])
                self.assertEqual(m.events_for("drain", "worker"), [602])
                m.interrupt()

        self.assertEqual(self.model.run(step), 0)

    def test_sidecar_exit_and_refused_job_retry_leave_worker_alone(self):
        role = "KHATTRI-SCHEDULER"

        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now == 4:
                m.jobs[role].code = 1
                m.fail_spawn.add(role)
            if m.now == 12:
                self.assertEqual(m.events_for("drain", role), [4])
                self.assertEqual(m.events_for("refused_spawn", role), [10])
                self.assertNotIn(role, m.jobs)
                m.fail_spawn.clear()
            if m.now == 22:
                self.assertEqual(m.events_for("spawn", role), [2, 20])
                self.assertEqual(m.events_for("spawn", "worker"), [0])
                m.interrupt()

        self.assertEqual(self.model.run(step), 0)

    def test_stalled_owned_sidecar_restarts_but_offline_mirror_retry_does_not(self):
        scheduler, mirror = "KHATTRI-SCHEDULER", "KHATTRI-DRIVE-MIRROR"
        self.model.worker._active_supervise_table = lambda _: [
            (scheduler, "scheduler-status.json", "tick_utc"), (mirror, ".mirror-status.json", "last_pass_utc")]
        (self.model.runtime / "scheduler-status.json").write_text('{"tick_utc":"2026-11-25T12:00:00Z"}')

        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now in (6, 12, 18):
                (m.runtime / ".mirror-status.json").write_text(json.dumps({
                    "schema": "KHATTRI_V1_BRIDGE_WATCH_V1", "watcher_utc": f"2026-11-25T18:30:{m.now:02}+00:00",
                    "state": "v1_home_missing", "local_handoff_utc": None,
                }))
            if m.now == 22:
                self.assertEqual(m.events_for("drain", scheduler), [14])
                self.assertEqual(m.events_for("spawn", scheduler), [2, 20])
                self.assertEqual(m.events_for("spawn", mirror), [2])
                self.assertEqual(m.events_for("spawn", "worker"), [0])
                m.interrupt()

        with mock.patch.object(SUP, "SIDECAR_PROGRESS_TIMEOUT", 12):
            self.assertEqual(self.model.run(step), 0)

    def test_replayed_sidecar_times_cannot_prevent_repeated_stall_recovery(self):
        scheduler='KHATTRI-SCHEDULER'
        self.model.worker._active_supervise_table=lambda _: [(scheduler,'scheduler-status.json','tick_utc')]
        report=self.model.runtime/'scheduler-status.json'
        report.write_text('{"tick_utc":"2026-11-25T12:00:50Z"}')
        def step(m):
            if m.now==2:
                m.write_heartbeat(1)
            elif m.now>=4:
                second=50 if m.now in (20,38) else 38+int(m.now)%4
                report.write_text(json.dumps({'tick_utc':f'2026-11-25T12:00:{second:02}Z'}))
            if m.now==52:
                (m.runtime/'STOP').write_bytes(b'synthetic stop, retain')
        with mock.patch.object(SUP,'SIDECAR_PROGRESS_TIMEOUT',12):
            self.assertEqual(self.model.run(step),2)
        self.assertEqual(self.model.events_for('spawn','worker'),[0])
        self.assertEqual(self.model.events_for('spawn',scheduler),[2,20,42])
        self.assertEqual(self.model.events_for('drain',scheduler),[14,32,52])
        self.assertFalse(self.model.jobs)
        self.assertEqual((self.model.runtime/'STOP').read_bytes(),b'synthetic stop, retain')

    def test_repeated_role_failures_back_off_to_cap_without_worker_restart(self):
        role='KHATTRI-SCHEDULER'
        def step(m):
            m.write_heartbeat(int(m.now))
            if role in m.jobs:
                m.jobs[role].code=1
            if m.now==700:
                (m.runtime/'STOP').write_bytes(b'bounded virtual scenario complete')
        self.assertEqual(self.model.run(step),2)
        starts=self.model.events_for('spawn',role)
        self.assertEqual(starts[:7],[2,10,22,44,86,148,210])
        self.assertTrue(all(b-a==62 for a,b in zip(starts[5:],starts[6:])))
        self.assertEqual(self.model.events_for('spawn','worker'),[0])
        for other,_,_ in self.model.roles:
            if other!=role:
                self.assertEqual(self.model.events_for('spawn',other),[2])
        self.assertFalse(self.model.jobs)

    def test_new_generation_request_drains_without_consuming_live_marker(self):
        marker = self.model.runtime / SUP.RESTART_MARKER

        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now == 4:
                marker.write_text("approved offline update signal")

        self.assertEqual(self.model.run(step), 2)
        self.assertTrue(marker.is_file())
        self.assertEqual(self.model.receipts[-1][2], "kit_restart_required")
        self.assertFalse(self.model.jobs)

    def test_next_boot_preserves_unreconciled_update_markers_and_rollback_copy(self):
        backup = self.model.runtime / "backup-fixture" / "VERSION.json"
        backup.parent.mkdir()
        backup.write_bytes(b"previous kit, keep intact")
        for name in (SUP.RESTART_MARKER, "UPDATE-HEALTH-REQUIRED.json", "ROLLBACK-REQUESTED.flag"):
            with self.subTest(name=name):
                marker = self.model.runtime / name
                marker.write_bytes(b"pending recovery; not a boot grant")
                for _ in range(2):
                    self.assertEqual(self.model.run(lambda m: self.fail("boot must hold")), 2)
                self.assertEqual(marker.read_bytes(), b"pending recovery; not a boot grant")
                self.assertEqual(backup.read_bytes(), b"previous kit, keep intact")
                self.assertEqual(self.model.events, [])
                self.assertTrue(MIRROR._bridge_halted(self.model.runtime))
                marker.unlink()  # Disposable fixture only.

    def test_pause_during_preflight_never_starts_worker(self):
        def refusal_then_flag():
            (self.model.kit / "PAUSE.flag").touch()
            return None

        # Guard passes at boot, flag lands immediately after the port check.
        self.assertEqual(SUP._watch(self.model.kit, self.model.runtime, self.model.worker, self.model,
                                    refusal_then_flag, lambda: True, clock=lambda: 0, sleep=lambda _: None), 2)
        self.assertFalse(self.model.events_for("spawn", "worker"))

    def test_halt_marker_preserved_with_all_roles_drained(self):
        marker = self.model.runtime / "SECURITY-HALT.flag"
        history = self.model.runtime / "archive" / "history.bin"
        history.parent.mkdir()
        history.write_bytes(b"existing history")

        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now == 6:
                self.assertEqual(len(m.jobs), 6)
                marker.write_bytes(b"ledger_integrity_tamper_detected")

        self.assertEqual(self.model.run(step), 2)
        self.assertFalse(self.model.jobs)
        self.assertEqual(marker.read_bytes(), b"ledger_integrity_tamper_detected")
        self.assertEqual(history.read_bytes(), b"existing history")
        self.assertEqual(self.model.receipts[-1][2], "security_halt")

    def test_cleanup_failure_closes_remaining_jobs_and_stops(self):
        def step(m):
            if m.now == 2:
                m.write_heartbeat(1)
            if m.now == 4:
                m.jobs["KHATTRI-SCHEDULER"].fails_drain = True
                (m.kit / "app" / "STOP").touch()

        with self.assertRaisesRegex(OSError, "owned_tree_cleanup_unconfirmed"):
            self.model.run(step)
        self.assertFalse(self.model.jobs)
        self.assertEqual(self.model.receipts[-1][0], "hold_cleanup_unconfirmed")
        self.assertEqual(self.model.events_for("spawn", "worker"), [0])


class StartAndTaskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.model = OwnedModel(Path(temp.name).resolve())
        self.model.runtime.rmdir()
        here = self.model.kit / "app/scripts/core_supervisor.py"
        here.touch()
        self.busy = False

        @contextmanager
        def lease():
            if self.busy:
                yield False
                return
            self.busy = True
            try:
                yield True
            finally:
                self.busy = False

        self.boot = SimpleNamespace(owner_lease=lease, prior_job_exists=mock.Mock(return_value=False),
                                    PROCESS_MODEL=BOOT.PROCESS_MODEL, port_available=mock.Mock(return_value=True),
                                    legacy_python_conflict=mock.Mock(return_value=None))
        self.route = SimpleNamespace(_physical_kit_root=lambda root: root)
        self.loader = mock.Mock(side_effect=lambda p, n: self.boot if n == "_v1_boot" else self.route)
        self.start = mock.Mock(return_value=0)
        patches = [mock.patch.object(SUP, "os", SimpleNamespace(name="nt", environ={})),
                   mock.patch.object(SUP, "__file__", str(here)), mock.patch.object(SUP, "CANONICAL_ROOT", self.model.kit),
                   mock.patch.object(SUP, "_load", self.loader), mock.patch.object(SUP, "_watch", self.start),
                   mock.patch.object(SUP, "_load_worker", return_value=self.model.worker)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_second_trigger_is_rejected_before_even_resolving_alias(self):
        before = self.loader.call_count
        self.busy = True
        for mode, rc in (("--watch", 0), ("--autostart-only", 2), ("--setup-and-watch", 2), ("--rollback", 2), ("--once", 2)):
            self.assertEqual(SUP.main([mode]), rc)
        # Only the local module needed to acquire the lease was loaded.
        self.assertEqual(self.loader.call_count - before, 4)  # Rollback holds before loading anything.
        self.assertTrue(all(c.args[1] == "_v1_boot" for c in self.loader.call_args_list))
        self.start.assert_not_called()
        self.assertFalse(self.model.runtime.exists())

    def test_mutex_spans_actual_watch_lifetime(self):
        def owning_watch(*_):
            self.assertTrue(self.busy)
            self.assertEqual(SUP.main(["--watch"]), 0)
            self.assertEqual(SUP.main(["--rollback"]), 2)
            return 0

        self.start.side_effect = owning_watch
        self.assertEqual(SUP.main(["--watch"]), 0)
        self.start.assert_called_once()
        self.assertFalse(self.busy)

    def test_unknown_job_or_legacy_or_port_refuse_before_any_runtime_files(self):
        for field, value in (("prior_job_exists", True), ("port_available", False),
                             ("legacy_python_conflict", "legacy_v1_python_present"),
                             ("legacy_python_conflict", "process_inventory_unavailable")):
            with self.subTest(field=field, value=value), mock.patch.object(self.boot, field, return_value=value):
                self.assertEqual(SUP.main(["--watch"]), 2)
                self.assertFalse(self.model.runtime.exists())
        self.start.assert_not_called()

    def test_exact_route_and_flags_refuse_before_inventory(self):
        with mock.patch.object(self.route, "_physical_kit_root", return_value=None):
            self.assertEqual(SUP.main(["--watch"]), 2)
        for directory in (self.model.kit, self.model.kit / "app", self.model.runtime):
            directory.mkdir(exist_ok=True)
            for name in ("STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
                         "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag", SUP.RESTART_MARKER,
                         "UPDATE-HEALTH-REQUIRED.json"):
                with self.subTest(directory=directory.name, marker=name):
                    flag = directory / name
                    flag.write_bytes(b"preserve")
                    self.assertEqual(SUP.main(["--watch"]), 2)
                    self.assertEqual(SUP.main(["--autostart-only"]), 2)
                    self.assertEqual(SUP.main(["--setup-and-watch"]), 2)
                    self.assertTrue(MIRROR._bridge_halted(self.model.runtime))
                    self.assertEqual(flag.read_bytes(), b"preserve")
                    flag.unlink()
        self.boot.port_available.assert_not_called()
        self.start.assert_not_called()

    def test_rollback_marker_does_not_start_an_interruptible_swap(self):
        self.model.runtime.mkdir()
        marker = self.model.runtime / "ROLLBACK-REQUESTED.flag"
        marker.write_bytes(b"keep the failed boot marker")
        before = {p: p.read_bytes() for p in self.model.kit.rglob("*") if p.is_file()}
        with mock.patch.object(self.boot, "OwnedJob", create=True), \
             mock.patch.object(SUP, "_run_checked_job", return_value=0) as recover:
            self.assertEqual(SUP.main(["--watch"]), 2)
            self.assertEqual(SUP.main(["--rollback"]), 2)
            recover.assert_not_called()
            self.assertFalse(self.busy)
        self.start.assert_not_called()
        self.assertEqual({p: p.read_bytes() for p in self.model.kit.rglob("*") if p.is_file()}, before)

    def test_unconfirmed_packaged_worker_blocks_watch_and_task_install(self):
        with mock.patch.object(SUP, "_load_worker", return_value=None), \
             mock.patch.object(SUP, "ensure_autostart") as register:
            for mode in ("--watch", "--autostart-only", "--setup-and-watch"):
                with self.subTest(mode=mode):
                    self.assertEqual(SUP.main([mode]), 2)
            register.assert_not_called()
        self.boot.port_available.assert_not_called()
        self.start.assert_not_called()
        self.assertFalse(self.model.runtime.exists())

    def test_setup_and_watch_registers_then_starts_under_same_lease(self):
        for name in (SUP.START_SCRIPT, SUP.KEEPALIVE_SCRIPT):
            (self.model.kit / name).touch()
        self.boot.system_directory = lambda: Path('system')
        events = []
        def register(_system):
            self.assertTrue(self.busy)
            events.append('register')
            return True
        def watch(*_args):
            self.assertTrue(self.busy)
            events.append('watch')
            return 0
        self.start.side_effect = watch
        with mock.patch.object(SUP, 'ensure_autostart', side_effect=register):
            self.assertEqual(SUP.main(['--setup-and-watch']), 0)
        self.assertEqual(events, ['register', 'watch'])
        self.assertFalse(self.busy)

    def test_setup_and_watch_failed_registration_or_stop_never_starts(self):
        for name in (SUP.START_SCRIPT, SUP.KEEPALIVE_SCRIPT):
            (self.model.kit / name).touch()
        self.boot.system_directory = lambda: Path('system')
        for stop in (False, True):
            with self.subTest(stop=stop):
                def register(_system):
                    if stop:
                        (self.model.kit / 'STOP').touch()
                    return stop
                with mock.patch.object(SUP, 'ensure_autostart', side_effect=register):
                    self.assertEqual(SUP.main(['--setup-and-watch']), 2)
                self.start.assert_not_called()
                self.assertFalse(self.busy)

    def test_status_does_not_start_or_create_runtime(self):
        for args in ([], ["--once"], ["--alias-only"]):
            self.assertEqual(SUP.main(args), 0)
        self.assertFalse(self.model.runtime.exists())
        self.boot.port_available.assert_not_called()
        self.start.assert_not_called()


class PackagedWorkerTests(unittest.TestCase):
    def test_raw_kit_source_does_not_import_a_worker(self):
        with mock.patch.object(SUP, "_load") as load_module:
            self.assertIsNone(SUP._load_worker(KIT))
        load_module.assert_not_called()

    def test_built_worker_selection_and_mixed_release_hold(self):
        from tools import build_laptop_kit as builder

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            build = builder.build(kit_source=KIT, version="11.9999.0", main_commit="fixture",
                                  notes="synthetic", timestamp=datetime(2026, 11, 25, tzinfo=timezone.utc),
                                  out_dir=root / "out")
            with zipfile.ZipFile(build["zip"]) as archive:
                self.assertIsNone(archive.testzip())
                archive.extractall(root)
            kit = root / builder.ZIP_WRAPPER
            worker = SUP._load_worker(kit)
            self.assertIsNotNone(worker)
            primary, twin = (kit / rel for rel in SUP.WORKER_RELS)
            self.assertEqual(Path(worker.__file__), primary)
            self.assertEqual(worker.WINDOWS_PROCESS_MODEL, BOOT.PROCESS_MODEL)
            secondary = SUP._load(twin, "_verified_packaged_worker_twin")
            self.assertEqual(secondary.WINDOWS_PROCESS_MODEL, BOOT.PROCESS_MODEL)
            roles = worker._active_sidecar_table(kit)
            self.assertEqual(roles, secondary._active_sidecar_table(kit))
            self.assertEqual(len({role for role, _path, _args in roles}), 5)
            self.assertTrue(all((kit / path).is_file() for _role, path, _args in roles))
            health = worker._active_supervise_table(kit)
            self.assertEqual(health, secondary._active_supervise_table(kit))
            self.assertEqual({row[0] for row in health},
                             {role for role, _path, _args in roles} - {"KHATTRI-KEEP-AWAKE"})
            self.assertNotIn("--clean-dir", SUP._worker_argv(kit, kit / "runtime", SUP.WORKER_RELS[0]))

            # An intact primary used to mask stale fallback bytes. Reject such
            # a mixed install and an absent primary before any worker import.
            with mock.patch.object(SUP, "_load") as load_module:
                original = twin.read_bytes()
                twin.write_bytes(original + b"\n# stale generation\n")
                self.assertIsNone(SUP._load_worker(kit))
                twin.write_bytes(original)
                primary.rename(primary.with_suffix(".held"))
                self.assertIsNone(SUP._load_worker(kit))
                load_module.assert_not_called()


class ProcessContractTests(unittest.TestCase):
    def test_keep_awake_refresh_failure_exits_for_owned_supervisor_recovery(self):
        awake = SUP._load(KIT / 'keep_awake.py', 'awake_refresh_failure')
        with mock.patch.object(awake, 'os', SimpleNamespace(name='nt')), \
             mock.patch('runpy.run_path', return_value={'in_owned_job':lambda role: role == 'KHATTRI-KEEP-AWAKE'}), \
             mock.patch.object(awake, '_battery_note', return_value='ac_power:unknown'), \
             mock.patch.object(awake, '_set_state', side_effect=[1, 0, 1]) as state, \
             mock.patch.object(awake.time, 'sleep'), mock.patch('builtins.print') as output:
            self.assertEqual(awake.main(['--interval','60']), 1)
        self.assertEqual([c.args[0] for c in state.call_args_list], [awake.FLAGS, awake.FLAGS, awake.ES_CONTINUOUS])
        self.assertIn(mock.call('KEEP_AWAKE_FAILED reason=refresh_returned_0'), output.call_args_list)

    def test_keep_awake_once_release_failure_is_not_success(self):
        awake = SUP._load(KIT / 'keep_awake.py', 'awake_once_release_failure')
        with mock.patch.object(awake, 'os', SimpleNamespace(name='nt')), \
             mock.patch('runpy.run_path', return_value={'in_owned_job':lambda role: True}), \
             mock.patch.object(awake, '_battery_note', return_value='ac_power:unknown'), \
             mock.patch.object(awake, '_set_state', side_effect=[1, 0]), \
             mock.patch('builtins.print') as output:
            self.assertEqual(awake.main(['--once']), 1)
        self.assertIn(mock.call('KEEP_AWAKE_FAILED reason=release_returned_0'), output.call_args_list)
        self.assertNotIn(mock.call('KEEP_AWAKE_RELEASED reason=once'), output.call_args_list)

    def test_keep_awake_invalid_interval_exits_cleanly(self):
        awake = SUP._load(KIT / 'keep_awake.py', 'awake_invalid_interval')
        for args in (['--interval','invalid'], ['--interval']):
            with self.subTest(args=args), mock.patch.object(awake, '_set_state') as state, mock.patch('builtins.print'):
                self.assertEqual(awake.main(args), 2)
                state.assert_not_called()

    def test_task_xml_keeps_same_limited_logon_and_keepalive_with_ignore_new(self):
        for keepalive, launcher in ((False, SUP.START_SCRIPT), (True, SUP.KEEPALIVE_SCRIPT)):
            target = SUP.CANONICAL_ROOT / launcher
            data = SUP._task_xml(target, "S-1-5-21-1000", keepalive=keepalive,
                                 start=datetime(2026, 11, 25, tzinfo=timezone.utc))
            task = ET.fromstring(data)
            ns = {"t": SUP.TASK_NS}
            self.assertEqual(task.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=ns), "IgnoreNew")
            self.assertEqual(task.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=ns), "PT0S")
            self.assertEqual(task.findtext("t:Principals/t:Principal/t:RunLevel", namespaces=ns), "LeastPrivilege")
            self.assertEqual(task.findtext("t:Actions/t:Exec/t:Command", namespaces=ns), str(target))
            self.assertEqual(task.findtext("t:Actions/t:Exec/t:WorkingDirectory", namespaces=ns),
                             str(SUP.CANONICAL_ROOT))
            self.assertEqual(task.findtext("t:Principals/t:Principal/t:LogonType", namespaces=ns),
                             "InteractiveToken")
            self.assertIsNone(task.find("t:Actions/t:Exec/t:Arguments", ns))
            if keepalive:
                trigger = task.find("t:Triggers/t:TimeTrigger", ns)
                self.assertEqual([row.tag.rsplit("}", 1)[-1] for row in trigger], ["StartBoundary", "Repetition"])
                self.assertEqual(trigger.findtext("t:Repetition/t:Interval", namespaces=ns), "PT5M")
            else:
                self.assertEqual(MIRROR._logon_task_config(data, SUP.CANONICAL_ROOT), MIRROR._LOGON_CONFIG_MATCH)

    def test_task_working_directory_drift_is_not_accepted_as_native_proof(self):
        target = SUP.CANONICAL_ROOT / SUP.START_SCRIPT
        data = SUP._task_xml(target, "S-1-5-21-1000", keepalive=False,
                             start=datetime(2026, 11, 25, tzinfo=timezone.utc))
        self.assertEqual(MIRROR._logon_task_config(data, SUP.CANONICAL_ROOT),
                         MIRROR._LOGON_CONFIG_MATCH)
        for duplicate in (False, True):
            task = ET.fromstring(data)
            ns = {"t": SUP.TASK_NS}
            action = task.find("t:Actions/t:Exec", ns)
            working = action.find("t:WorkingDirectory", ns)
            if duplicate:
                ET.SubElement(action, "{" + SUP.TASK_NS + "}WorkingDirectory").text = str(SUP.CANONICAL_ROOT)
            else:
                working.text = str(SUP.CANONICAL_ROOT / "unreviewed")
            with self.subTest(duplicate=duplicate):
                self.assertNotEqual(MIRROR._logon_task_config(ET.tostring(task), SUP.CANONICAL_ROOT),
                                    MIRROR._LOGON_CONFIG_MATCH)

    def test_optional_install_only_overwrites_same_two_names_and_never_runs(self):
        seen = []

        def run(args, **_kwargs):
            seen.append(args)
            if Path(args[0]).name == "whoami.exe":
                return SimpleNamespace(stdout='"fixture","S-1-5-21-1000"\n')
            self.assertEqual(args[1], "/Create")
            self.assertTrue(Path(args[5]).is_file())
            return SimpleNamespace(returncode=0)

        with mock.patch.object(SUP.subprocess, "run", side_effect=run):
            self.assertTrue(SUP.ensure_autostart(Path("system")))
        self.assertEqual([argv[3] for argv in seen[1:]], [SUP.LOGON_TASK, SUP.KEEPALIVE_TASK])

    def test_autostart_invalid_identity_never_reaches_task_registration(self):
        for output in ('', '"fixture","not-a-sid"\n',
                       '"fixture","S-1-5-21-1000"\n"other","S-1-5-21-1001"\n'):
            with self.subTest(output=output), \
                    mock.patch.object(SUP.subprocess, "run",
                                      return_value=SimpleNamespace(stdout=output)) as run:
                self.assertFalse(SUP.ensure_autostart(Path("system")))
                self.assertEqual(run.call_count, 1)
                self.assertEqual(Path(run.call_args.args[0][0]).name, "whoami.exe")

    def test_autostart_first_registration_failure_stops_before_second_task(self):
        results = [SimpleNamespace(stdout='"fixture","S-1-5-21-1000"\n'),
                   SimpleNamespace(returncode=1)]
        with mock.patch.object(SUP.subprocess, "run", side_effect=results) as run:
            self.assertFalse(SUP.ensure_autostart(Path("system")))
        self.assertEqual(run.call_count, 2)
        command = run.call_args.args[0]
        self.assertEqual(command[1:4], ["/Create", "/TN", SUP.LOGON_TASK])
        self.assertNotIn("/Run", command)
        self.assertNotIn("/Delete", command)

    def test_native_role_entrypoints_refuse_before_side_effects_without_membership(self):
        cases = [
            (load("sovereign_scheduler"), ["--watch"], "_tick"),
            (load("nightly_status"), ["--watch"], "_write_once"),
            (MIRROR, ["--watch"], "_local_runtime"),
            (UPDATER, ["--watch"], "detect_sync_dir"),
            (UPDATER, ["--once"], "detect_sync_dir"),
            (UPDATER, ["--rollback"], "rollback_once"),
            (load("integrity_guard"), ["--once"], "run_once"),
            (SUP._load(KIT / "keep_awake.py", "awake"), ["--interval", "60"], "_set_state"),
        ]
        for mod, args, entry in cases:
            with self.subTest(name=mod.__name__, args=args), \
                 mock.patch.object(mod, "os", SimpleNamespace(name="nt")), \
                 mock.patch("runpy.run_path", return_value={"in_owned_job": lambda *_: False}), \
                 mock.patch.object(mod, entry) as effect:
                self.assertEqual(mod.main(args), 2)
                effect.assert_not_called()

    def test_native_updater_rollback_holds_even_if_a_job_would_accept_it(self):
        with (mock.patch.object(UPDATER, "os", SimpleNamespace(name="nt")),
              mock.patch("runpy.run_path", return_value={"in_owned_job": lambda *_: True}) as boot,
              mock.patch.object(UPDATER, "rollback_once") as rollback,
              mock.patch.object(UPDATER, "_write_json_atomic") as write):
            self.assertEqual(UPDATER.main(["--rollback"]), 2)
        boot.assert_not_called()
        rollback.assert_not_called()
        write.assert_not_called()

    def test_updater_cli_cannot_enter_legacy_mutation_from_another_platform(self):
        with (tempfile.TemporaryDirectory() as td,
              mock.patch.object(UPDATER, "os", SimpleNamespace(name="posix")),
              mock.patch.object(UPDATER, "detect_sync_dir", return_value=(None, "unused")) as detect,
              mock.patch.object(UPDATER, "check_once", return_value=(0, [])) as once,
              mock.patch.object(UPDATER, "rollback_once", return_value=(0, [])) as rollback,
              mock.patch.object(UPDATER.time, "sleep", side_effect=KeyboardInterrupt)):
            root = Path(td).resolve() / "kit"
            root.mkdir()
            argv = ["--kit-root", str(root), "--runtime", str(root / "runtime")]
            # Even a valid update/rollback would be inappropriate here. Don't
            # scan drives, read backup code or create a runtime directory.
            for args in ([], ["--once"], ["--once", "--dry-run"], ["--rollback"], ["--watch"]):
                self.assertEqual(UPDATER.main(argv + args), 2, args)
            self.assertEqual(list(root.iterdir()), [])
        for effect in (detect, once, rollback):
            effect.assert_not_called()

    def test_native_legacy_helpers_hold_even_when_imported(self):
        with (tempfile.TemporaryDirectory() as td,
              mock.patch.object(UPDATER, "os", SimpleNamespace(name="nt")),
              mock.patch.object(UPDATER, "_read_json", side_effect=AssertionError("legacy read"))):
            kit, runtime, staged = (Path(td) / name for name in ("kit", "runtime", "staged"))
            self.assertEqual(UPDATER.check_once(kit, runtime, None)[0], 2)
            self.assertEqual(UPDATER.rollback_once(kit, runtime)[0], 2)
            self.assertEqual(UPDATER.apply_update(kit, runtime, staged, "11.43.0"),
                             (False, "legacy_rehearsal_requires_posix", None))
            self.assertEqual(list(Path(td).iterdir()), [])

    def test_legacy_write_helpers_refuse_live_paths_and_global_stop_before_reads(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            live = base / "Khattri-Supreme-V1" / "CORE-LIVE" / "KHATTRI-SUPREME-V1"
            scratch = base / "scratch"
            live.mkdir(parents=True)
            scratch.mkdir()
            cases = [(live, live / "runtime", live, {}), (scratch, scratch / "runtime", scratch, {"CONTROL_PLANE_STOP": "1"})]
            if os.name != "nt":
                alias = base / "alias"
                alias.symlink_to(live, target_is_directory=True)
                cases.extend([(alias, alias / "runtime", scratch, {}), (scratch, live / "runtime", scratch, {})])
            for root, runtime, staged, env in cases:
                with (self.subTest(root=root.name, runtime=runtime.parent.name, stop=bool(env)),
                      mock.patch.dict(UPDATER.os.environ, env, clear=True),
                      mock.patch.object(UPDATER, "_read_json", side_effect=AssertionError("legacy read")),
                      mock.patch.object(UPDATER, "_verified_backups_newest_first", side_effect=AssertionError("backup scan"))):
                    ok, _reason, backup = UPDATER.apply_update(root, runtime, staged, "11.43.0")
                    self.assertFalse(ok)
                    self.assertIsNone(backup)
                    self.assertEqual(UPDATER.check_once(root, runtime, None)[0], 2)
                    self.assertEqual(UPDATER.rollback_once(root, runtime)[0], 2)
                self.assertFalse(runtime.exists())

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_stop_aliases_hold_legacy_writes_before_reads(self):
        names = ("STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
                 "ROLLBACK-REQUESTED", "RESTART-FOR-UPDATE.flag")
        for index in range(3):
            for name in names:
                with self.subTest(location=index, marker=name), tempfile.TemporaryDirectory() as td:
                    kit = Path(td).resolve() / "kit"
                    runtime, staged = kit / "runtime", kit.parent / "staged"
                    marker = (kit, kit / "app", runtime)[index] / name
                    marker.parent.mkdir(parents=True)
                    marker.write_bytes(b"fixture stop")
                    before = set(kit.rglob("*"))
                    with (mock.patch.object(UPDATER, "_read_json", side_effect=AssertionError("read after stop")),
                          mock.patch.object(UPDATER, "_snapshot_signature_bundle", side_effect=AssertionError("snapshot after stop")),
                          mock.patch.object(UPDATER, "_verified_backups_newest_first", side_effect=AssertionError("scan after stop"))):
                        self.assertEqual(UPDATER.apply_update(kit, runtime, staged, "11.43.0"),
                                         (False, "stop_or_recovery_pending", None))
                        rc, notes = UPDATER.check_once(kit, runtime, None)
                        self.assertEqual(rc, 2)
                        self.assertIn("stop_or_recovery_pending", notes[0])
                        rc, notes = UPDATER.rollback_once(kit, runtime)
                        self.assertEqual(rc, 2)
                        self.assertIn("stop_or_recovery_pending", notes[0])
                    self.assertEqual(set(kit.rglob("*")), before)
                    self.assertEqual(marker.read_bytes(), b"fixture stop")

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_rollback_inputs_are_only_plain_single_link_runtime_markers(self):
        for name in ("ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json"):
            for kind in ("root", "app", "directory", "symlink", "hardlink"):
                with self.subTest(marker=name, kind=kind), tempfile.TemporaryDirectory() as td:
                    base = Path(td).resolve()
                    live, runtime, target = base / "kit", base / "kit/runtime", base / "synthetic-target"
                    runtime.mkdir(parents=True)
                    target.write_bytes(b"do not read or change")
                    folder = {"root": live, "app": live / "app"}.get(kind, runtime)
                    folder.mkdir(exist_ok=True)
                    marker = folder / name
                    if kind == "directory":
                        marker.mkdir()
                    elif kind == "symlink":
                        marker.symlink_to(target)
                    elif kind == "hardlink":
                        os.link(target, marker)
                    else:
                        marker.write_bytes(b"misplaced recovery marker")
                    before = marker.lstat()
                    with mock.patch.object(UPDATER, "_read_json", side_effect=AssertionError("recovery marker must hold before reads")):
                        rc, _ = UPDATER.rollback_once(live, runtime)
                    self.assertEqual(rc, 2)
                    self.assertTrue(os.path.samestat(marker.lstat(), before))
                    self.assertEqual(target.read_bytes(), b"do not read or change")
                    self.assertFalse(list(runtime.glob("failed-*")))

    def test_local_legacy_inventory_only_projects_ids_and_controls_a_probe_job(self):
        system = Path("System32")
        target = r"D:\\Khattri-Supreme-V1\\CORE-LIVE\\KHATTRI-SUPREME-V1\\app\\scripts\\auto_updater.py"
        for rc, state in ((0, None), (11, "legacy_v1_python_present"),
                          (12, "process_inventory_unavailable"), (1, "process_inventory_unavailable")):
            job = mock.Mock()
            job.poll.return_value = rc
            with mock.patch.object(BOOT, "system_directory", return_value=system), \
                 mock.patch.object(BOOT, "OwnedJob", return_value=job) as spawn:
                self.assertEqual(BOOT.legacy_python_conflict((Path(target),)), state)
            role, argv, cwd = spawn.call_args.args
            self.assertEqual((role, cwd), ("inventory", system))
            self.assertEqual(Path(argv[0]).name, "powershell.exe")
            self.assertIn("auto[_]updater.py", argv[-1])
            self.assertIn("-Property ProcessId -OperationTimeoutSec 8", argv[-1])
            self.assertNotIn("-ComputerName", argv[-1])
            self.assertNotIn("Stop-Process", argv[-1])
            job.drain.assert_called_once()
            job.close.assert_called_once()

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_old_backup_cannot_reinstall_legacy_launchers_under_existing_tasks(self):
        with tempfile.TemporaryDirectory() as td:
            live, backup = Path(td) / "live", Path(td) / "backup"
            for directory in (live, backup):
                for rel in UPDATER._OWNERSHIP_FILES:
                    path = directory / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text("guarded")
            self.assertTrue(UPDATER._same_owned_boot(live, backup))
            (backup / SUP.KEEPALIVE_SCRIPT).write_text("old")
            with mock.patch.object(UPDATER, "_verified_backups_newest_first", return_value=[(backup, "old")]):
                rc, notes = UPDATER.rollback_once(live, live / "runtime", require_owned_boot=True)
            self.assertEqual(rc, 2)
            self.assertIn("backup_ownership_contract_changed", notes[0])
            self.assertFalse((live / "runtime").exists())
            self.assertEqual((backup / SUP.KEEPALIVE_SCRIPT).read_text(), "old")

    @contextmanager
    def stopped_rollback_fixture(self, *, applied=False, restart_bytes=None):
        with tempfile.TemporaryDirectory(prefix="rollback-fixture-") as td:
            live = Path(td).resolve() / "kit"
            runtime = live / "runtime"
            backup = runtime / "backup-fixture"
            for root, version in ((live, "11.52.0"), (backup, "11.51.0")):
                for rel, raw in {"VERSION.json": json.dumps({"version": version}).encode(),
                                 "app/version.txt": version.encode(),
                                 "app/config/tokens.json": f"opaque synthetic bytes {version}".encode()}.items():
                    target = root / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(raw)
            preserved = {name: f"preserve {name}".encode() for name in (
                "ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json",
                "legal-upload-S04_NEW.intent.json", "legal-uploads-ledger.jsonl")}
            preserved["legal-upload-reservation.lock"] = b"\0" + b"a" * 64 + b"\nkit S04_NEW " + b"b" * 64 + b"\n"
            for name, raw in preserved.items():
                (runtime / name).write_bytes(raw)
            lock = runtime / "legal-upload-reservation.lock"
            runtime_before, lock_before = runtime.stat(), lock.stat()
            select_items = UPDATER._replaceable_root_items
            # Use the real preservation filter. Sort only to make the
            # injected failure occur after app was moved on every filesystem.
            with (mock.patch.object(UPDATER, "_verified_backups_newest_first", return_value=[(backup, "11.51.0")]),
                  mock.patch.object(UPDATER, "_replaceable_root_items",
                                    side_effect=lambda path: sorted(select_items(path), key=str.casefold))):
                yield live, runtime, backup
            self.assertTrue(os.path.samestat(runtime_before, runtime.stat()))
            self.assertTrue(os.path.samestat(lock_before, lock.stat()))
            for name, raw in preserved.items():
                if applied and name in {"ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json"}:
                    self.assertFalse((runtime / name).exists())
                else:
                    self.assertEqual((runtime / name).read_bytes(), raw)
            restart = runtime / "RESTART-FOR-UPDATE.flag"
            if restart_bytes is None:
                self.assertFalse(restart.exists())
            else:
                self.assertEqual(restart.read_bytes(), restart_bytes)
            self.assertEqual((runtime / "ROLLBACK-APPLIED.json").exists(), applied)

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_successful_rollback_rehearsal_only_consumes_original_fixture_inputs(self):
        with self.stopped_rollback_fixture(applied=True, restart_bytes=b"rollback 11.52.0 -> 11.51.0\n") as (live, runtime, _):
            with mock.patch.object(UPDATER, "_check_kit", return_value=(0, [])):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 0, notes)
            self.assertEqual((live / "app/version.txt").read_bytes(), b"11.51.0")
            parked, = runtime.glob("failed-*")
            self.assertEqual((parked / "app/version.txt").read_bytes(), b"11.52.0")
            report = json.loads((runtime / "ROLLBACK-APPLIED.json").read_bytes())
            self.assertEqual((report["from_version"], report["to_version"]), ("11.52.0", "11.51.0"))
            self.assertEqual((report["network_calls"], report["uploads_performed"]), (0, 0))
            self.assertIs(report["publish_authorized"], False)
            self.assertEqual(UPDATER.rollback_once(live, runtime)[0], 2)  # The new marker is a stop.

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_restart_signal_at_commit_is_not_overwritten_or_treated_as_success(self):
        contender = b"unexpected restart control; leave it alone"
        with self.stopped_rollback_fixture(restart_bytes=contender) as (live, runtime, _):
            restart = runtime / "RESTART-FOR-UPDATE.flag"
            open_path = Path.open

            def exclusive_race(path, *args, **kwargs):
                if path == restart:
                    with open_path(path, "xb") as stream:
                        stream.write(contender)
                return open_path(path, *args, **kwargs)

            with (mock.patch.object(Path, "open", exclusive_race),
                  mock.patch.object(UPDATER, "_check_kit", return_value=(0, []))):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 2, notes)
            self.assertIn("restart_signal_unverified_keep_stopped", notes[-1])

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_replaced_recovery_marker_holds_before_parking_even_if_bytes_match(self):
        with self.stopped_rollback_fixture() as (live, runtime, backup):
            marker = runtime / "ROLLBACK-REQUESTED.flag"
            original = runtime / "fixture-original-request"
            raw = marker.read_bytes()

            def replace_during_review(_runtime):
                marker.rename(original)
                marker.write_bytes(raw)
                return [(backup, "11.51.0")]

            with (mock.patch.object(UPDATER, "_verified_backups_newest_first", side_effect=replace_during_review),
                  mock.patch.object(UPDATER, "_check_kit", side_effect=AssertionError("unexpected swap"))):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 2, notes)
            self.assertIn("rollback_inputs_changed", notes[-1])
            self.assertEqual(original.read_bytes(), raw)
            self.assertEqual(marker.read_bytes(), raw)
            self.assertFalse(list(runtime.glob("failed-*")))
            self.assertEqual((live / "app/version.txt").read_bytes(), b"11.52.0")
            self.assertEqual((backup / "app/version.txt").read_bytes(), b"11.51.0")

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_stop_during_rollback_self_check_restores_both_fixture_copies(self):
        with self.stopped_rollback_fixture() as (live, runtime, backup):
            marker = runtime / "SECURITY-HALT"
            before = {p: p.read_bytes() for root in (live, backup) for p in (
                root / "VERSION.json", root / "app/version.txt", root / "app/config/tokens.json")}

            def valid_but_stopped(path):
                self.assertEqual(path, live)
                self.assertEqual((live / "app/version.txt").read_bytes(), b"11.51.0")
                marker.write_bytes(b"stop during fixture self-check")
                return 0, []

            with mock.patch.object(UPDATER, "_check_kit", side_effect=valid_but_stopped) as check:
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 2, notes)
            self.assertIn("fixture_state_restored", notes[-1])
            check.assert_called_once_with(live)
            self.assertEqual(marker.read_bytes(), b"stop during fixture self-check")
            self.assertEqual({p: p.read_bytes() for p in before}, before)
            self.assertFalse((runtime / UPDATER.SIGNATURE_RECEIPT_NAME).exists())

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_rollback_does_not_move_copies_through_an_unconfirmed_park_route(self):
        with self.stopped_rollback_fixture() as (live, runtime, _):
            moved = runtime / "fixture-park-moved"

            def change_route(_path):
                park, = runtime.glob("failed-*")
                park.rename(moved)
                park.symlink_to(moved, target_is_directory=True)
                return 0, []

            with mock.patch.object(UPDATER, "_check_kit", side_effect=change_route):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 2, notes)
            self.assertIn("compensation_unverified_keep_stopped", notes[-1])
            self.assertEqual((moved / "app/version.txt").read_bytes(), b"11.52.0")
            self.assertEqual((live / "app/version.txt").read_bytes(), b"11.51.0")

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_stop_that_moves_with_parked_app_holds_before_installing_backup(self):
        with self.stopped_rollback_fixture() as (live, runtime, backup):
            marker = live / "app/PAUSE"
            rename = os.rename

            def inject(source, target):
                if source == live / "app":
                    marker.mkdir()  # Existence also holds for a non-file entry.
                return rename(source, target)

            with (mock.patch.object(UPDATER.os, "rename", side_effect=inject),
                  mock.patch.object(UPDATER, "_check_kit", side_effect=AssertionError("stop before self-check"))):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 2, notes)
            self.assertIn("fixture_state_restored", notes[-1])
            self.assertTrue(marker.is_dir())
            self.assertEqual((live / "app/version.txt").read_bytes(), b"11.52.0")
            self.assertEqual((backup / "app/version.txt").read_bytes(), b"11.51.0")

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_failed_fixture_swap_does_not_retire_the_verified_backup(self):
        with self.stopped_rollback_fixture() as (live, runtime, backup):
            rename = os.rename

            def inject(source, target):
                if source == backup / "VERSION.json" and target == live / "VERSION.json":
                    raise OSError("synthetic rename failure")
                return rename(source, target)

            with mock.patch.object(UPDATER.os, "rename", side_effect=inject):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 1, notes)
            self.assertEqual((backup / "app/version.txt").read_bytes(), b"11.51.0")
            self.assertEqual((backup / "VERSION.json").read_bytes(), b'{"version": "11.51.0"}')
            self.assertEqual((live / "app/version.txt").read_bytes(), b"11.52.0")
            self.assertEqual((live / "VERSION.json").read_bytes(), b'{"version": "11.52.0"}')

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_failed_fixture_self_check_preserves_both_sets_of_bytes(self):
        with self.stopped_rollback_fixture() as (live, runtime, backup):
            backup_before = {p.relative_to(backup): p.read_bytes() for p in backup.rglob("*") if p.is_file()}
            with mock.patch.object(UPDATER, "_check_kit", return_value=(1, ["synthetic rejected rollback"])):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 1, notes)
            self.assertIn("self_check_failed", notes[-1])
            self.assertEqual({p.relative_to(backup): p.read_bytes() for p in backup.rglob("*") if p.is_file()}, backup_before)
            self.assertEqual((live / "app/config/tokens.json").read_bytes(), b"opaque synthetic bytes 11.52.0")

    @unittest.skipUnless(os.name == "posix", "legacy rollback rehearsal is POSIX-only")
    def test_failed_fixture_compensation_never_clobbers_an_unexpected_entry(self):
        with self.stopped_rollback_fixture() as (live, runtime, backup):
            rename = os.rename

            def inject(source, target):
                if source == backup / "VERSION.json" and target == live / "VERSION.json":
                    occupied = backup / "app"
                    occupied.mkdir()
                    (occupied / "new.txt").write_bytes(b"unexpected bytes, keep them too")
                    raise OSError("synthetic failure with unexpected target")
                return rename(source, target)

            with mock.patch.object(UPDATER.os, "rename", side_effect=inject):
                rc, notes = UPDATER.rollback_once(live, runtime)
            self.assertEqual(rc, 1, notes)
            self.assertIn("compensation_incomplete_keep_stopped", notes[-1])
            self.assertEqual((backup / "app/new.txt").read_bytes(), b"unexpected bytes, keep them too")
            self.assertEqual((live / "app/version.txt").read_bytes(), b"11.51.0")
            parked, = list(runtime.glob("failed-*"))
            self.assertEqual((parked / "app/version.txt").read_bytes(), b"11.52.0")
            self.assertEqual((live / "VERSION.json").read_bytes(), b'{"version": "11.52.0"}')

    def test_win32_mutex_wait_does_not_release_another_owner(self):
        fake = mock.Mock()
        fake.CreateMutexW.return_value = 12
        for code, acquired in ((BOOT.WAIT_TIMEOUT, False), (BOOT.WAIT_OBJECT_0, True), (BOOT.WAIT_ABANDONED, True)):
            fake.reset_mock()
            fake.WaitForSingleObject.return_value = code
            with BOOT.owner_lease(kernel=fake) as lease:
                self.assertEqual(lease, acquired)
                fake.ReleaseMutex.assert_not_called()
            self.assertEqual(fake.ReleaseMutex.call_count, int(acquired))
            fake.CloseHandle.assert_called_once_with(12)

    def test_probe_queries_only_live_membership_and_releases_handles(self):
        def member(_process, _job, result):
            result._obj.value = 1
            return 1

        for case in ("live", "exit_during_check", "not_a_member", "no_job", "no_process"):
            with self.subTest(case=case):
                kernel = mock.Mock()
                kernel.OpenProcess.return_value = 9 if case != "no_process" else None
                kernel.OpenJobObjectW.return_value = 12 if case != "no_job" else None
                kernel.IsProcessInJob.side_effect = member if case != "not_a_member" else None
                kernel.IsProcessInJob.return_value = 1
                kernel.WaitForSingleObject.side_effect = [
                    BOOT.WAIT_TIMEOUT, BOOT.WAIT_OBJECT_0 if case == "exit_during_check" else BOOT.WAIT_TIMEOUT,
                ]
                self.assertEqual(BOOT.owned_jobs_running({"worker": 91}, kernel=kernel, namespace="fixture"),
                                 case == "live")
                kernel.OpenProcess.assert_called_once_with(BOOT.PROCESS_QUERY_LIMITED_INFORMATION | BOOT.SYNCHRONIZE,
                                                          False, 91)
                if case != "no_process":
                    kernel.OpenJobObjectW.assert_called_once_with(BOOT.JOB_OBJECT_QUERY, False, "fixture.Job.worker")
                self.assertEqual([call.args[0] for call in kernel.CloseHandle.call_args_list],
                                 [] if case == "no_process" else [9] if case == "no_job" else [12, 9])
                kernel.TerminateJobObject.assert_not_called()
                kernel.CreateJobObjectW.assert_not_called()
        kernel = mock.Mock()
        for invalid in ({}, {"unknown": 91}, {"worker": True}, {"worker": 0},
                        {"worker": 91, "KHATTRI-SCHEDULER": 91}):
            self.assertFalse(BOOT.owned_jobs_running(invalid, kernel=kernel))
        self.assertEqual(kernel.mock_calls, [])

    def test_role_job_created_with_atomic_membership_or_not_at_all(self):
        fake = mock.Mock()
        fake.CreateJobObjectW.return_value = 12
        created = []

        def initialize(ptr, _count, _flags, size):
            size._obj.value = 120
            return ptr is not None

        def create(exe, command, proc_attr, thread_attr, inherit, flags, env, cwd, startup, info):
            created.append((exe, command.value, inherit, flags, startup._obj.lpAttributeList))
            info._obj.hProcess, info._obj.hThread, info._obj.dwProcessId = 9, 10, 987
            return True

        fake.InitializeProcThreadAttributeList.side_effect = initialize
        fake.CreateProcessW.side_effect = create
        with mock.patch.object(BOOT.C, "set_last_error", create=True), \
             mock.patch.object(BOOT.C, "get_last_error", side_effect=[0, BOOT.ERROR_INSUFFICIENT_BUFFER], create=True):
            tree = BOOT.OwnedJob("worker", ["C:\\Test Python\\python.exe", "-I", "-B", "C:\\path with spaces\\p.py"],
                                 "C:\\V1", kernel=fake)
        tree.close()
        self.assertEqual(tree.pid, 987)
        fake.SetInformationJobObject.assert_called_once()
        self.assertEqual(fake.UpdateProcThreadAttribute.call_args.args[2], BOOT.PROC_THREAD_ATTRIBUTE_JOB_LIST)
        self.assertEqual(fake.UpdateProcThreadAttribute.call_args.args[3][0], 12)
        self.assertEqual(created[0][2:4], (False, BOOT.CREATE_NO_WINDOW | BOOT.EXTENDED_STARTUPINFO_PRESENT))
        self.assertIn('"C:\\path with spaces\\p.py"', created[0][1])
        self.assertEqual([c.args[0] for c in fake.CloseHandle.call_args_list], [10, 12, 9])

        fake.reset_mock()
        with mock.patch.object(BOOT.C, "set_last_error", create=True), \
             mock.patch.object(BOOT.C, "get_last_error", return_value=BOOT.ERROR_ALREADY_EXISTS, create=True):
            with self.assertRaisesRegex(OSError, "prior_job_still_open"):
                BOOT.OwnedJob("worker", ["D:\\python.exe", "-c", "pass"], "D:\\", kernel=fake)
        fake.SetInformationJobObject.assert_not_called()
        fake.CreateProcessW.assert_not_called()

    def test_mirror_still_recognizes_existing_local_receipt(self):
        self.assertIn(SUP.STATUS_NAME, MIRROR.MIRRORABLE)
        self.assertNotIn(SUP.STATUS_NAME, MIRROR.FORBIDDEN_NAMES)

    def test_machine_contract_and_package_inventory(self):
        master = json.loads((ROOT / "config/supreme-v1-naming.json").read_text())
        self.assertEqual(master["windows_runtime"]["mutex"], BOOT.OWNER_MUTEX)
        self.assertEqual(master["windows_runtime"]["existing_tasks"], [SUP.LOGON_TASK, SUP.KEEPALIVE_TASK])
        self.assertEqual(master["windows_runtime"]["utc_offsets"], ["+00:00", "Z"])
        self.assertEqual(master["windows_runtime"]["ist_offset"], "+05:30")
        self.assertEqual(master["windows_runtime"]["ist_timezone"], "Asia/Kolkata")
        self.assertIs(master["boundaries"]["trading_finance_access"], False)
        files = load("kit_version").APP_FILES
        for rel in ("app/scripts/core_supervisor.py", "app/scripts/boot_preflight.py", "0-ONE-TAP-V1.cmd", "1-TAP-START-HERE.md"):
            self.assertIn(rel, files)
        self.assertEqual(len(files), 47)


@unittest.skipUnless(sys.platform == "win32", "requires native Windows Job Objects")
class NativeWindowsOwnershipTests(unittest.TestCase):
    """Synthetic processes only: no production mutex, tasks, port, or install."""
    def test_owner_death_drains_child_and_grandchild_not_an_unrelated_python(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            namespace = "Local\\KhattriV1-Test-" + uuid4().hex
            child = root / "child process.py"
            child.write_text("import os, subprocess, sys, time\nfrom pathlib import Path\n"
                             "proc=subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(45)'])\n"
                             "Path('test-pids').write_text(f'{os.getpid()} {proc.pid}')\n"
                             "time.sleep(45)\n")
            script = (
                "from runpy import run_path\nimport sys,time\nfrom pathlib import Path\n"
                "b=run_path(sys.argv[1]); root=Path(sys.argv[2]); space=sys.argv[3]\n"
                "with b['owner_lease'](name=space+'.Runner') as acquired:\n"
                "    assert acquired\n"
                "    job=b['OwnedJob']('worker',[sys.executable,'-I','-B',str(root/'child process.py')],root,namespace=space)\n"
                "    try:\n"
                "        deadline=time.monotonic()+10\n"
                "        while job.active_count()!=2 or not (root/'test-pids').is_file():\n"
                "            assert time.monotonic()<deadline\n"
                "            time.sleep(.05)\n"
                "        (root/'running').touch()\n"
                "        time.sleep(45)\n"
                "    finally:\n"
                "        job.close()\n"
            )
            exe = getattr(sys, "_base_executable", None) or sys.executable
            outside = subprocess.Popen([exe, "-I", "-B", "-c", "import time; time.sleep(40)"])
            try:
                owner = subprocess.Popen([exe, "-I", "-B", "-c", script, str(SCRIPTS / "boot_preflight.py"),
                                          str(root), namespace], cwd=root)
                try:
                    deadline = time.monotonic() + 12
                    while not (root / "running").is_file():
                        self.assertIsNone(owner.poll())
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.05)
                    with BOOT.owner_lease(name=namespace + ".Runner") as acquired:
                        self.assertFalse(acquired)
                    self.assertTrue(BOOT.prior_job_exists(namespace=namespace))
                    # Observe the original fixture handles, not a later PID lookup.
                    k = BOOT._kernel()
                    receipts = (root / "test-pids").read_text().split()
                    self.assertEqual(len(receipts), 2)
                    members = {"worker": int(receipts[0])}
                    self.assertTrue(BOOT.owned_jobs_running(members, namespace=namespace))
                    self.assertFalse(BOOT.owned_jobs_running({"worker": outside.pid}, namespace=namespace))
                    handles = []
                    try:
                        for pid in receipts:
                            handle = k.OpenProcess(BOOT.SYNCHRONIZE, False, int(pid))
                            self.assertTrue(handle)
                            handles.append(handle)
                            self.assertEqual(k.WaitForSingleObject(handle, 0), BOOT.WAIT_TIMEOUT)
                        owner.kill()  # Exact synthetic process handle; bypass Python finally.
                        owner.wait(5)
                        for handle in handles:
                            self.assertEqual(k.WaitForSingleObject(handle, 5000), BOOT.WAIT_OBJECT_0)
                        self.assertFalse(BOOT.owned_jobs_running(members, namespace=namespace))
                    finally:
                        for handle in handles:
                            k.CloseHandle(handle)
                    deadline = time.monotonic() + 5
                    while BOOT.prior_job_exists(namespace=namespace):
                        self.assertLess(time.monotonic(), deadline)
                        time.sleep(0.05)
                    with BOOT.owner_lease(name=namespace + ".Runner") as acquired:
                        self.assertTrue(acquired)
                    self.assertIsNone(outside.poll())
                finally:
                    if owner.poll() is None:
                        owner.kill()
                    owner.wait(5)
            finally:
                if outside.poll() is None:
                    outside.kill()
                outside.wait(5)


if __name__ == "__main__":
    unittest.main()


class StableSupervisorObservationTests(unittest.TestCase):
    raw=b'{"pid":619,"cycle":1,"updated_at_utc":"2026-11-25T17:08:30Z"}'

    def test_malformed_extensions_or_encoding_never_count_as_heartbeat(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'heartbeat.json'
            variants=[self.raw[:-1]+b',"extra":'+v+b'}' for v in (b'NaN',b'Infinity',b'1e9999')]
            variants.append(self.raw.decode().encode('utf-16'))
            for raw in variants:
                with self.subTest(size=len(raw)):
                    path.write_bytes(raw);self.assertIsNone(SUP._heartbeat(path))
                    self.assertEqual(path.read_bytes(),raw)

    def test_linked_parent_refused_before_open_for_progress_and_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);real=root/'real';real.mkdir();(real/'VERSION.json').write_bytes(self.raw)
            alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
            with mock.patch.object(SUP.os,'open',side_effect=AssertionError('no linked read')):
                self.assertEqual(SUP._read_report(alias/'VERSION.json'),{})
                with self.assertRaisesRegex(OSError,'version_unavailable'):SUP._manifest_id(alias)

    def test_initial_open_replacement_or_fifo_is_refused_without_blocking(self):
        kinds=['regular']+(['fifo'] if hasattr(os,'mkfifo') else [])
        for kind in kinds:
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as td:
                root=Path(td);path=root/'heartbeat.json';path.write_bytes(self.raw);real=SUP.os.open
                def swap(name,flags,*args,**kwargs):
                    if Path(name)==path:
                        path.rename(root/'parked')
                        if kind=='fifo':
                            self.assertTrue(flags & os.O_NONBLOCK);os.mkfifo(path)
                        else:path.write_bytes(self.raw)
                    return real(name,flags,*args,**kwargs)
                with mock.patch.object(SUP.os,'open',side_effect=swap):
                    self.assertIsNone(SUP._heartbeat(path))
                self.assertEqual((root/'parked').read_bytes(),self.raw)

    def test_parent_replaced_with_same_file_inode_is_not_a_stable_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);folder=root/'kit';folder.mkdir();path=folder/'VERSION.json';path.write_bytes(b'{}')
            real=SUP.os.open
            def swap(name,flags,*args,**kwargs):
                if Path(name)==path:
                    folder.rename(root/'parked');folder.mkdir();(root/'parked'/'VERSION.json').rename(path)
                return real(name,flags,*args,**kwargs)
            with mock.patch.object(SUP.os,'open',side_effect=swap),self.assertRaisesRegex(OSError,'version_unavailable'):
                SUP._manifest_id(folder)
            self.assertEqual(path.read_bytes(),b'{}')

    def test_invalid_heartbeat_cannot_start_sidecars_until_valid_progress_returns(self):
        with tempfile.TemporaryDirectory() as td:
            model=OwnedModel(Path(td))
            def step(m):
                if m.now==2:m.heartbeat.write_bytes(self.raw[:-1]+b',"extra":NaN}')
                if 2<=m.now<=6:self.assertEqual(set(m.jobs),{'worker'})
                if m.now==6:m.heartbeat.write_bytes(self.raw)
                if m.now==8:
                    self.assertEqual(len(m.jobs),6);m.interrupt()
            self.assertEqual(model.run(step),0)
            self.assertEqual(model.jobs,{})


class FinalLaunchInterlockTests(unittest.TestCase):
    def test_checked_job_does_not_spawn_when_initial_permission_is_false(self):
        spawn=mock.Mock()
        self.assertEqual(SUP._run_checked_job(spawn,'integrity',[],Path('kit'),lambda:False,
                                             timeout=10,sleep=lambda _:None,clock=lambda:0),2)
        spawn.assert_not_called()

    def test_instant_checked_job_cannot_report_success_after_halt_and_is_drained(self):
        job=SimpleNamespace(poll=lambda:0,drain=mock.Mock(),close=mock.Mock())
        allowed=mock.Mock(side_effect=[True,False]);spawn=mock.Mock(return_value=job)
        self.assertEqual(SUP._run_checked_job(spawn,'integrity',[],Path('kit'),allowed,
                                             timeout=10,sleep=lambda _:None,clock=lambda:0),2)
        spawn.assert_called_once();job.drain.assert_called_once();job.close.assert_called_once()

    def test_cutover_appearing_while_worker_arguments_are_prepared_prevents_worker_spawn(self):
        with tempfile.TemporaryDirectory() as td:
            model=OwnedModel(Path(td));real=SUP._worker_argv;marker=model.runtime/'CUTOVER-JOURNAL.json'
            def prepare(*args):
                argv=real(*args);marker.write_bytes(b'unresolved fixture');return argv
            with mock.patch.object(SUP,'_worker_argv',side_effect=prepare):
                self.assertEqual(model.run(lambda m:None),2)
            self.assertEqual(model.events_for('spawn','worker'),[])
            self.assertEqual(model.jobs,{})
            self.assertEqual(marker.read_bytes(),b'unresolved fixture')

    def test_stop_appearing_during_sidecar_arguments_prevents_spawn_and_drains_worker(self):
        with tempfile.TemporaryDirectory() as td:
            model=OwnedModel(Path(td));real=SUP._script_argv;marker=model.runtime/'STOP'
            def prepare(kit,rel,tail):
                argv=real(kit,rel,tail)
                if rel=='keep_awake.py':marker.write_bytes(b'fixture stop')
                return argv
            def step(m):
                if m.now==2:m.write_heartbeat(1)
            with mock.patch.object(SUP,'_script_argv',side_effect=prepare):
                self.assertEqual(model.run(step),2)
            self.assertEqual(len(model.events_for('spawn','worker')),1)
            for role,_,_ in model.roles:self.assertEqual(model.events_for('spawn',role),[])
            self.assertEqual(len(model.events_for('drain','worker')),1)
            self.assertEqual(model.jobs,{});self.assertEqual(marker.read_bytes(),b'fixture stop')


class VerifiedWorkerBufferTests(unittest.TestCase):
    def fixture(self,root):
        import hashlib
        raw=b'WINDOWS_PROCESS_MODEL = "synthetic-fixture"\n'
        for rel in SUP.WORKER_RELS:
            path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        (root/'VERSION.json').write_text(json.dumps({'builder':'tools/build_laptop_kit.py',
                                                   'worker_sha256':hashlib.sha256(raw).hexdigest()}))
        return raw

    def test_success_imports_verified_buffer_without_path_loader(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root)
            with mock.patch.object(SUP,'_load',side_effect=AssertionError('no path import')):
                mod=SUP._load_worker(root)
            self.assertEqual(mod.WINDOWS_PROCESS_MODEL,'synthetic-fixture')
            self.assertEqual(mod.__file__,str(root/SUP.WORKER_RELS[0]))

    def test_primary_substitution_while_twin_is_read_holds_before_compile(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);real=SUP._read_report_bytes
            def read(path,**kwargs):
                result=real(path,**kwargs)
                if path==root/SUP.WORKER_RELS[1]:(root/SUP.WORKER_RELS[0]).write_bytes(b'raise AssertionError("must not import")')
                return result
            with mock.patch.object(SUP,'_read_report_bytes',side_effect=read),mock.patch('builtins.compile',side_effect=AssertionError('must hold before compile')):
                self.assertIsNone(SUP._load_worker(root))

    def test_manifest_change_during_worker_read_holds(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);real=SUP._read_report_bytes
            def read(path,**kwargs):
                result=real(path,**kwargs)
                if path==root/SUP.WORKER_RELS[0]:(root/'VERSION.json').write_bytes(b'{}')
                return result
            with mock.patch.object(SUP,'_read_report_bytes',side_effect=read):self.assertIsNone(SUP._load_worker(root))

    def test_change_after_last_observation_cannot_change_executed_buffer(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);self.fixture(root);real=SUP.importlib.util.spec_from_loader
            def replace_then_spec(*args,**kwargs):
                (root/SUP.WORKER_RELS[0]).write_bytes(b'raise AssertionError("unverified bytes")')
                return real(*args,**kwargs)
            with mock.patch.object(SUP.importlib.util,'spec_from_loader',side_effect=replace_then_spec):
                mod=SUP._load_worker(root)
            self.assertEqual(mod.WINDOWS_PROCESS_MODEL,'synthetic-fixture')


class OwnedSupervisorReceiptTests(unittest.TestCase):
    def test_foreign_scratch_is_preserved_and_prior_receipt_not_replaced(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/SUP.STATUS_NAME;target.write_bytes(b'original');real=SUP.os.fsync
            def substitute(fd):
                real(fd);scratch=next(root.glob('.core-supervisor-*.tmp'))
                scratch.rename(root/'parked');scratch.write_bytes(b'foreign')
            with mock.patch.object(SUP.os,'fsync',side_effect=substitute),mock.patch('builtins.print') as output:
                SUP._receipt(root,'running',{},0)
            output.assert_called_once_with('V1_STATUS_HOLD reason=status_write_failed',flush=True)
            self.assertEqual(target.read_bytes(),b'original')
            self.assertEqual(next(root.glob('.core-supervisor-*.tmp')).read_bytes(),b'foreign')

    def test_hardlinked_receipt_refused_before_staging(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);other=root/'unrelated';other.write_bytes(b'preserve');os.link(other,root/SUP.STATUS_NAME)
            with mock.patch.object(SUP.tempfile,'mkstemp') as stage,mock.patch('builtins.print') as output:
                SUP._receipt(root,'running',{},0)
            stage.assert_not_called();self.assertEqual(other.read_bytes(),b'preserve')
            output.assert_called_once_with('V1_STATUS_HOLD reason=status_target_not_plain',flush=True)

    def test_concurrent_target_creation_is_preserved_then_normal_tick_recovers(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/SUP.STATUS_NAME;real=SUP.os.fsync
            def race(fd):real(fd);target.write_bytes(b'concurrent')
            with mock.patch.object(SUP.os,'fsync',side_effect=race),mock.patch('builtins.print'):
                SUP._receipt(root,'running',{},0)
            self.assertEqual(target.read_bytes(),b'concurrent');self.assertEqual(list(root.glob('.core-supervisor-*.tmp')),[])
            SUP._receipt(root,'stopped',{},1,'fixture')
            doc=json.loads(target.read_bytes());self.assertEqual(doc['supervisor_state'],'stopped')
            self.assertFalse(doc['publish_authorized'])

    def test_linked_parent_refused_before_staging(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);real=root/'real';real.mkdir();(real/'runtime').mkdir()
            alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
            with mock.patch.object(SUP.tempfile,'mkstemp') as stage,mock.patch('builtins.print') as output:
                SUP._receipt(alias/'runtime','running',{},0)
            stage.assert_not_called();self.assertEqual(list((real/'runtime').iterdir()),[])
            output.assert_called_once_with('V1_STATUS_HOLD reason=status_write_failed',flush=True)


class MalformedPackagedWorkerTests(unittest.TestCase):
    def test_digest_consistent_invalid_python_holds_before_module_creation(self):
        import hashlib
        samples=(b'def broken(:\n',b'# coding: made-up-encoding\n',b'\xff\xfeinvalid',b'valid = 1\x00')
        for raw in samples:
            with self.subTest(raw=raw),tempfile.TemporaryDirectory() as td:
                root=Path(td)
                for rel in SUP.WORKER_RELS:
                    path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
                (root/'VERSION.json').write_text(json.dumps({'builder':'tools/build_laptop_kit.py',
                    'worker_sha256':hashlib.sha256(raw).hexdigest()}))
                with mock.patch.object(SUP.importlib.util,'spec_from_loader',side_effect=AssertionError('no module for invalid source')):
                    self.assertIsNone(SUP._load_worker(root))

    def test_compile_resource_refusal_holds_without_importing(self):
        fixture=VerifiedWorkerBufferTests()
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);fixture.fixture(root)
            with mock.patch('builtins.compile',side_effect=RecursionError('synthetic compiler limit')):
                self.assertIsNone(SUP._load_worker(root))

    def test_runtime_failure_is_not_misreported_as_compile_refusal(self):
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);raw=b'raise RuntimeError("synthetic runtime failure")\n'
            for rel in SUP.WORKER_RELS:
                path=root/rel;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
            (root/'VERSION.json').write_text(json.dumps({'builder':'tools/build_laptop_kit.py',
                'worker_sha256':hashlib.sha256(raw).hexdigest()}))
            with self.assertRaisesRegex(RuntimeError,'synthetic runtime failure'):SUP._load_worker(root)
