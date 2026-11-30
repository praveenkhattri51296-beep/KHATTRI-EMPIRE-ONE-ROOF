"""Tests for scripts/windows/_check_known_failures.py -- the shared
pytest-log-vs-known-failures diff used by both installers (Linux/macOS
deploy_all_channels.sh and the Windows .cmd kit)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location(
    "_check_known_failures", ROOT / "scripts" / "windows" / "_check_known_failures.py"
)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


SAMPLE_LOG = """\
............F.......                                                    [100%]
=========================== short test summary info ============================
SUBFAILED(path='config/pipeline-registry.json') tests/test_agent_guard.py::AgentGuardTests::test_existing_shared_source_pairs_stay_aligned
FAILED tests/test_canon_continuity_gate.py::CanonContinuityTests::test_baseline_matches_existing_contracts_without_activating_future
1 failed, 500 passed in 10.0s
"""


class TestFailuresInLog:
    def test_extracts_both_failed_and_subfailed_node_ids(self):
        found = checker.failures_in_log(SAMPLE_LOG)
        assert found == {
            "tests/test_agent_guard.py::AgentGuardTests::test_existing_shared_source_pairs_stay_aligned",
            "tests/test_canon_continuity_gate.py::CanonContinuityTests::test_baseline_matches_existing_contracts_without_activating_future",
        }

    def test_clean_log_with_no_failures_returns_empty_set(self):
        assert checker.failures_in_log("5 passed in 1.0s\n") == set()

    def test_extracts_error_node_ids_from_collection_or_fixture_errors(self):
        # Real format pytest -q prints for a fixture/setup/collection error,
        # distinct from FAILED/SUBFAILED -- a test that errors before it can
        # run never produces a FAILED line, so this must be caught too.
        log = (
            "==================================== ERRORS ====================================\n"
            "______________________ ERROR at setup of test_uses_broken ______________________\n"
            "test_err.py:5: RuntimeError\n"
            "=========================== short test summary info ============================\n"
            "ERROR tests/test_ultimate_workboard.py::UltimateWorkboardTests::test_new_thing - RuntimeError: boom\n"
            "1 error in 0.01s\n"
        )
        found = checker.failures_in_log(log)
        assert found == {
            "tests/test_ultimate_workboard.py::UltimateWorkboardTests::test_new_thing",
        }


class TestKnownNodeIds:
    def test_matches_all_entries_in_the_real_sample_log(self):
        # Every id in SAMPLE_LOG above must already be a real baseline entry
        # (these are two of the genuinely pre-existing failures), proving the
        # baseline file and this parser agree on the same node-id format.
        known = checker.known_node_ids()
        for node_id in checker.failures_in_log(SAMPLE_LOG):
            assert node_id in known


class TestMain:
    def test_all_known_failures_returns_zero(self, tmp_path):
        log = tmp_path / "log.txt"
        log.write_text(SAMPLE_LOG, encoding="utf-8")
        assert checker.main([str(log)]) == 0

    def test_a_brand_new_failure_returns_one_and_prints_it(self, tmp_path, capsys):
        log = tmp_path / "log.txt"
        log.write_text(SAMPLE_LOG + "\nFAILED tests/test_totally_new_thing.py::X::test_y\n", encoding="utf-8")
        rc = checker.main([str(log)])
        assert rc == 1
        assert "test_totally_new_thing.py::X::test_y" in capsys.readouterr().out

    def test_a_brand_new_error_line_also_returns_one_and_prints_it(self, tmp_path, capsys):
        # Regression guard: a collection/fixture ERROR must be treated as a
        # new failure just like a new FAILED line would be, not silently pass.
        log = tmp_path / "log.txt"
        log.write_text(
            SAMPLE_LOG + "\nERROR tests/test_brand_new.py::X::test_y - RuntimeError: boom\n",
            encoding="utf-8",
        )
        rc = checker.main([str(log)])
        assert rc == 1
        assert "tests/test_brand_new.py::X::test_y" in capsys.readouterr().out

    def test_missing_log_file_returns_two(self, tmp_path):
        assert checker.main([str(tmp_path / "missing.txt")]) == 2

    def test_wrong_arg_count_returns_two(self):
        assert checker.main([]) == 2
        assert checker.main(["a", "b"]) == 2

    def test_clean_log_returns_zero(self, tmp_path):
        log = tmp_path / "log.txt"
        log.write_text("500 passed in 5.0s\n", encoding="utf-8")
        assert checker.main([str(log)]) == 0
