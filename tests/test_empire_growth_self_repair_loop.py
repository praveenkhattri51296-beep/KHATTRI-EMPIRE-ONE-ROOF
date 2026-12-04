from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import empire_growth_self_repair_loop as loop


class EmpireGrowthSelfRepairLoopTests(unittest.TestCase):
    def test_all_five_channels_wired_with_no_publish_authority(self) -> None:
        report = loop.evaluate()
        self.assertEqual(report["schema"], "KHATTRI_EMPIRE_GROWTH_REPAIR_LOOP_V1")
        self.assertEqual(report["total_channels"], 5)
        self.assertEqual(report["channels_wired"], 5)
        self.assertIs(report["honesty_boundaries"]["deletes_tracked_or_approved_files"], False)
        self.assertIs(report["honesty_boundaries"]["authorizes_publish"], False)

    def test_reject_repair_and_purge_disposable_trash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            # 1. Recoverable draft (short hook, has logline) -> repaired & kept
            recoverable = scratch / "recoverable.json"
            recoverable.write_text(
                json.dumps(
                    {
                        "draft_placeholder": False,
                        "hook": "Short",
                        "logline": "High-retention verified breakdown of why focus wins.",
                        "shots": [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 4}],
                        "rights_cleared": True,
                        "disclosed_as_ai": True,
                    }
                ),
                encoding="utf-8",
            )
            # 2. Unrecoverable placeholder trash -> purged cleanly
            trash = scratch / "trash.json"
            trash.write_text(
                json.dumps({"draft_placeholder": True, "hook": "bad"}),
                encoding="utf-8",
            )

            res = loop.process_runtime_scratch(scratch)
            self.assertEqual(res["scanned"], 2)
            self.assertEqual(res["repaired_and_passed"], 1)
            self.assertEqual(res["purged_trash"], 1)
            self.assertTrue(recoverable.is_file())
            self.assertFalse(trash.is_file())


if __name__ == "__main__":
    unittest.main()
