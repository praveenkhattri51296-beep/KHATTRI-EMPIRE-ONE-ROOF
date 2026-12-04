from __future__ import annotations

import unittest

from scripts import agent_hiring_board as board


class AgentHiringBoardTests(unittest.TestCase):
    def test_hard_vetting_passes_only_safe_candidates_and_fills_36_roster(self) -> None:
        report = board.evaluate()
        self.assertEqual(report["schema"], "KHATTRI_AGENT_HIRING_BOARD_V1")
        self.assertEqual(report["active_allowlisted_agents"], 34)
        self.assertEqual(report["vetted_bench_ready"], 2)
        self.assertEqual(report["effective_ready_roster"], 36)
        self.assertGreater(report["workload"]["total_pending_items"], 0)
        self.assertGreaterEqual(report["recommended_scale_slots"], 1)
        self.assertIs(report["honesty_boundaries"]["mutates_agent_registry_control_path"], False)
        self.assertIs(report["honesty_boundaries"]["grants_publish_or_trading_rights"], False)

    def test_retired_family_or_privileged_candidate_is_rejected_fail_closed(self) -> None:
        registry = {"runtime_agents": ["integrity_agent"], "creative_agents": [], "retired_families": ["babloo"]}
        bad = {
            "id": "babloo_helper",
            "track": "runtime",
            "entrypoint": "scripts/empire_24x7_watchdog.py",
            "tests": "tests/test_empire_24x7_watchdog.py",
            "commercial_safe": True,
            "privileged_permissions": True,
            "status": "VETTED_READY_FOR_OWNER_ALLOWLIST",
        }
        res = board.vet_candidate(bad, registry)
        self.assertFalse(res["passed_hard_vetting"])
        self.assertEqual(res["verdict"], "REJECTED_FAIL_CLOSED")


if __name__ == "__main__":
    unittest.main()
