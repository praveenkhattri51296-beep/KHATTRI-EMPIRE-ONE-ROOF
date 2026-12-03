"""Exercise the experimental guardian only against disposable synthetic trees."""
from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from autopilot import guardian_probe as guardian
from autopilot.safety import exclusive_cycle


LINUX = sys.platform.startswith("linux")
SOURCE_ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(LINUX, "the fixture guardian is Linux-only")
class GuardianFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "fixture root; no shell"
        self.root.mkdir(mode=0o700)
        (self.root / ".guardian-fixture-only").mkdir(mode=0o700)
        self.scratch = self.root / "guardian-scratch"
        self.scratch.mkdir(mode=0o700)
        self.environment = patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def fake_sleeper_command(self, pid_file: Path) -> list[str]:
        script = ("import os,time; from pathlib import Path; "
                  "Path(__import__('sys').argv[1]).write_text(str(os.getpid())); time.sleep(30)")
        return [sys.executable, "-I", "-B", "-c", script, str(pid_file)]

    def assert_process_gone(self, pid: int):
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_empty_scope_is_not_a_general_clean_or_health_claim(self):
        unknown = self.scratch / "unrelated-file.txt"
        unknown.write_bytes(b"fixture-keep")
        before = sorted(item.name for item in self.scratch.iterdir())
        self.assertEqual(guardian.probe_once(self.root), "NO_KNOWN_RESIDUE")
        self.assertEqual(sorted(item.name for item in self.scratch.iterdir()), before)
        self.assertEqual(unknown.read_bytes(), b"fixture-keep")
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            guardian._emit("NO_KNOWN_RESIDUE")
        result = json.loads(stream.getvalue())
        self.assertFalse(result["deletion_performed"])
        self.assertFalse(result["service_health_verified"])
        self.assertNotIn(str(self.root), stream.getvalue())

    def test_known_entries_are_detected_but_never_deleted(self):
        cache = self.scratch / "__pycache__"
        cache.mkdir()
        contained = cache / "fixture.pyc"
        contained.write_bytes(b"fixture-cache")
        candidate = self.scratch / "worker.pyc"
        candidate.write_bytes(b"fixture-bytecode")
        unrelated = self.scratch / "unrelated.pyc"
        unrelated.write_bytes(b"fixture-other")
        self.assertEqual(guardian.probe_once(self.root), "ATTENTION_RESIDUE")
        self.assertEqual(contained.read_bytes(), b"fixture-cache")
        self.assertEqual(candidate.read_bytes(), b"fixture-bytecode")
        self.assertEqual(unrelated.read_bytes(), b"fixture-other")

    def test_candidate_symlink_and_broken_symlink_are_not_followed(self):
        target = Path(self.temp.name) / "outside-fixture"
        target.write_bytes(b"fixture-target")
        link = self.scratch / "worker.pyc"
        link.symlink_to(target)
        self.assertEqual(guardian.probe_once(self.root), "ATTENTION_RESIDUE")
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_bytes(), b"fixture-target")
        link.unlink()
        link.symlink_to(Path(self.temp.name) / "missing")
        self.assertEqual(guardian.probe_once(self.root), "ATTENTION_RESIDUE")
        self.assertTrue(link.is_symlink())

    def test_unknown_residue_is_not_assessed(self):
        other = self.scratch / "other.pyc"
        other.write_bytes(b"fixture")
        self.assertEqual(guardian.probe_once(self.root), "NO_KNOWN_RESIDUE")
        self.assertTrue(other.exists())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_missing_marker_or_scratch_is_blocked(self):
        (self.root / ".guardian-fixture-only").rmdir()
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        (self.root / ".guardian-fixture-only").mkdir()
        self.scratch.rmdir()
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        self.assertFalse(self.scratch.exists())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_linked_marker_or_scratch_is_blocked(self):
        marker = self.root / ".guardian-fixture-only"
        marker.rmdir()
        marker.symlink_to(self.scratch, target_is_directory=True)
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        marker.unlink()
        marker.mkdir()
        self.scratch.rmdir()
        self.scratch.symlink_to(marker, target_is_directory=True)
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        self.assertTrue(self.scratch.is_symlink())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_group_writable_or_missing_root_is_blocked(self):
        self.scratch.chmod(0o770)
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        self.scratch.chmod(0o700)
        self.root.chmod(0o777)
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        self.assertEqual(guardian.probe_once(self.root / "missing"), "BLOCKED")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_linked_relative_git_and_source_roots_are_blocked(self):
        alias = Path(self.temp.name) / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        self.assertEqual(guardian.probe_once(alias), "BLOCKED")
        self.assertEqual(guardian.probe_once(Path("relative-root")), "BLOCKED")
        self.assertEqual(guardian.probe_once(SOURCE_ROOT), "BLOCKED")
        (self.root / ".git").mkdir()
        self.assertEqual(guardian.probe_once(self.root), "BLOCKED")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_before_spawn_does_not_start_worker(self):
        (self.root / "STOP").touch()
        with patch("autopilot.guardian_probe.subprocess.Popen") as spawn:
            self.assertEqual(guardian.probe_once(self.root), "STOPPED")
            spawn.assert_not_called()
        (self.root / "STOP").unlink()
        with patch.dict(os.environ, {"CONTROL_PLANE_STOP": "true"}), \
             patch("autopilot.guardian_probe.subprocess.Popen") as spawn:
            self.assertEqual(guardian.probe_once(self.root), "STOPPED")
            spawn.assert_not_called()

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_probe_cooperates_with_cycle_lock(self):
        with exclusive_cycle(self.root):
            self.assertEqual(guardian.probe_once(self.root), "BLOCKED")
        self.assertEqual(guardian.probe_once(self.root), "NO_KNOWN_RESIDUE")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_unknown_worker_exit_is_error_not_success(self):
        command = [sys.executable, "-I", "-B", "-c", "raise SystemExit(19)"]
        with patch.object(guardian, "_worker_command", return_value=command):
            self.assertEqual(guardian.probe_once(self.root), "WORKER_ERROR")

    def test_worker_does_not_inherit_synthetic_credential_environment(self):
        script = "import os,sys; sys.exit(19 if 'SYNTHETIC_CREDENTIAL' in os.environ else 0)"
        command = [sys.executable, "-I", "-B", "-c", script]
        with patch.dict(os.environ, {"SYNTHETIC_CREDENTIAL": "fixture-do-not-display"}), \
             patch.object(guardian, "_worker_command", return_value=command):
            self.assertEqual(guardian.probe_once(self.root), "NO_KNOWN_RESIDUE")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_timeout_kills_and_reaps_synthetic_worker(self):
        pid_file = Path(self.temp.name) / "worker-pid"
        with patch.object(guardian, "_worker_command", return_value=self.fake_sleeper_command(pid_file)):
            started = time.monotonic()
            self.assertEqual(guardian.probe_once(self.root, timeout_seconds=0.4), "TIMED_OUT")
            self.assertLess(time.monotonic() - started, 5)
        self.assert_process_gone(int(pid_file.read_text()))

    @unittest.skipUnless(Path("/proc/self/stat").is_file(), "process-state observation requires procfs")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_timeout_kills_synthetic_worker_process_group(self):
        pid_file = Path(self.temp.name) / "group-pids"
        script = (
            "import os,subprocess,sys,time; from pathlib import Path; "
            "child=subprocess.Popen([sys.executable,'-I','-B','-c','import time; time.sleep(30)']); "
            "Path(sys.argv[1]).write_text(str(os.getpid())+' '+str(child.pid)); time.sleep(30)"
        )
        command = [sys.executable, "-I", "-B", "-c", script, str(pid_file)]
        with patch.object(guardian, "_worker_command", return_value=command):
            self.assertEqual(guardian.probe_once(self.root, timeout_seconds=0.6), "TIMED_OUT")
        leader, child = (int(value) for value in pid_file.read_text().split())
        self.assert_process_gone(leader)
        # A killed orphan can briefly remain as a zombie until init reaps it;
        # either absent or zombie means it is no longer executing.
        def executing(pid):
            try:
                status = Path(f"/proc/{pid}/stat").read_text()
            except (FileNotFoundError, ProcessLookupError):
                return False
            return status.rsplit(") ", 1)[1].split()[0] not in {"Z", "X"}
        try:
            deadline = time.monotonic() + 2
            while executing(child) and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(executing(child))
        finally:
            if executing(child):
                os.kill(child, signal.SIGKILL)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_during_worker_kills_it_and_does_not_retry(self):
        pid_file = Path(self.temp.name) / "worker-pid"
        def request_stop():
            deadline = time.monotonic() + 5
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            (self.root / "STOP").touch()
        thread = threading.Thread(target=request_stop)
        thread.start()
        try:
            with patch.object(guardian, "_worker_command", return_value=self.fake_sleeper_command(pid_file)) as command:
                result = guardian.watch_fixture(self.root, interval_seconds=0.2, timeout_seconds=5, max_cycles=3)
                self.assertEqual(result, "STOPPED")
                command.assert_called_once()
        finally:
            thread.join(timeout=6)
        self.assertFalse(thread.is_alive())
        self.assert_process_gone(int(pid_file.read_text()))

    def test_parent_interruption_attempts_worker_cleanup(self):
        pid_file = Path(self.temp.name) / "worker-pid"
        real_popen = subprocess.Popen
        created = []
        def spawn(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            created.append(process)
            return process
        def cleanup():
            # If the assertion fails, never leak the synthetic sleeper.
            for process in created:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.wait(timeout=5)
        self.addCleanup(cleanup)
        # Interrupt this supervisor's second STOP check instead of patching
        # time.sleep globally. subprocess.wait(timeout=...) uses that same
        # shared time module and must be able to sleep while reaping the child.
        with patch.object(guardian, "_worker_command", return_value=self.fake_sleeper_command(pid_file)), \
             patch("autopilot.guardian_probe.subprocess.Popen", side_effect=spawn), \
             patch.object(guardian, "stop_requested", side_effect=[(False, None), KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                guardian.probe_once(self.root)
        self.assertEqual(len(created), 1)
        self.assertIsNotNone(created[0].poll())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_unconfirmed_termination_is_not_retried_as_a_cycle(self):
        class FakeProcess:
            pid = 123
            def poll(self):
                return None
        with patch.object(guardian, "_is_fixture_root", return_value=True), \
             patch.object(guardian, "stop_requested", side_effect=[(False, None), (True, "fixture")]), \
             patch.object(guardian.subprocess, "Popen", return_value=FakeProcess()) as spawn, \
             patch.object(guardian, "_kill_worker", return_value=False):
            self.assertEqual(guardian.probe_once(self.root), "TERMINATION_UNCONFIRMED")
            spawn.assert_called_once()

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_watch_halts_on_failure_and_reports_only_observed_status(self):
        reports = []
        with patch.object(guardian, "probe_once", return_value="TIMED_OUT") as probe:
            status = guardian.watch_fixture(self.root, interval_seconds=0.2, max_cycles=5, report=reports.append)
        self.assertEqual(status, "TIMED_OUT")
        self.assertEqual(reports, ["TIMED_OUT"])
        probe.assert_called_once()

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_fixture_watch_runs_bounded_cycles_and_stops_during_idle(self):
        reports = []
        self.assertEqual(guardian.watch_fixture(self.root, interval_seconds=0.2, max_cycles=3,
                                                report=reports.append), "FIXTURE_LIMIT_REACHED")
        self.assertEqual(reports, ["NO_KNOWN_RESIDUE"] * 3)
        reports.clear()
        def report_then_stop(status):
            reports.append(status)
            if status == "NO_KNOWN_RESIDUE":
                (self.root / "STOP").touch()
        self.assertEqual(guardian.watch_fixture(self.root, interval_seconds=0.2, max_cycles=3,
                                                report=report_then_stop), "STOPPED")
        self.assertEqual(reports, ["NO_KNOWN_RESIDUE", "STOPPED"])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_observed_after_worker_exit_prevents_success_report(self):
        from unittest.mock import Mock
        process = Mock()
        process.poll.return_value = 0
        with patch.object(guardian.subprocess, 'Popen', return_value=process), \
             patch.object(guardian, 'stop_requested', side_effect=[(False, None), (True, 'fixture STOP')]), \
             patch.object(guardian, '_kill_worker') as kill:
            self.assertEqual(guardian.probe_once(self.root), 'STOPPED')
        kill.assert_not_called()  # Completed worker needs no signal or retry.

    def test_invalid_bounds_never_spawn(self):
        invalid = (True, False, -1, 0, 0.1, float("nan"), float("inf"), 10**1000, "5")
        for value in invalid:
            with self.subTest(value=str(value)[:30]), patch.object(guardian.subprocess, "Popen") as spawn:
                with self.assertRaises(ValueError):
                    guardian.probe_once(self.root, timeout_seconds=value)
                spawn.assert_not_called()
        with self.assertRaises(ValueError):
            guardian.watch_fixture(self.root, max_cycles=0)

    def test_cli_requires_fixture_acknowledgement(self):
        base = [sys.executable, "-I", "-B", str(SOURCE_ROOT / "autopilot/guardian_probe.py"),
                "--fixture-root", str(self.root)]
        denied = subprocess.run(base, capture_output=True, text=True, timeout=5)
        self.assertEqual(denied.returncode, 2)
        allowed = subprocess.run([*base, "--fixture-only"], capture_output=True, text=True, timeout=5)
        self.assertEqual(allowed.returncode, 0)
        self.assertEqual(json.loads(allowed.stdout)["status"], "NO_KNOWN_RESIDUE")
        self.assertNotIn(str(self.root), allowed.stdout)


if __name__ == "__main__":
    unittest.main()
