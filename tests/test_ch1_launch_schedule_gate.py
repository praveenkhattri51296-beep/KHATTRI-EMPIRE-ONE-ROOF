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
        self.assertEqual(report["v4_masters_verified"], 3)
        self.assertEqual(report["v3_thumbnails_verified"], 6)
        self.assertIs(report["delete_existing_videos"], False)
        self.assertIs(report["publish_authorized"], False)
        self.assertIs(report["automated_direct_youtube_push_allowed"], False)
        self.assertIs(report["youtube_applied_live"], False)
        summary = gate.format_summary_line(report)
        self.assertIn("CH1_LAUNCH_KIT_OK", summary)
        self.assertIn("publish_authorized=false", summary)
        self.assertIn("direct_push=false", summary)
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
        self.assertIn("schedule policy delete/unlist/cadence safety drift", gate.validate_schedule(bad_del, assets))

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

    def test_lifetime_guardrails_you_hooks_retention_and_v3_thumbnails_fail_closed(self):
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text(encoding="utf-8"))
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text(encoding="utf-8"))

        # Lifetime publish_authorized must stay strictly false
        bad_pub = copy.deepcopy(schedule)
        bad_pub["lifetime_guardrails"]["publish_authorized"] = True
        self.assertIn("lifetime ownership guardrail violation", gate.validate_schedule(bad_pub, assets))

        # Automated direct YouTube push must stay strictly false
        bad_push = copy.deepcopy(schedule)
        bad_push["lifetime_guardrails"]["automated_direct_youtube_push_allowed"] = True
        self.assertIn("lifetime ownership guardrail violation", gate.validate_schedule(bad_push, assets))

        # Shorts 30-35s retention window enforced
        bad_ret = copy.deepcopy(schedule)
        bad_ret["vision_and_retention_rules"]["shorts_target_retention_seconds"]["max"] = 60
        self.assertIn("shorts 30-35s retention rule drift", gate.validate_schedule(bad_ret, assets))

        # Title without You/Your direct-address psychological hook blocked
        bad_hook = copy.deepcopy(schedule)
        bad_hook["slots"][2]["primary_title"] = "The Exit | Calm Conversations Matter #shorts"
        self.assertTrue(any("missing You/Your psychological hook" in f for f in gate.validate_schedule(bad_hook, assets)))

        # Locked slot missing valid 1280x720 V3 thumbnail blocked
        bad_thumb = copy.deepcopy(schedule)
        bad_thumb["slots"][1]["v3_thumbnail"]["bytes"] = 2_500_000
        self.assertTrue(any("v3 thumbnail specification invalid" in f for f in gate.validate_schedule(bad_thumb, assets)))

        # Locked V4 Long L01 master hash tamper blocked
        bad_l01 = copy.deepcopy(schedule)
        bad_l01["slots"][5]["sha256"] = "not-a-valid-sha256"
        self.assertTrue(any("v4 master asset hash/size invalid" in f for f in gate.validate_schedule(bad_l01, assets)))

        # Locked V4 Long L01 below 8-minute mid-roll threshold blocked
        short_l01 = copy.deepcopy(schedule)
        short_l01["slots"][5]["duration_seconds"] = 240
        self.assertTrue(any("v4 long essay duration below 8m" in f for f in gate.validate_schedule(short_l01, assets)))

    def test_offline_3tier_adversarial_swarm_blocks_all_10_attacks_without_auto_patching(self):
        adv = gate.run_adversarial_swarm_audit(ROOT)
        self.assertTrue(adv["ok"], adv)
        self.assertIs(adv["tier1_generator_passed_compliance"], True)
        self.assertEqual(adv["red_team_attacks_run"], 12)
        self.assertEqual(adv["red_team_attacks_blocked"], 12)
        self.assertEqual(adv["red_team_bypasses"], [])
        self.assertIs(adv["auto_self_modify_repo"], False)
        self.assertIs(adv["publish_authorized"], False)
        summary = gate.format_adversarial_summary(adv)
        self.assertIn("CH1_ADVERSARIAL_SWARM_OK", summary)
        self.assertIn("blocked=12", summary)
        self.assertIn("bypassed=0", summary)
        self.assertIn("auto_patch=false", summary)
        self.assertNotRegex(summary, r"[0-9a-fA-F]{16,}")


if __name__ == "__main__":
    unittest.main()
