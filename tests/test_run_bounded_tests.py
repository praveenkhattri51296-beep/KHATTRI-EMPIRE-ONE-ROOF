import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from scripts import run_bounded_tests as runner


class BoundedTestsRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.log = self.root / 'unit-tests.log'

    def test_stop_blocks_before_log_creation_or_child_spawn(self):
        with patch.object(runner, 'stop_requested', return_value=(True, 'fixture'), create=True), \
                patch.object(runner.subprocess, 'Popen', side_effect=AssertionError('must not spawn')) as spawn:
            result = runner.run(['synthetic'], self.log, timeout=1)
        self.assertEqual(result['error'], 'STOP active')
        self.assertFalse(self.log.exists())
        spawn.assert_not_called()

    def test_late_stop_withdraws_success_without_deleting_private_log(self):
        stopped = []
        cleanup = runner._cleanup_process
        def finish(process):
            result = cleanup(process)
            stopped.append(True)
            return result
        with patch.object(runner, 'stop_requested', side_effect=lambda *_: (bool(stopped), 'fixture')), \
             patch.object(runner, '_cleanup_process', side_effect=finish):
            result = runner.run([sys.executable, '-c', "print('fixture')"], self.log, timeout=2)
        self.assertEqual(result['error'], 'STOP active')
        self.assertIsNone(result['exit_code'])
        self.assertEqual(self.log.read_bytes(), b'fixture\n')

    def test_stop_during_quiet_or_closed_output_child_interrupts_wait(self):
        import time
        from scripts import validate_project
        for module in (runner, validate_project):
            for closed in (False, True):
                started = time.monotonic()
                script = ('import os,time; ' + ('os.close(1); os.close(2); ' if closed else '')
                          + 'time.sleep(10)')
                with self.subTest(helper=module.__name__, closed=closed), patch.object(module, 'stop_requested',
                        side_effect=lambda *_: (time.monotonic() - started >= 0.3, 'fixture')):
                    if module is runner:
                        result = runner.run([sys.executable, '-c', script],
                                            self.root / ('quiet-' + str(closed) + '.log'), timeout=2)
                    else:
                        result = module.run_command([sys.executable, '-c', script], self.root, {}, 2)
                elapsed = time.monotonic() - started
                self.assertEqual(result['error'], 'STOP active')
                self.assertIsNone(result['exit_code'])
                self.assertLess(elapsed, 1.5, 'STOP waited for full command deadline')

    def test_caller_cannot_raise_global_output_budget(self):
        with patch.object(runner.subprocess, 'Popen', side_effect=AssertionError('must not spawn')) as spawn:
            result = runner.run(['synthetic'], self.log, timeout=1, max_bytes=runner.MAX_LOG_BYTES + 1)
        self.assertIsNotNone(result['error'])
        self.assertFalse(self.log.exists())
        spawn.assert_not_called()

    def test_reviewed_suite_arguments_match_local_validation(self):
        self.assertEqual(runner.TEST_ARGS, ('-m', 'unittest', 'discover', '-s', 'tests', '-v'))

    def test_success_and_failure_log_without_leaking_to_result(self):
        result = runner.run([sys.executable, '-c', "import sys; print('private test output'); sys.exit(3)"], self.log, timeout=2)
        self.assertEqual(result['exit_code'], 3); self.assertIsNone(result['error'])
        self.assertNotIn('private test output', str(result)); self.assertEqual(self.log.read_bytes(), b'private test output\n')
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)

    def test_output_and_time_budgets_block_and_are_bounded(self):
        result = runner.run([sys.executable, '-c', "print('x' * 10000)"], self.log, timeout=3, max_bytes=100)
        self.assertEqual(result['error'], 'output budget exceeded'); self.assertIsNone(result['exit_code'])
        self.assertLessEqual(self.log.stat().st_size, 100)
        second = self.root / 'timeout.log'
        result = runner.run([sys.executable, '-c', 'import time; time.sleep(2)'], second, timeout=0.1, max_bytes=100)
        self.assertEqual(result['error'], 'timeout'); self.assertLessEqual(second.stat().st_size, 100)

    def test_existing_symlink_and_workspace_log_are_never_overwritten(self):
        owner = self.root / 'owner'; owner.write_bytes(b'owner evidence')
        self.log.symlink_to(owner)
        result = runner.run([sys.executable, '-c', 'print(1)'], self.log, timeout=2)
        self.assertIsNotNone(result['error']); self.assertEqual(owner.read_bytes(), b'owner evidence')
        self.log.unlink(); self.log.write_bytes(b'keep')
        result = runner.run([sys.executable, '-c', 'print(1)'], self.log, timeout=2)
        self.assertIsNotNone(result['error']); self.assertEqual(self.log.read_bytes(), b'keep')
        result = runner.run([sys.executable, '-c', 'print(1)'], runner.ROOT / 'must-not-create.log', timeout=2)
        self.assertIsNotNone(result['error']); self.assertFalse((runner.ROOT / 'must-not-create.log').exists())

    def test_child_uses_existing_filtered_environment_and_closed_stdin(self):
        with patch.dict(os.environ, {'BOUND_TEST_SECRET_FIXTURE':'must-not-inherit'}), \
             patch.object(runner.subprocess,'Popen',wraps=subprocess.Popen) as spawn:
            result=runner.run([sys.executable,'-c',
                "import os; print('leaked' if 'BOUND_TEST_SECRET_FIXTURE' in os.environ else 'filtered')"],
                self.log,timeout=2)
        self.assertEqual(result['exit_code'],0)
        self.assertEqual(self.log.read_text().splitlines(),['filtered'])
        self.assertEqual(spawn.call_args.kwargs['stdin'],subprocess.DEVNULL)
        self.assertEqual(spawn.call_args.kwargs['env']['GIT_TERMINAL_PROMPT'],'0')

    def test_nonfinite_or_malformed_deadline_is_rejected_before_spawn(self):
        for timeout in (float('nan'),float('inf'),True,'1'):
            with self.subTest(kind=type(timeout).__name__), patch.object(runner.subprocess,'Popen') as spawn:
                result=runner.run([sys.executable,'-c','pass'],self.log,timeout=timeout)
                self.assertIsNotNone(result['error'])
                self.assertFalse(self.log.exists())
                spawn.assert_not_called()

    def test_unexpected_exceptions_and_interrupts_kill_before_wait_in_both_helpers(self):
        from scripts import validate_project
        for module in (runner, validate_project):
            for exception in (KeyboardInterrupt, SystemExit, RuntimeError):
                with self.subTest(helper=module.__name__, exception=exception.__name__):
                    process = MagicMock(pid=12345)
                    selector = MagicMock()
                    selector.__enter__.return_value.register.side_effect = exception('synthetic')
                    with patch.object(module.subprocess, 'Popen', return_value=process), \
                         patch.object(module.selectors, 'DefaultSelector', return_value=selector), \
                         patch.object(module.os, 'killpg') as kill:
                        # Never launch a hanging real process for this regression.
                        process.wait.side_effect = lambda **kwargs: self.assertTrue(kill.called, 'wait before kill')
                        with self.assertRaises(exception):
                            if module is runner:
                                module.run(['synthetic'], self.root / (exception.__name__ + '.log'), timeout=1)
                            else:
                                module.run_command(['synthetic'], self.root, {}, 1)
                        kill.assert_called_once_with(process.pid, module.signal.SIGKILL)
                        process.wait.assert_called_once_with(timeout=runner.MAX_CLEANUP_SECONDS)
                        process.stdout.close.assert_called_once_with()

    @unittest.skipUnless(sys.platform.startswith('linux') and hasattr(os, 'pidfd_open'),
                         'requires Linux pidfd process-exit observation')
    def test_successful_leader_does_not_leave_same_group_descendant_running(self):
        import select
        import signal
        from scripts import validate_project
        for index, module in enumerate((runner, validate_project)):
            with self.subTest(helper=module.__name__):
                marker = self.root / ('child-' + str(index))
                script = ("import subprocess,sys; from pathlib import Path; "
                          "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'], "
                          "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); "
                          f"Path({str(marker)!r}).write_text(str(p.pid))")
                command = [sys.executable, '-c', script]
                if module is runner:
                    result = module.run(command, self.root / ('group-' + str(index) + '.log'), timeout=3)
                else:
                    result = module.run_command(command, self.root, {}, 3)
                self.assertEqual(result['exit_code'], 0)
                pid = int(marker.read_text())
                try:
                    fd = os.pidfd_open(pid)
                except ProcessLookupError:
                    continue  # Already reaped is also a completed cleanup.
                try:
                    exited, _, _ = select.select([fd], [], [], 1)
                    self.assertTrue(exited, 'successful leader left a running descendant')
                finally:
                    try:
                        signal.pidfd_send_signal(fd, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    os.close(fd)

    def test_cleanup_signal_failure_and_unreaped_leader_fail_closed_without_unbounded_wait(self):
        from scripts import validate_project
        for index, module in enumerate((runner, validate_project)):
            with self.subTest(helper=module.__name__):
                process = MagicMock(pid=12345)
                process.wait.side_effect = subprocess.TimeoutExpired('synthetic', 2)
                selector = MagicMock()
                selector.__enter__.return_value.register.side_effect = OSError('private-fixture')
                with patch.object(module.subprocess, 'Popen', return_value=process), \
                     patch.object(module.selectors, 'DefaultSelector', return_value=selector), \
                     patch.object(module.os, 'killpg', side_effect=PermissionError('private-kill-fixture')):
                    if module is runner:
                        result = module.run(['synthetic'], self.root / ('cleanup-' + str(index) + '.log'), timeout=1)
                    else:
                        result = module.run_command(['synthetic'], self.root, {}, 1)
                self.assertIsNone(result['exit_code'])
                self.assertEqual(result['error'], 'process cleanup failed')
                self.assertNotIn('private-', str(result))
                process.wait.assert_called_once_with(timeout=runner.MAX_CLEANUP_SECONDS)
                process.stdout.close.assert_called_once_with()

    def test_cli_requires_exact_runner_temp_destination(self):
        with patch.dict(os.environ, {'RUNNER_TEMP': str(self.root)}), patch.object(sys, 'argv', ['run_bounded_tests.py', '--log', str(self.root / 'other.log')]), \
             patch.object(runner, 'run') as call:
            self.assertEqual(runner.main(), 1); call.assert_not_called()
        self.assertFalse((self.root / 'other.log').exists())


if __name__ == '__main__': unittest.main()
