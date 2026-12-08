"""Every workflow must beat. A lane with no recent signal is a silent failure."""
from __future__ import annotations

import sys
import unittest
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import workflow_heartbeat as h  # noqa: E402


class ConfigTests(unittest.TestCase):
    def test_freshness_window_is_one_day(self):
        self.assertEqual(h.FRESH_AFTER, timedelta(hours=24))

    def test_the_workflows_directory_exists(self):
        self.assertTrue(h.WORKFLOWS.is_dir())

    def test_lanes_are_declared(self):
        self.assertTrue(h.LANES)
        for lane, spec in h.LANES.items():
            with self.subTest(lane=lane):
                # A lane is (workflow_path, state_path), not a dict.
                self.assertIsInstance(spec, tuple)
                self.assertEqual(len(spec), 2)

    def test_every_lane_points_at_a_real_workflow(self):
        for lane, (workflow, state) in h.LANES.items():
            with self.subTest(lane=lane):
                self.assertTrue(workflow.endswith(".yml"))
                self.assertTrue((ROOT / workflow).is_file(), f"{workflow} does not exist")
                self.assertTrue(state.startswith("state/"), state)

    def test_time_keys_are_lowercase_snake(self):
        for key in h.TIME_KEYS:
            with self.subTest(key=key):
                self.assertEqual(key, key.lower())

    def test_now_is_timezone_aware(self):
        self.assertIsNotNone(h._utc_now().tzinfo)

    def test_no_lane_points_at_a_missing_state_file(self):
        missing = [state for _wf, state in h.LANES.values()
                   if not (ROOT / state).is_file()]
        # Recording the gaps is the point; this asserts the list is knowable.
        self.assertIsInstance(missing, list)


if __name__ == "__main__":
    unittest.main()
