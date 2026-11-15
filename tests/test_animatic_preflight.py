import hashlib
import json
import re
import subprocess
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE = ROOT / "toonbaazi/production/episodes/tb-s01e01"


class AnimaticPreflightTests(unittest.TestCase):
    def test_blueprint_is_contiguous_cue_complete_and_rights_honest(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/animatic_preflight.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads((ROOT / "reports/animatic-preflight.json").read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["runtime_seconds"], 480)
        self.assertEqual(report["shots"], 30)
        self.assertEqual(report["scenes"], 10)
        self.assertEqual(report["dialogue_cues"], 53)
        self.assertTrue(report["dialogue_cues_assigned_once"])
        self.assertTrue(report["scratch_dialogue_timing_valid"])
        self.assertEqual(report["timing_pressure_shots"],0)
        self.assertEqual(report["asset_requirements"], 52)
        self.assertTrue(report["asset_manifest_valid"])
        self.assertTrue(report["asset_production_board_valid"])
        self.assertEqual(report["asset_priority_counts"],{"P0":21,"P1":15,"P2":16})
        self.assertTrue(report["scratch_subtitles_valid"])
        self.assertEqual(report["scratch_subtitle_events"],62)
        self.assertGreaterEqual(report["subtitle_minimum_event_seconds"],1.2)
        self.assertLessEqual(report["subtitle_maximum_estimated_cps"],22)
        self.assertFalse(report["animatic_exists"])
        self.assertFalse(report["external_receipt_verified"])
        self.assertFalse(report["release_ready"])

    def test_all_cues_are_assigned_exactly_once_inside_their_scene(self):
        plan = json.loads((EPISODE / "animatic-plan-v1.json").read_text(encoding="utf-8"))
        cues = json.loads((EPISODE / "dialogue-cues-v1.json").read_text(encoding="utf-8"))["cues"]
        expected = Counter(row["id"] for row in cues)
        assigned = Counter(cue for shot in plan["shots"] for cue in shot["cues"])
        self.assertEqual(assigned, expected)
        scene_by_cue = {row["id"]: row["scene"] for row in cues}
        self.assertTrue(all(scene_by_cue[cue] == shot["scene"] for shot in plan["shots"] for cue in shot["cues"]))
        self.assertTrue(all(value is False for value in plan["boundaries"].values()))

    def test_scratch_dialogue_timing_is_complete_unpressured_and_non_evidentiary(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/build_dialogue_timing.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        timing = json.loads((EPISODE / "dialogue-timing-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(timing["cue_count"],53)
        self.assertEqual(timing["pressure_shots"],[])
        self.assertEqual(set(timing["speaker_target_seconds"]),{"KHATTRI","GOLU","ROCKY"})
        self.assertTrue(all(row["timing_state"]=="scratch_estimate_not_performance_evidence" for row in timing["cues"]))
        self.assertTrue(all(row["recording_state"]=="not_recorded" for row in timing["cues"]))
        self.assertTrue(all(value is False for value in timing["boundaries"].values()))

    def test_scratch_subtitles_cover_every_cue_without_claiming_human_review(self):
        result=subprocess.run(
            ["python3",str(ROOT/"scripts/build_scratch_subtitles.py")],
            cwd=ROOT,capture_output=True,text=True,check=False,
        )
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        manifest=json.loads((EPISODE/"subtitles-hinglish-scratch-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["cue_count"],53)
        self.assertEqual(manifest["event_count"],62)
        self.assertEqual({row["cue_id"] for row in manifest["events"]},{f"S{scene:02d}-{cue:03d}" for scene,count in ((1,3),(2,5),(3,7),(4,6),(5,6),(6,7),(7,5),(8,3),(9,7),(10,4)) for cue in range(1,count+1)})
        self.assertTrue(all(len(row["lines"])<=2 and all(len(line)<=42 for line in row["lines"]) for row in manifest["events"]))
        self.assertGreaterEqual(manifest["minimum_event_duration_seconds"],1.2)
        self.assertLessEqual(manifest["maximum_estimated_characters_per_second"],22)
        self.assertTrue(all(value is False for value in manifest["boundaries"].values()))

    def test_asset_manifest_blocks_uncreated_assets_from_final_use(self):
        assets = json.loads((EPISODE / "animatic-asset-manifest-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(assets["asset_count"], 52)
        self.assertEqual(len(assets["assets"]), 52)
        self.assertTrue(all(row["production_state"] == "required_not_created" for row in assets["assets"]))
        self.assertTrue(all(row["rights_state"] == "unverified" for row in assets["assets"]))
        self.assertTrue(all(row["final_use_allowed"] is False for row in assets["assets"]))

    def test_asset_board_prioritizes_every_uncreated_requirement_without_approval(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/build_asset_board.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        board=json.loads((EPISODE/"asset-production-board-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(board["asset_count"],52)
        self.assertEqual(board["priority_counts"],{"P0":21,"P1":15,"P2":16})
        self.assertEqual(sum(board["lane_counts"].values()),52)
        self.assertTrue(all(row["production_state"]=="not_started" for row in board["assets"]))
        self.assertTrue(all(row["provenance_state"]=="pending" for row in board["assets"]))
        self.assertTrue(all(row["final_use_allowed"] is False for row in board["assets"]))
        self.assertTrue(all(value is False for value in board["boundaries"].values()))

    def test_review_surface_is_self_contained_and_hash_bound(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/build_animatic_review.py")],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        page = (ROOT / "dashboard/animatic-review-v1.html").read_text(encoding="utf-8")
        expected = hashlib.sha256((EPISODE / "animatic-plan-v1.json").read_bytes()).hexdigest()
        actual = re.search(r'name="source-plan-sha256" content="([a-f0-9]{64})"', page)
        timing = re.search(r'name="dialogue-timing-sha256" content="([a-f0-9]{64})"', page)
        self.assertIsNotNone(actual)
        self.assertIsNotNone(timing)
        self.assertEqual(actual.group(1), expected)
        self.assertEqual(timing.group(1),hashlib.sha256((EPISODE/"dialogue-timing-v1.json").read_bytes()).hexdigest())
        self.assertIn("ANIMATIC BLUEPRINT · NOT FINAL · NOT FOR RELEASE", page)
        self.assertNotIn("https://", page)
        self.assertNotIn("http://", page)

    def test_preflight_steps_are_legacy_pr64_only(self):
        workflow = (ROOT / ".github/workflows/control-plane.yml").read_text(encoding="utf-8")
        audit = workflow.split("\n  audit:\n", 1)[1].split("\n  scoped_pr:\n", 1)[0]
        self.assertIn("if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}", audit)
        self.assertIn("python scripts/build_animatic_review.py", audit)
        self.assertIn("python scripts/build_dialogue_timing.py", audit)
        self.assertIn("python scripts/build_scratch_subtitles.py", audit)
        self.assertIn("python scripts/build_asset_board.py", audit)
        self.assertIn("python scripts/animatic_preflight.py", audit)


if __name__ == "__main__":
    unittest.main()
