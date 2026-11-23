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
    def test_runs_only_curated_tests_without_install_or_cache(self):
        completed = subprocess.CompletedProcess(
            [], 0, "107 passed, 102 subtests passed in 7.50s\n", ""
        )
        with patch.object(preflight.subprocess, "run", return_value=completed) as run:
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
        with patch.object(preflight.subprocess, "run", return_value=completed):
            result = preflight.execute(cycle_runner=cycle)
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "FAIL")
        cycle.assert_not_called()

    def test_unrecognized_output_does_not_claim_pass(self):
        completed = subprocess.CompletedProcess([], 0, "some tool said OK\n", "")
        with patch.object(preflight.subprocess, "run", return_value=completed):
            result = preflight.execute(cycle_runner=lambda: PASSING_CYCLE)
        self.assertFalse(result["ok"])
        self.assertIsNone(result["summary"])
        self.assertEqual(result["worker_cycle"], "NOT_RUN")

    def test_test_timeout_fails_closed_before_worker(self):
        cycle = unittest.mock.Mock(side_effect=AssertionError("worker must not run after timeout"))
        with patch.object(preflight.subprocess, "run", side_effect=subprocess.TimeoutExpired("pytest", 180)):
            result = preflight.execute(cycle_runner=cycle)
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "BLOCKED")
        self.assertIn("180-second", result["reason"])
        cycle.assert_not_called()

    def test_worker_cycle_is_one_shot_locked_and_runtime_is_temporary(self):
        completed = subprocess.CompletedProcess([], 0, WORKER_LINE, "")
        with patch.object(preflight.subprocess, "run", return_value=completed) as run:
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
        with patch.object(preflight.subprocess, "run", return_value=completed):
            result = preflight.run_worker_cycle()
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "FAIL")

    def test_worker_timeout_fails_closed(self):
        with patch.object(preflight.subprocess, "run", side_effect=subprocess.TimeoutExpired("worker", 60)):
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
