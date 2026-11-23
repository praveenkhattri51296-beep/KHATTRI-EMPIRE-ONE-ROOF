import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import free_local_preflight as preflight


class FreeLocalPreflightTests(unittest.TestCase):
    def test_runs_only_curated_tests_without_install_or_cache(self):
        completed = subprocess.CompletedProcess(
            [], 0, "101 passed, 102 subtests passed in 7.50s\n", ""
        )
        with patch.object(preflight.subprocess, "run", return_value=completed) as run:
            result = preflight.execute()
        command = run.call_args.args[0]
        self.assertEqual(result["result"], "PASS")
        self.assertEqual(result["summary"], "101 passed, 102 subtests passed in 7.50s")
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
        completed = subprocess.CompletedProcess([], 1, "101 passed, 102 subtests passed\n", "")
        with patch.object(preflight.subprocess, "run", return_value=completed):
            result = preflight.execute()
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "FAIL")

    def test_unrecognized_output_does_not_claim_pass(self):
        completed = subprocess.CompletedProcess([], 0, "some tool said OK\n", "")
        with patch.object(preflight.subprocess, "run", return_value=completed):
            result = preflight.execute()
        self.assertFalse(result["ok"])
        self.assertIsNone(result["summary"])

    def test_timeout_fails_closed(self):
        with patch.object(preflight.subprocess, "run", side_effect=subprocess.TimeoutExpired("pytest", 180)):
            result = preflight.execute()
        self.assertFalse(result["ok"])
        self.assertEqual(result["result"], "BLOCKED")
        self.assertIn("180-second", result["reason"])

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
