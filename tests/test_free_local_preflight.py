import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import free_local_preflight as preflight


PASSING_CYCLE = {"ok": True, "result": "PASS", "reason": None}
WORKER_LINE = (
    "CH1_CH2_WORKER_OK cycle=1 ch1_assets=6 ch2_rights=6 isolation=ok "
    "air_gapped=true publish_authorized=false auto_upload=false\n"
)


class FreeLocalPreflightTests(unittest.TestCase):
    def test_both_children_strip_unreviewed_environment_and_close_stdin(self):
        for entry, completed in (
                (lambda run: preflight.execute(runner=run, cycle_runner=lambda: PASSING_CYCLE),
                 subprocess.CompletedProcess([], 0, '1 passed in 0.01s\n', '')),
                (lambda run: preflight.run_worker_cycle(runner=run),
                 subprocess.CompletedProcess([], 0, WORKER_LINE, ''))):
            with patch.dict(preflight.os.environ, {'PREFLIGHT_SECRET_FIXTURE': 'do-not-inherit'}):
                run = unittest.mock.Mock(return_value=completed)
                self.assertTrue(entry(run)['ok'])
            self.assertFalse('PREFLIGHT_SECRET_FIXTURE' in run.call_args.kwargs['env'], 'unreviewed environment inherited')
            self.assertEqual(run.call_args.kwargs['stdin'], subprocess.DEVNULL)

    def test_stop_blocks_before_spawn_and_withdraws_late_pass(self):
        for entry in (lambda run: preflight.execute(runner=run, cycle_runner=lambda: PASSING_CYCLE),
                      lambda run: preflight.run_worker_cycle(runner=run)):
            run = unittest.mock.Mock(return_value=subprocess.CompletedProcess([], 0, WORKER_LINE, ''))
            with patch.dict(preflight.os.environ, {'CONTROL_PLANE_STOP': '1'}):
                self.assertFalse(entry(run)['ok'])
            run.assert_not_called()
        for entry, completed in (
                (lambda run: preflight.execute(runner=run, cycle_runner=lambda: PASSING_CYCLE),
                 subprocess.CompletedProcess([], 0, '1 passed in 0.01s\n', '')),
                (lambda run: preflight.run_worker_cycle(runner=run),
                 subprocess.CompletedProcess([], 0, WORKER_LINE, ''))):
            with patch.object(preflight, 'stop_requested', side_effect=[(False, None), (True, 'fixture')], create=True):
                self.assertFalse(entry(unittest.mock.Mock(return_value=completed))['ok'])

    def test_curated_tests_disable_ambient_pytest_plugins(self):
        child = subprocess.CompletedProcess([], 0, '1 passed in 0.01s\n', '')
        run = unittest.mock.Mock(return_value=child)
        self.assertTrue(preflight.execute(runner=run, cycle_runner=lambda: PASSING_CYCLE)['ok'])
        self.assertEqual(run.call_args.kwargs['env'].get('PYTEST_DISABLE_PLUGIN_AUTOLOAD'), '1')

    def test_stop_during_cycle_withdraws_final_preflight_pass(self):
        child = subprocess.CompletedProcess([], 0, '1 passed in 0.01s\n', '')
        stopped = False
        def cycle():
            nonlocal stopped
            stopped = True
            return PASSING_CYCLE
        with patch.object(preflight, 'stop_requested', side_effect=lambda root: (stopped, None)):
            result = preflight.execute(runner=lambda *a, **kw: child, cycle_runner=cycle)
        self.assertFalse(result['ok'])
        self.assertEqual(result['result'], 'BLOCKED')
        self.assertEqual(result['reason'], 'STOP active')

    def test_runs_only_curated_tests_without_install_or_cache(self):
        completed = subprocess.CompletedProcess(
            [], 0, "107 passed, 102 subtests passed in 7.50s\n", ""
        )
        with patch.object(preflight, "_run_bounded_child", return_value=completed) as run:
            result = preflight.execute(cycle_runner=lambda: PASSING_CYCLE)
        command = run.call_args.args[0]
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["summary"], "107 passed, 102 subtests passed in 7.50s")
        self.assertEqual(result["worker_cycle"], "PASS")
        self.assertIn("-p", command)
        self.assertIn("no:cacheprovider", command)
        self.assertTrue(all(path in command for path in preflight.SAFE_TESTS))
        self.assertEqual(run.call_args.kwargs["timeout"], 180)
        self.assertEqual(run.call_args.kwargs["env"]["PYTHONDONTWRITEBYTECODE"], "1")
        self.assertEqual(run.call_args.kwargs["env"]["PYTHONPATH"], str(preflight.ROOT))

    def test_missing_curated_input_blocks_before_subprocess(self):
        with patch.object(preflight, "ROOT", Path("/nonexistent")), \
                patch.object(preflight.subprocess, "run") as run:
            result = preflight.execute()
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "BLOCKED")
        run.assert_not_called()

    def test_nonzero_child_exit_fails_even_with_passing_summary(self):
        completed = subprocess.CompletedProcess([], 1, "107 passed, 102 subtests passed\n", "")
        cycle = unittest.mock.Mock(side_effect=AssertionError("worker must not run after failed tests"))
        with patch.object(preflight, "_run_bounded_child", return_value=completed):
            result = preflight.execute(cycle_runner=cycle)
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "FAIL")
        cycle.assert_not_called()

    def test_unrecognized_output_does_not_claim_pass(self):
        completed = subprocess.CompletedProcess([], 0, "some tool said OK\n", "")
        with patch.object(preflight, "_run_bounded_child", return_value=completed):
            result = preflight.execute(cycle_runner=lambda: PASSING_CYCLE)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["summary"])
        self.assertEqual(result["worker_cycle"], "NOT_RUN")

    def test_test_timeout_fails_closed_before_worker(self):
        cycle = unittest.mock.Mock(side_effect=AssertionError("worker must not run after timeout"))
        with patch.object(preflight, "_run_bounded_child", side_effect=subprocess.TimeoutExpired("pytest", 180)):
            result = preflight.execute(cycle_runner=cycle)
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "BLOCKED")
        self.assertIn("180-second", result["reason"])
        cycle.assert_not_called()

    def test_worker_cycle_is_one_shot_locked_and_runtime_is_temporary(self):
        completed = subprocess.CompletedProcess([], 0, WORKER_LINE, "")
        with patch.object(preflight, "_run_bounded_child", return_value=completed) as run:
            result = preflight.run_worker_cycle()
        args = run.call_args.args[0]
        self.assertEqual(result["result"], "PASS")
        self.assertIn("--once", args)
        self.assertIn("--max-cycles", args)
        self.assertEqual(args[args.index("--max-cycles") + 1], "1")
        self.assertIn("--runtime-dir", args)
        runtime_path = Path(args[args.index("--runtime-dir") + 1])
        self.assertFalse(runtime_path.exists())
        self.assertFalse(runtime_path.is_relative_to(preflight.ROOT.resolve()))
        self.assertEqual(run.call_args.kwargs["timeout"], 60)

    def test_worker_cycle_rejects_publish_or_upload_claims(self):
        bad_line = WORKER_LINE.replace("publish_authorized=false", "publish_authorized=true")
        completed = subprocess.CompletedProcess([], 0, bad_line, "")
        with patch.object(preflight, "_run_bounded_child", return_value=completed):
            result = preflight.run_worker_cycle()
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "FAIL")

    def test_worker_summary_rejects_conflicting_duplicate_and_incomplete_claims(self):
        variants = (
            WORKER_LINE + WORKER_LINE.replace('auto_upload=false', 'auto_upload=true'),
            WORKER_LINE + WORKER_LINE,
            WORKER_LINE.replace('air_gapped=true', 'air_gapped=false air_gapped=true'),
            WORKER_LINE.replace('publish_authorized=false', 'publish_authorized=true publish_authorized=false'),
            WORKER_LINE.replace('auto_upload=false', 'auto_upload=true auto_upload=false'),
            WORKER_LINE.replace('isolation=ok', 'isolation=failed'),
            WORKER_LINE.replace('cycle=1', 'cycle=2'),
            WORKER_LINE.replace('cycle=1 ', ''),
        )
        for output in variants:
            with self.subTest(output=output):
                completed = subprocess.CompletedProcess([], 0, output, '')
                self.assertFalse(preflight.run_worker_cycle(runner=lambda *a, **kw: completed)['ok'])

    def test_real_root_worker_sidecar_observation_is_not_mistaken_for_second_summary(self):
        diagnostic = 'CH1_CH2_WORKER_SIDECAR_EPOCH state=skipped_not_a_kit_layout version=None\n'
        self.assertTrue(preflight._locked_worker_summary(diagnostic + WORKER_LINE))
        for output in (diagnostic + diagnostic + WORKER_LINE, WORKER_LINE + diagnostic,
                       diagnostic.replace('skipped_not_a_kit_layout', 'epoch_error') + WORKER_LINE,
                       diagnostic.replace('version=None', 'version=11.23.0') + WORKER_LINE,
                       diagnostic + WORKER_LINE + WORKER_LINE,
                       diagnostic + WORKER_LINE.replace('publish_authorized=false', 'publish_authorized=true')):
            with self.subTest(output=output):
                self.assertFalse(preflight._locked_worker_summary(output))

    def test_malformed_summary_suffix_or_huge_count_cannot_authorize_worker(self):
        for output in ('1 passed in 0.01s, 2 failed\n', '1 passed in NaNs\n',
                       '1 passed in fixture-private-text\n', '9' * 5000 + ' passed\n'):
            with self.subTest(length=len(output)):
                cycle = unittest.mock.Mock(return_value=PASSING_CYCLE)
                child = subprocess.CompletedProcess([], 0, output, '')
                result = preflight.execute(runner=lambda *a, **kw: child, cycle_runner=cycle)
                self.assertFalse(result['ok'])
                cycle.assert_not_called()

    def test_malformed_or_contradictory_cycle_results_cannot_pass_preflight(self):
        child = subprocess.CompletedProcess([], 0, '1 passed in 0.01s\n', '')
        for cycle in (None, [], {}, {'ok': True}, {'ok': 'false', 'result': 'PASS'},
                      {'ok': 1, 'result': 'PASS'}, {'ok': True, 'result': 'FAIL'},
                      {'ok': False, 'result': 'PASS'}, {'ok': True, 'result': []},
                      {'ok': False, 'result': 'UNKNOWN'}):
            with self.subTest(cycle=cycle):
                result = preflight.execute(runner=lambda *a, **kw: child, cycle_runner=lambda: cycle)
                self.assertIs(result['ok'], False)
                self.assertEqual(result['result'], 'BLOCKED')
                self.assertEqual(result['worker_cycle'], 'INVALID')
        for state in ('FAIL', 'BLOCKED'):
            cycle = {'ok': False, 'result': state, 'reason': 'fixture reason'}
            result = preflight.execute(runner=lambda *a, **kw: child, cycle_runner=lambda: cycle)
            self.assertIs(result['ok'], False)
            self.assertEqual(result['result'], state)
            self.assertEqual(result['reason'], 'fixture reason')

    def test_standard_summary_duration_variants_remain_supported(self):
        for output in ('1 passed\n', '1 passed in 0.01s\n',
                       '12 passed, 2 skipped in 61.20s (0:01:01)\n',
                       '12 passed, 2 skipped, 3 subtests passed in 1.23s\n'):
            with self.subTest(output=output):
                child = subprocess.CompletedProcess([], 0, output, '')
                self.assertTrue(preflight.execute(runner=lambda *a, **kw: child,
                                                  cycle_runner=lambda: PASSING_CYCLE)['ok'])

    def test_zero_or_multiple_test_summaries_cannot_authorize_worker(self):
        for output in ('0 passed in 0.01s\n', '1 passed in 0.01s\n2 passed in 0.02s\n'):
            with self.subTest(output=output):
                cycle = unittest.mock.Mock(return_value=PASSING_CYCLE)
                completed = subprocess.CompletedProcess([], 0, output, '')
                self.assertFalse(preflight.execute(runner=lambda *a, **kw: completed, cycle_runner=cycle)['ok'])
                cycle.assert_not_called()

    def test_default_child_capture_rejects_output_over_shared_budget(self):
        import sys
        from scripts import run_bounded_tests as bounded
        command = [sys.executable, '-c', f"print('x' * {bounded.MAX_LOG_BYTES + 1})"]
        with self.assertRaises(OSError):
            preflight._run_bounded_child(command, cwd=preflight.ROOT,
                env=preflight._task_environment(), stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=3)

    def test_default_child_capture_reuses_shared_runner_and_cleans_log(self):
        import sys
        from scripts import run_bounded_tests as bounded
        command = [sys.executable, '-c', "print('fixture')"]
        env = preflight._task_environment()
        with patch.object(bounded, 'run', wraps=bounded.run) as run:
            child = preflight._run_bounded_child(command, cwd=preflight.ROOT,
                env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3)
        self.assertEqual(child.returncode, 0)
        self.assertEqual(child.stdout, 'fixture\n')
        self.assertEqual(child.stderr, '')
        self.assertEqual(run.call_args.kwargs['env'], env)
        self.assertFalse(Path(run.call_args.args[1]).exists())
        self.assertFalse(Path(run.call_args.args[1]).parent.exists())

    def test_worker_timeout_fails_closed(self):
        with patch.object(preflight, "_run_bounded_child", side_effect=subprocess.TimeoutExpired("worker", 60)):
            result = preflight.run_worker_cycle()
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "BLOCKED")
        self.assertIn("60-second", result["reason"])

    def test_operational_claims_are_explicitly_out_of_scope(self):
        with patch.object(preflight, "execute", return_value={"ok": True, "result": "PASS"}), \
                patch("builtins.print") as output:
            self.assertEqual(preflight.main(), 0)
        report = __import__("json").loads(output.call_args.args[0])
        self.assertEqual(report["full_audit"], "NOT_RUN")
        self.assertEqual(report["live_laptop_or_cloud"], "NOT_CHECKED")
        self.assertEqual(report["deployment"], "NOT_PERFORMED")


if __name__ == "__main__":
    unittest.main()
