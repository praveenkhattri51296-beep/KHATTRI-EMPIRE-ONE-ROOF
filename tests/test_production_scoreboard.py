import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import production_scoreboard as sb
from scripts import production_scoreboard as scoreboard


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class ProductionScoreboardTests(unittest.TestCase):
    def _root(self, tmp: Path, *, live: dict | None = None) -> Path:
        _write(tmp / "state" / "one-roof-live.json", live or {
            "endpoint": "https://example.invalid/one-roof",
            "container_live": True,
            "contracts_valid": False,
            "one_roof_state": "NOT_PACKAGED_IN_CONTAINER",
            "observed_at_utc": "2026-12-07T18:50:14Z",
            "no_laptop_24x7_percent": 10.0,
            "no_laptop_24x7_passed": 1,
            "no_laptop_24x7_total": 10,
            "lane_states": {"CH1": "OWNER_PROTECTED_STATUS_ONLY", "CH2": "NOT_PACKAGED"},
        })
        _write(tmp / "state" / "ch2-autopilot-state.json", {
            "blocked_before_render": True,
            "reason": "duplicate_script_and_base_image_reuse",
            "stage": "render_dedup",
            "checked_at_utc": "2026-12-06T14:45:03Z",
        })
        _write(tmp / "state" / "ch1-publish-approvals.json", {
            "requests": {"a": {"status": "approved"}, "b": {"status": "pending"}},
        })
        return tmp

    def test_every_number_comes_from_a_source_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(Path(tmp))
            with mock.patch.object(sb, "_run_ultimate", return_value={}):
                score = sb.build(root)
        self.assertEqual(score["numbers"]["live_24x7_percent"], 10.0)
        self.assertIsNone(score["numbers"]["build_percent"])
        self.assertIsNone(score["numbers"]["mission_percent"])
        self.assertFalse(score["publish_authorized"])
        self.assertEqual(score["uploads_performed"], 0)

    def test_missing_verifier_is_unknown_never_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(Path(tmp))
            with mock.patch.object(sb, "_run_ultimate", return_value={}):
                score = sb.build(root)
        markdown = sb.render_markdown(score)
        self.assertIn("UNKNOWN", markdown)
        self.assertEqual(score["build_failed_checks"], [])

    def test_blocked_lane_carries_exact_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(Path(tmp))
            with mock.patch.object(sb, "_run_ultimate", return_value={}):
                score = sb.build(root)
        ch2 = next(row for row in score["lanes"] if row["lane"] == "CH2")
        self.assertEqual(ch2["reason"], "duplicate_script_and_base_image_reuse")
        self.assertEqual(ch2["live_state"], "NOT_PACKAGED")
        self.assertFalse(ch2["publish_authorized"])

    def test_missing_lane_state_file_is_reported_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(Path(tmp))
            with mock.patch.object(sb, "_run_ultimate", return_value={}):
                score = sb.build(root)
        ch3 = next(row for row in score["lanes"] if row["lane"] == "CH3")
        self.assertEqual(ch3["reason"], "state_file_missing")
        self.assertEqual(ch3["live_state"], "UNKNOWN")

    def test_verifier_numbers_are_copied_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(Path(tmp))
            report = {
                "system_integrity_score": 83,
                "mission_completion_score": 35,
                "integrity_checks": {"a": True, "b": False},
                "mission_breakdown": {"ch1": {"earned": 14, "possible": 30}},
                "blockers": ["one blocker"],
            }
            with mock.patch.object(sb, "_run_ultimate", return_value=report):
                score = sb.build(root)
        self.assertEqual(score["numbers"]["build_percent"], 83)
        self.assertEqual(score["numbers"]["mission_percent"], 35)
        self.assertEqual(score["build_failed_checks"], ["b"])
        self.assertIn("one blocker", sb.render_markdown(score))

    def test_markdown_has_one_row_per_lane(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(Path(tmp))
            with mock.patch.object(sb, "_run_ultimate", return_value={}):
                score = sb.build(root)
        markdown = sb.render_markdown(score)
        for _key, label, _path in sb.LANES:
            self.assertIn(label, markdown)
        self.assertEqual(score["lanes_total"], len(sb.LANES))


if __name__ == "__main__":
    unittest.main()


class HonestLaneAndMasterTests(unittest.TestCase):
    """The scoreboard must never let a packaged lane look YouTube-live."""

    def test_blocked_lanes_are_counted_from_the_gate(self):
        counts = scoreboard.blocked_lane_count()
        self.assertEqual(counts["total"], 6)
        self.assertEqual(counts["blocked"], 6)
        self.assertEqual(set(counts["states"]), {"ch1", "ch2", "ch3", "facebook",
                                                 "instagram", "trading"})

    def test_audio_samples_are_not_a_release_master(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            samples = root / "toonbaazi" / "production" / "episodes" / "table-read-samples"
            samples.mkdir(parents=True)
            (samples / "S01-001.mp3").write_bytes(b"x")
            media = scoreboard.ch2_master_media(root)
            self.assertEqual(media["master_count"], 0)
            self.assertFalse(media["release_possible"])

    def test_a_real_video_counts_as_a_master(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "toonbaazi" / "episodes"
            target.mkdir(parents=True)
            (target / "ep01-master.mp4").write_bytes(b"x")
            media = scoreboard.ch2_master_media(root)
            self.assertEqual(media["master_count"], 1)
            self.assertTrue(media["release_possible"])

    def test_next_action_points_at_the_missing_master(self):
        action = scoreboard.honest_next_action(
            {"toonbaazi": {"production_receipts": {"earned": 0, "possible": 24, "passed": False}}},
            {"release_possible": False},
            {"pending": ["render_technical_qc"]},
        )
        self.assertIn("render", action["action"])
        self.assertEqual(action["points_available"], 24)

    def test_scoreboard_never_authorizes_publishing(self):
        doc = scoreboard.build()
        self.assertIs(doc["publish_authorized"], False)
        self.assertEqual(doc["uploads_performed"], 0)
        self.assertIn("audio samples are not counted", doc["truth"])
