from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ch2_review_board as board  # noqa: E402


class Ch2ReviewBoardTests(unittest.TestCase):
    def _write(self, checks: dict, release_ready: bool = False) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "review-status.json"
        path.write_text(
            json.dumps({"checks": checks, "release_ready": release_ready}), encoding="utf-8"
        )
        return path

    def test_repository_review_board_counts_exact_pass_only(self) -> None:
        result = board.build_board()
        self.assertEqual(result["checks_total"], 15)
        self.assertEqual(result["checks_exact_pass"], 7)
        self.assertEqual(result["state"], "REVIEW_IN_PROGRESS")
        self.assertIs(result["ok"], False)
        self.assertIs(result["publishing_performed"], False)

    def test_pass_pending_values_are_not_counted_as_pass(self) -> None:
        path = self._write({"a": "pass", "b": "pass_pending_mobile_test", "c": "waiting-evidence"})
        result = board.build_board(path)
        self.assertEqual(result["checks_exact_pass"], 1)
        self.assertEqual(result["state"], "REVIEW_IN_PROGRESS")

    def test_owner_or_creative_checks_are_listed_not_auto_passed(self) -> None:
        path = self._write({"owner_story_approval": "not-approved", "asset_rights": "waiting-evidence"})
        result = board.build_board(path)
        self.assertEqual(
            result["pending_owner_or_creative"], ["asset_rights", "owner_story_approval"]
        )
        self.assertEqual(result["checks_exact_pass"], 0)

    def test_all_exact_pass_still_does_not_publish(self) -> None:
        path = self._write({"a": "pass", "b": "pass"}, release_ready=True)
        result = board.build_board(path)
        self.assertEqual(result["state"], "ALL_CHECKS_EXACT_PASS")
        self.assertIs(result["ok"], False)
        self.assertIs(result["publishing_performed"], False)

    def test_missing_or_malformed_review_fails_closed(self) -> None:
        missing = board.build_board(Path("/nonexistent/review-status.json"))
        self.assertEqual(missing["state"], "REVIEW_FILE_UNREADABLE")
        path = self._write({})
        self.assertEqual(board.build_board(path)["state"], "REVIEW_CHECKS_MISSING")


if __name__ == "__main__":
    unittest.main()
