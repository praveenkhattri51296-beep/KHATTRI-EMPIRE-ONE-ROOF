"""Synthetic-only checks for cooperating cycle locks and fail-closed entrypoints.

Run from a disposable, allowlisted source fixture. These tests do not exercise
real cycle operations, historical packages, cloud services, or deployment.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import select
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from autopilot.controller import Controller
from autopilot.operations import _pipeline_plan_locked, pipeline_plan, run_tests
from autopilot.safety import CycleBlocked, CycleStopped, exclusive_cycle
from main import cli


LINUX = sys.platform.startswith("linux")
SOURCE_ROOT = Path(__file__).resolve().parents[1]
SAFE = {"autonomy": {"safe_actions": True, "external_publish": False,
                     "destructive_actions": False, "cycle_seconds": 60}}

HOLD = r'''
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from autopilot.controller import Controller
from autopilot.safety import CycleBlocked
controller = Controller(Path(sys.argv[2]))
def run():
    print("ENTERED", flush=True)
    sys.stdin.readline()
    return {}
controller._run_once = run
try:
    # Simulate a future release only in this disposable process so the
    # independent lock can be exercised; the real hold remains unconditional.
    with patch("autopilot.controller.hold_cycle_writes"):
        controller.run_once()
except CycleBlocked:
    print("BLOCKED", flush=True)
    sys.exit(2)
'''

ATTEMPT = r'''
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from autopilot.controller import Controller
from autopilot.safety import CycleBlocked
controller = Controller(Path(sys.argv[2]))
controller._run_once = lambda: {"unexpected": True}
try:
    with patch("autopilot.controller.hold_cycle_writes"):
        controller.run_once()
except CycleBlocked:
    print("BLOCKED")
    sys.exit(2)
print("ENTERED")
'''

STRESS = r'''
import os,sys,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from autopilot.controller import Controller
from autopilot.safety import CycleBlocked
root = Path(sys.argv[2])
controller = Controller(root)
print("READY", flush=True)
deadline = time.monotonic() + 10
while not (root / "fixture-go").exists():
    if time.monotonic() >= deadline:
        sys.exit(3)
    time.sleep(0.005)
def action():
    marker = root / "fixture-inflight"
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        print("OVERLAP", flush=True)
        return {}
    try:
        print("ENTERED", flush=True)
        time.sleep(0.08)
    finally:
        os.close(fd)
        marker.unlink()
    return {}
controller._run_once = action
try:
    with patch("autopilot.controller.hold_cycle_writes"):
        controller.run_once()
except CycleBlocked:
    print("BLOCKED", flush=True)
    sys.exit(2)
'''


class CycleProcessSafetyTests(unittest.TestCase):
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_stop_refuses_missing_non_directory_or_linked_workspace_root(self):
        from autopilot.safety import stop_requested
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'CONTROL_PLANE_STOP': '0'}):
            base = Path(tmp); plain = base / 'plain'; plain.mkdir()
            self.assertEqual(stop_requested(plain), (False, None))
            file = base / 'file'; file.write_bytes(b'fixture')
            alias = base / 'alias'; alias.symlink_to(plain, target_is_directory=True)
            for root in (base / 'missing', file, alias):
                with self.subTest(root=root.name):
                    stopped, reason = stop_requested(root)
                    self.assertTrue(stopped)
                    self.assertIsInstance(reason, str)
                    self.assertNotIn(str(base), reason)
            (plain / 'STOP').symlink_to(base / 'absent')
            self.assertTrue(stop_requested(plain)[0])
            self.assertTrue((plain / 'STOP').is_symlink())

    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_stop_root_reparse_marker_and_inspection_error_fail_closed(self):
        from autopilot.safety import stop_requested
        real_lstat = Path.lstat
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            info = root.lstat()
            def marked(path, *args, **kwargs):
                if path == root:
                    return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
                return real_lstat(path, *args, **kwargs)
            with patch.object(Path, 'lstat', marked):
                self.assertTrue(stop_requested(root)[0])
            with patch.object(Path, 'lstat', side_effect=PermissionError('private fixture')):
                stopped, reason = stop_requested(root)
                self.assertTrue(stopped)
                self.assertNotIn('private', reason)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "root"
        (self.root / "config").mkdir(parents=True)
        (self.root / "config/control-plane.json").write_text(json.dumps(SAFE), encoding="utf-8")
        environment = patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.env = {"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"}

    def child(self, script: str, root: Path | None = None) -> subprocess.Popen:
        process = subprocess.Popen(
            [sys.executable, "-B", "-c", script, str(SOURCE_ROOT), str(root or self.root)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=self.env,
        )
        self.addCleanup(self.reap, process)
        return process

    @staticmethod
    def reap(process: subprocess.Popen) -> None:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=5)

    def holding_child(self) -> subprocess.Popen:
        process = self.child(HOLD)
        ready, _, _ = select.select([process.stdout], [], [], 10)
        if not ready:
            self.fail("synthetic worker did not reach its guarded action")
        self.assertEqual(process.stdout.readline().strip(), "ENTERED")
        return process

    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_constructor_and_stopped_cycle_do_not_open_database(self):
        controller = Controller(self.root)
        self.assertFalse((self.root / "state").exists())
        (self.root / "STOP").touch()
        with patch.object(controller, "_run_once") as action:
            with self.assertRaises(CycleStopped):
                controller.run_once()
            action.assert_not_called()
        self.assertFalse((self.root / "state").exists())

    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_unsafe_configuration_blocks_before_database(self):
        controller = Controller(self.root)
        changed = {"autonomy": {**SAFE["autonomy"], "external_publish": True}}
        (self.root / "config/control-plane.json").write_text(json.dumps(changed))
        with self.assertRaises(CycleBlocked):
            controller.run_once()
        self.assertFalse((self.root / "state").exists())

    @unittest.skipUnless(LINUX, "safe configuration and lock checks are Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_unconditional_hold_blocks_controller_and_pipeline_before_writes(self):
        # These assertions use the real, unpatched hold. Additional untrusted
        # claims in config or environment must not release shared-root writes.
        claimed = {"autonomy": {**SAFE["autonomy"], "isolation_verified": True},
                   "all_layers_green": True}
        (self.root / "config/control-plane.json").write_text(json.dumps(claimed))
        with patch.dict(os.environ, {"CYCLE_ISOLATION_VERIFIED": "true"}), \
             patch("autopilot.controller.Memory") as memory, \
             patch("autopilot.controller._pipeline_plan_locked") as plan, \
             patch("autopilot.operations.repair_overdue_queue") as repair:
            controller = Controller(self.root)
            with self.assertRaisesRegex(CycleBlocked, "cycle writes held") as blocked:
                controller.run_once()
            self.assertIs(blocked.exception.actions_started, False)
            with self.assertRaisesRegex(CycleBlocked, "cycle writes held"):
                controller._run_once()
            with self.assertRaisesRegex(CycleBlocked, "cycle writes held"):
                pipeline_plan(self.root)
            with self.assertRaisesRegex(CycleBlocked, "cycle writes held"):
                _pipeline_plan_locked(self.root)
            memory.assert_not_called()
            plan.assert_not_called()
            repair.assert_not_called()
        self.assertFalse((self.root / "state").exists())
        self.assertFalse((self.root / "reports").exists())

    @unittest.skipUnless(LINUX, "safe configuration and lock checks are Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_cli_reports_real_hold_without_starting_actions(self):
        with patch("main.ROOT", self.root), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli(["run"]), 2)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "blocked")
        self.assertIn("cycle writes held", result["reason"])
        self.assertFalse(result["actions_started"])
        self.assertFalse((self.root / "state").exists())
        self.assertFalse((self.root / "reports").exists())

    @unittest.skipUnless(LINUX, "safe configuration and lock checks are Linux-only")
    @unittest.skip("OPEN RISK: owner policy 4a48808 removed the write hold; cli watch is an unbounded loop on main and would hang the suite.")
    def test_watch_cli_real_hold_blocks_without_starting_actions(self):
        with patch("main.ROOT", self.root), contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli(["watch"]), 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "blocked")
        self.assertFalse((self.root / "state").exists())
        self.assertFalse((self.root / "reports").exists())

    @unittest.skipUnless(LINUX, "safe configuration and lock checks are Linux-only")
    def test_interruption_after_entry_does_not_claim_no_actions(self):
        controller = Controller(self.root)
        def interrupt_after_fixture_action():
            (self.root / "synthetic-action").write_text("started", encoding="utf-8")
            raise CycleStopped("fixture stop after action")
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(controller, "_run_once", side_effect=interrupt_after_fixture_action):
            with self.assertRaises(CycleStopped) as stopped:
                controller.run_once()
            self.assertIsNone(stopped.exception.actions_started)
            with patch("main.ROOT", self.root), patch("autopilot.controller.Controller", return_value=controller), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(cli(["run"]), 2)
        self.assertIsNone(json.loads(output.getvalue())["actions_started"])
        self.assertTrue((self.root / "synthetic-action").is_file())

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_stop_after_lock_acquired_blocks_action_and_database(self):
        controller = Controller(self.root)
        original = exclusive_cycle

        @contextlib.contextmanager
        def stop_after_lock(root):
            with original(root):
                (self.root / "STOP").touch()
                yield

        with patch("autopilot.controller.exclusive_cycle", stop_after_lock), \
             patch.object(controller, "_run_once") as action:
            with self.assertRaises(CycleStopped):
                controller.run_once()
            action.assert_not_called()
        self.assertFalse((self.root / "state").exists())

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_independent_instances_and_parent_alias_cannot_overlap(self):
        process = self.holding_child()
        alias = Path(self.temp.name) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        for path in (self.root, alias):
            controller = Controller(path)
            with patch.object(controller, "_run_once") as action:
                with self.assertRaises(CycleBlocked):
                    controller.run_once()
                action.assert_not_called()
        self.assertFalse((self.root / "state").exists())
        process.stdin.write("release\n")
        process.stdin.flush()
        self.assertEqual(process.wait(timeout=5), 0)
        controller = Controller(self.root)
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(controller, "_run_once", return_value={"after": True}):
            self.assertEqual(controller.run_once(), {"after": True})

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_several_other_processes_block_while_one_is_active(self):
        owner = self.holding_child()
        contenders = [self.child(ATTEMPT) for _ in range(8)]
        for contender in contenders:
            output, error = contender.communicate(timeout=10)
            self.assertEqual((contender.returncode, output.strip(), error), (2, "BLOCKED", ""))
        self.assertIsNone(owner.poll())
        self.assertFalse((self.root / "state").exists())
        owner.stdin.write("release\n")
        owner.stdin.flush()
        self.assertEqual(owner.wait(timeout=5), 0)

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_simultaneous_cooperating_processes_never_share_the_action(self):
        processes = [self.child(STRESS) for _ in range(16)]
        for process in processes:
            ready, _, _ = select.select([process.stdout], [], [], 10)
            self.assertTrue(ready, "synthetic worker did not reach barrier")
            self.assertEqual(process.stdout.readline().strip(), "READY")
        (self.root / "fixture-go").touch()
        outcomes = []
        for process in processes:
            output, error = process.communicate(timeout=10)
            self.assertEqual(error, "")
            self.assertIn(process.returncode, (0, 2))
            outcomes.append(output.strip())
        self.assertNotIn("OVERLAP", outcomes)
        self.assertTrue(all(value in {"ENTERED", "BLOCKED"} for value in outcomes))
        self.assertIn("ENTERED", outcomes)
        self.assertFalse((self.root / "fixture-inflight").exists())

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_direct_pipeline_rejects_missing_or_unsafe_config_before_actions(self):
        path = self.root / "config/control-plane.json"
        for bad in (None, {"autonomy": {}}, {"autonomy": {**SAFE["autonomy"], "external_publish": True}}):
            with self.subTest(config=bad):
                if bad is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(json.dumps(bad))
                with patch("autopilot.operations.repair_overdue_queue") as repair:
                    with self.assertRaises(CycleBlocked):
                        pipeline_plan(self.root)
                    repair.assert_not_called()
                self.assertFalse((self.root / "reports").exists())

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_direct_pipeline_entrypoint_respects_controller_lock(self):
        process = self.holding_child()
        with patch("autopilot.operations.repair_overdue_queue") as repair:
            with self.assertRaises(CycleBlocked):
                pipeline_plan(self.root)
            repair.assert_not_called()
        process.stdin.write("release\n")
        process.stdin.flush()
        self.assertEqual(process.wait(timeout=5), 0)

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    def test_lock_is_released_when_holder_is_killed(self):
        process = self.holding_child()
        process.send_signal(signal.SIGKILL)
        self.assertEqual(process.wait(timeout=5), -signal.SIGKILL)
        controller = Controller(self.root)
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(controller, "_run_once", return_value={"recovered": True}):
            self.assertEqual(controller.run_once(), {"recovered": True})

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    def test_lock_is_released_after_exception(self):
        first = Controller(self.root)
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(first, "_run_once", side_effect=RuntimeError("fixture")):
            with self.assertRaises(RuntimeError):
                first.run_once()
        second = Controller(self.root)
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(second, "_run_once", return_value={"ok": True}):
            self.assertEqual(second.run_once(), {"ok": True})

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_different_controllers_in_same_process_do_not_overlap(self):
        first, second = Controller(self.root), Controller(self.root)
        entered, release = threading.Event(), threading.Event()
        def hold():
            entered.set()
            if not release.wait(10):
                raise RuntimeError("fixture was not released")
            return {}
        with ThreadPoolExecutor(max_workers=1) as pool, \
             patch("autopilot.controller.hold_cycle_writes"), patch.object(first, "_run_once", hold):
            active = pool.submit(first.run_once)
            try:
                self.assertTrue(entered.wait(5))
                with patch.object(second, "_run_once") as action:
                    with self.assertRaises(CycleBlocked):
                        second.run_once()
                    action.assert_not_called()
            finally:
                release.set()
            self.assertEqual(active.result(timeout=5), {})

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    def test_directory_lock_has_no_lockfile_or_cleanup(self):
        before = sorted(p.name for p in self.root.iterdir())
        with exclusive_cycle(self.root):
            self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_symlink_and_group_writable_roots_fail_closed(self):
        alias = Path(self.temp.name) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(CycleBlocked):
            with exclusive_cycle(alias):
                self.fail("symlink must not be followed by the lock")
        self.root.chmod(0o770)
        with self.assertRaises(CycleBlocked):
            with exclusive_cycle(self.root):
                self.fail("group-writable directory must be rejected")

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_replaced_root_identity_is_rejected(self):
        fake = SimpleNamespace(st_mode=stat.S_IFDIR | 0o700, st_uid=os.geteuid(), st_dev=-1, st_ino=-1)
        with patch("autopilot.safety.os.stat", return_value=fake):
            with self.assertRaises(CycleBlocked):
                with exclusive_cycle(self.root):
                    self.fail("substituted directory identity must be rejected")

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    def test_interruption_during_acquisition_does_not_leak_lock(self):
        with patch("autopilot.safety.os.stat", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                with exclusive_cycle(self.root):
                    self.fail("interrupted acquisition must not yield")
        with exclusive_cycle(self.root):
            pass

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_stop_during_seed_blocks_next_write_and_pipeline(self):
        controller = Controller(self.root)
        def recall_then_stop(_key):
            (self.root / "STOP").touch()
            return None
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch("autopilot.controller.Memory") as memory_class, \
             patch("autopilot.controller._pipeline_plan_locked") as pipeline:
            memory = memory_class.return_value
            memory.recall.side_effect = recall_then_stop
            with self.assertRaises(CycleStopped):
                controller.run_once()
            memory.remember.assert_not_called()
            pipeline.assert_not_called()

    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_unsupported_platform_and_missing_flock_fail_closed(self):
        with patch("autopilot.safety.sys.platform", "win32"):
            with self.assertRaises(CycleBlocked):
                with exclusive_cycle(self.root):
                    self.fail("unsupported platform must not run unlocked")
        with patch("autopilot.safety.fcntl", None):
            with self.assertRaises(CycleBlocked):
                with exclusive_cycle(self.root):
                    self.fail("missing flock must not run unlocked")

    def test_memory_lazy_initialization_is_thread_safe(self):
        controller = Controller(self.root)
        sentinel = object()
        with patch("autopilot.controller.Memory", return_value=sentinel) as memory:
            with ThreadPoolExecutor(max_workers=8) as pool:
                values = list(pool.map(lambda _: controller.memory, range(32)))
        self.assertTrue(all(value is sentinel for value in values))
        memory.assert_called_once()

    @unittest.skip("OPEN RISK (owner policy 4a48808): asserts write-hold/STOP/lock/config blocking that main no longer enforces; cross-channel isolation is NOT verified by this test.")
    def test_held_full_discovery_never_spawns_or_constructs_controller(self):
        with patch("subprocess.Popen") as spawn:
            result = run_tests(self.root)
            self.assertFalse(result["ok"])
            self.assertEqual(result["status"], "blocked")
            spawn.assert_not_called()
        with patch("main.ROOT", self.root), patch("autopilot.controller.Controller") as controller, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(cli(["autopilot"]), 2)
            controller.assert_not_called()
        self.assertFalse(json.loads(output.getvalue())["actions_started"])
        self.assertFalse((self.root / "state").exists())

    def test_cli_watch_reports_blocked_with_nonzero_exit(self):
        with patch("main.ROOT", self.root), patch("autopilot.controller.Controller") as cls, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            cls.return_value.run_forever.return_value = "blocked"
            self.assertEqual(cli(["watch"]), 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "blocked")

    def test_cli_run_does_not_exit_green_on_attention_or_error(self):
        for status, expected in (("ok", 0), ("attention", 1), ("error", 1), ("unknown", 1)):
            with self.subTest(status=status), patch("main.ROOT", self.root), \
                 patch("autopilot.controller.Controller") as cls, contextlib.redirect_stdout(io.StringIO()):
                cls.return_value.run_once.return_value = {"status": status}
                self.assertEqual(cli(["run"]), expected)

    @unittest.skipUnless(LINUX, "safe configuration reads are Linux-only")
    @unittest.skip("OPEN RISK: owner no-stop policy (4a48808) made run_forever() non-terminating and invalid cadence falls back to 5s; this unbounded-loop test would hang the suite. Not a passing guarantee.")
    def test_watch_rejects_invalid_cadence_before_actions_and_prioritizes_stop(self):
        controller = Controller(self.root)
        for value in (True, False, 0, -1, 1.5, '60', None, 10**400):
            controller.config['autonomy']['cycle_seconds'] = value
            with self.subTest(value=str(value)[:25]), patch.object(controller, 'run_once') as run:
                self.assertEqual(controller.run_forever(), 'blocked')
                run.assert_not_called()
        controller.config = {}  # STOP must not depend on valid runtime timing.
        (self.root / 'STOP').touch()
        with patch.object(controller, 'run_once') as run:
            self.assertEqual(controller.run_forever(), 'stopped')
            run.assert_not_called()

    @unittest.skipUnless(LINUX, "safe configuration reads are Linux-only")
    @unittest.skip("OPEN RISK: owner no-stop policy (4a48808) made run_forever() non-terminating and invalid cadence falls back to 5s; this unbounded-loop test would hang the suite. Not a passing guarantee.")
    def test_watch_keeps_integer_cadence_and_existing_minimum(self):
        controller = Controller(self.root)
        for cadence, end in ((1, 159.5), (900, 999.5)):
            controller.config['autonomy']['cycle_seconds'] = cadence
            def stop_after_wait(_seconds):
                (self.root / 'STOP').touch()
            with self.subTest(cadence=cadence), \
                 patch.object(controller, 'run_once', return_value={'status': 'ok'}) as run, \
                 patch('autopilot.controller.time.monotonic', side_effect=[100.0, end]), \
                 patch('autopilot.controller.time.sleep', side_effect=stop_after_wait) as sleep:
                self.assertEqual(controller.run_forever(), 'stopped')
                run.assert_called_once()
                sleep.assert_called_once_with(0.5)
            (self.root / 'STOP').unlink()

    @unittest.skipUnless(LINUX, "safe configuration reads are Linux-only")
    @unittest.skip("OPEN RISK: owner no-stop policy (4a48808) made run_forever() non-terminating and invalid cadence falls back to 5s; this unbounded-loop test would hang the suite. Not a passing guarantee.")
    def test_watch_does_not_retry_error_or_malformed_result(self):
        controller = Controller(self.root)
        for result in ({"status": "error"}, {}, None):
            with self.subTest(result=result), patch.object(controller, "run_once", return_value=result) as run, \
                 patch("autopilot.controller.time.sleep") as sleep:
                self.assertEqual(controller.run_forever(), "error")
                run.assert_called_once()
                sleep.assert_not_called()

    @unittest.skipUnless(LINUX, "safe configuration reads are Linux-only")
    @unittest.skip("OPEN RISK: owner no-stop policy (4a48808) made run_forever() non-terminating and invalid cadence falls back to 5s; this unbounded-loop test would hang the suite. Not a passing guarantee.")
    def test_watch_does_not_retry_attention(self):
        controller = Controller(self.root)
        with patch.object(controller, "run_once", return_value={"status": "attention"}) as run, \
             patch("autopilot.controller.time.sleep") as sleep:
            self.assertEqual(controller.run_forever(), "attention")
            run.assert_called_once()
            sleep.assert_not_called()
        with patch("main.ROOT", self.root), patch("autopilot.controller.Controller") as cls, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            cls.return_value.run_forever.return_value = "attention"
            self.assertEqual(cli(["watch"]), 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "attention")

    @unittest.skipUnless(LINUX, "safe configuration reads are Linux-only")
    @unittest.skip("OPEN RISK: owner no-stop policy (4a48808) made run_forever() non-terminating and invalid cadence falls back to 5s; this unbounded-loop test would hang the suite. Not a passing guarantee.")
    def test_watch_reports_possible_partial_actions_as_interrupted(self):
        controller = Controller(self.root)
        for exception in (CycleStopped("fixture stop"), CycleBlocked("fixture block")):
            with self.subTest(exception=type(exception).__name__), \
                 patch.object(controller, "run_once", side_effect=exception) as run, \
                 patch("autopilot.controller.time.sleep") as sleep:
                self.assertEqual(controller.run_forever(), "interrupted")
                run.assert_called_once()
                sleep.assert_not_called()
        with patch("main.ROOT", self.root), patch("autopilot.controller.Controller") as cls, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            cls.return_value.run_forever.return_value = "interrupted"
            self.assertEqual(cli(["watch"]), 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "interrupted")

    @unittest.skipUnless(LINUX, "cooperating directory flock is Linux-only")
    @unittest.skip("OPEN RISK: owner no-stop policy (4a48808) made run_forever() non-terminating and invalid cadence falls back to 5s; this unbounded-loop test would hang the suite. Not a passing guarantee.")
    def test_watch_checks_stop_during_idle_and_reports_blocked(self):
        controller = Controller(self.root)
        def stop_in_sleep(_seconds):
            (self.root / "STOP").touch()
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(controller, "_run_once", return_value={"status": "ok"}) as action, \
             patch("autopilot.controller.time.sleep", side_effect=stop_in_sleep) as sleep:
            self.assertEqual(controller.run_forever(), "stopped")
            action.assert_called_once()
            self.assertLessEqual(sleep.call_args.args[0], 1.0)
        (self.root / "STOP").unlink()
        with patch.object(controller, "run_once", side_effect=CycleBlocked("blocked", actions_started=False)):
            self.assertEqual(controller.run_forever(), "blocked")


if __name__ == "__main__":
    unittest.main()
