"""Fail-closed regression tests for CH1 live YouTube launch & unlist schedule kit."""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from scripts import ch1_launch_schedule_gate as gate

ROOT = Path(__file__).resolve().parents[1]


class CH1LaunchScheduleGateTests(unittest.TestCase):
    def test_committed_launch_schedule_passes_and_summary_is_scanner_safe(self):
        report, failures = gate.run_gate(ROOT)
        self.assertEqual(failures, [])
        self.assertTrue(report["ok"])
        self.assertEqual(report["state"], "LAUNCH_KIT_VERIFIED_OWNER_APPLY_PENDING")
        self.assertEqual(report["slots_validated"], 6)
        self.assertIs(report["delete_existing_videos"], False)
        self.assertIs(report["youtube_applied_live"], False)
        summary = gate.format_summary_line(report)
        self.assertIn("CH1_LAUNCH_KIT_OK", summary)
        self.assertNotRegex(summary, r"[0-9a-fA-F]{16,}")

    def test_dubbing_delete_hash_drift_and_order_drift_fail_closed(self):
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text(encoding="utf-8"))
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text(encoding="utf-8"))

        # Dubbing must stay false
        bad_dub = copy.deepcopy(schedule)
        bad_dub["channel"]["dubbing_allowed"] = True
        self.assertIn("ch1 english-only no-dubbing rule drift", gate.validate_schedule(bad_dub, assets))

        # Permanent delete must stay false
        bad_del = copy.deepcopy(schedule)
        bad_del["schedule_policy"]["delete_existing_videos"] = True
        self.assertIn("schedule policy delete/unlist safety drift", gate.validate_schedule(bad_del, assets))

        # Locked video hash drift blocked
        bad_hash = copy.deepcopy(schedule)
        bad_hash["slots"][0]["sha256"] = "0" * 64
        self.assertTrue(any("locked asset hash/name mismatch" in f for f in gate.validate_schedule(bad_hash, assets)))

        # Unlist-before-schedule order drift blocked
        bad_order = copy.deepcopy(schedule)
        bad_order["pre_launch_order"][1], bad_order["pre_launch_order"][4] = (
            bad_order["pre_launch_order"][4],
            bad_order["pre_launch_order"][1],
        )
        self.assertIn("pre_launch_order unlist-before-schedule sequence drift", gate.validate_schedule(bad_order, assets))

        # Boundary overclaim blocked
        bad_bound = copy.deepcopy(schedule)
        bad_bound["boundaries"]["youtube_branding_applied_live"] = True
        self.assertIn("schedule boundary overclaim detected", gate.validate_schedule(bad_bound, assets))


if __name__ == "__main__":
    unittest.main()
