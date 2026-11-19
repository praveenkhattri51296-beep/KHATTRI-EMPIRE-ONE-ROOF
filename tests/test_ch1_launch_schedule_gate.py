"""Fail-closed regression tests for CH1 live YouTube launch & unlist schedule kit."""
from __future__ import annotations

import contextlib
import copy
import io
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
        self.assertEqual(adv["red_team_attacks_run"], 21)
        self.assertEqual(adv["red_team_attacks_blocked"], 21)
        self.assertEqual(adv["red_team_bypasses"], [])
        self.assertIs(adv["auto_self_modify_repo"], False)
        self.assertIs(adv["publish_authorized"], False)
        summary = gate.format_adversarial_summary(adv)
        self.assertIn("CH1_ADVERSARIAL_SWARM_OK", summary)
        self.assertIn("blocked=21", summary)
        self.assertIn("bypassed=0", summary)
        self.assertIn("auto_patch=false", summary)
        self.assertNotRegex(summary, r"[0-9a-fA-F]{16,}")

    def test_legal_least_privilege_youtube_oauth_scope_firewall_and_ch1_upload_plan(self):
        import io
        from contextlib import redirect_stdout
        import main as cli_main

        # 1) Exact least-privilege YouTube scopes pass
        ok_scopes = cli_main.audit_youtube_oauth_scopes([
            "https://www.googleapis.com/auth/youtube.upload",
            "https://www.googleapis.com/auth/youtube.readonly",
        ])
        self.assertTrue(ok_scopes["ok"], ok_scopes)
        self.assertEqual(ok_scopes["state"], "LEAST_PRIVILEGE_YT_SCOPES_VERIFIED")
        self.assertIs(ok_scopes["delete_video_possible"], False)
        self.assertIs(ok_scopes["personal_google_data_accessible"], False)

        # 2) Broad/delete/personal scopes (Gmail, Drive, force-ssl, bare youtube delete) MUST fail closed
        for bad_scope in (
            "https://www.googleapis.com/auth/youtube",
            "https://www.googleapis.com/auth/youtube.force-ssl",
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/cloud-platform",
            "https://www.googleapis.com/auth/userinfo.email",
            "https://www.googleapis.com/auth/contacts.readonly",
        ):
            res = cli_main.audit_youtube_oauth_scopes([
                "https://www.googleapis.com/auth/youtube.upload",
                bad_scope,
            ])
            self.assertFalse(res["ok"], f"Dangerous scope was not blocked: {bad_scope}")
            self.assertEqual(res["state"], "OAUTH_SCOPE_FIREWALL_BLOCKED")

        # 3) All 6 locked CH1 slots build clean private/unlisted/scheduled API v3 plans
        for sid in ("S01_A", "S02_B", "S03_C", "S04_NEW", "S05_NEW", "L01_NEW"):
            plan = cli_main.build_legal_ch1_upload_plan(
                ROOT,
                slot_id=sid,
                privacy="private",
                publish_at="2026-11-24T20:30:00+05:30",
            )
            self.assertTrue(plan["dry_run_only"])
            self.assertIs(plan["network_call_executed"], False)
            self.assertIs(plan["direct_public_allowed"], False)
            self.assertIs(plan["delete_video_supported"], False)
            self.assertEqual(plan["youtube_api_v3_payload"]["status"]["privacyStatus"], "private")
            self.assertEqual(plan["youtube_api_v3_payload"]["status"]["publishAt"], "2026-11-24T20:30:00+05:30")
            self.assertEqual(plan["youtube_api_v3_payload"]["snippet"]["defaultLanguage"], "en-US")

        # Unlisted without publishAt passes
        unlisted = cli_main.build_legal_ch1_upload_plan(ROOT, slot_id="S04_NEW", privacy="unlisted")
        self.assertEqual(unlisted["youtube_api_v3_payload"]["status"]["privacyStatus"], "unlisted")

        # 4) Direct public publish, unlisted+publishAt, bad timestamp, and bad channel ID MUST fail closed
        with self.assertRaisesRegex(ValueError, "direct_public_publish_blocked"):
            cli_main.build_legal_ch1_upload_plan(ROOT, slot_id="S04_NEW", privacy="public")
        with self.assertRaisesRegex(ValueError, "youtube_schedule_requires_private"):
            cli_main.build_legal_ch1_upload_plan(
                ROOT, slot_id="S04_NEW", privacy="unlisted", publish_at="2026-11-24T20:30:00+05:30"
            )
        with self.assertRaisesRegex(ValueError, "timezone"):
            cli_main.build_legal_ch1_upload_plan(
                ROOT, slot_id="S04_NEW", privacy="private", publish_at="2026-11-24T20:30:00"
            )
        with self.assertRaisesRegex(ValueError, "expected_channel_id"):
            cli_main.build_legal_ch1_upload_plan(
                ROOT, slot_id="S04_NEW", privacy="private", expected_channel_id="bad-channel"
            )

        # 5) CLI yt-plan works with --dry-run and rejects missing --dry-run
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main.cli(["yt-plan", "--slot", "L01_NEW", "--privacy", "private", "--publish-at", "2026-11-26T20:30:00+05:30", "--dry-run"])
        self.assertEqual(rc, 0)
        out = json.loads(buf.getvalue())
        self.assertEqual(out["slot_id"], "L01_NEW")
        self.assertIs(out["delete_video_supported"], False)
        with self.assertRaises(SystemExit) as ctx:
            cli_main.cli(["yt-plan", "--slot", "S04_NEW", "--privacy", "private"])
        self.assertEqual(ctx.exception.code, 2)

    def test_cross_platform_staging_stays_pre_staged_and_unauthorized(self):
        """CH2/Instagram/Facebook may be pre-staged but never authorized here."""
        schedule = json.loads((ROOT / "config/ch1-youtube-launch-schedule.json").read_text())
        assets = json.loads((ROOT / "config/ch1-selected-assets.json").read_text())
        staging = schedule["cross_platform_staging"]
        self.assertIs(staging["staging_is_documentation_only"], True)
        self.assertIs(staging["owner_go_required_before_publish"], True)
        safety = staging["safety"]
        for key in ("publish_authorized", "auto_upload_enabled", "scheduler_active",
                    "performance_tracking_active", "cross_channel_mix_allowed",
                    "credential_shared_across_platforms"):
            self.assertIs(safety[key], False, f"{key} must stay false")
        self.assertIs(safety["manual_review_required"], True)
        for name in ("CH2", "Instagram", "Facebook"):
            entry = staging["platforms"][name]
            self.assertEqual(entry["queue_status"], "PRE_STAGED_NOT_AUTHORIZED")
            self.assertIs(entry["publish_authorized"], False)
            self.assertIs(entry["auto_upload_enabled"], False)
            self.assertIs(entry["scheduler_active"], False)
            self.assertIs(entry["time_slot"]["publish_authorized"], False)
        self.assertEqual(staging["platforms"]["CH2"]["language"], "hi-IN")
        for slot in staging["aligned_time_slots"]:
            self.assertIn(slot["platform"], staging["platforms"])
            self.assertIs(slot["publish_authorized"], False)

        def mutated(fn):
            data = copy.deepcopy(schedule)
            fn(data)
            return gate.validate_schedule(data, assets)

        def set_nested(*keys):
            def apply(data):
                node = data["cross_platform_staging"]
                for key in keys[:-1]:
                    node = node[key]
                node[keys[-1]] = True
            return apply

        self.assertEqual(gate.validate_schedule(schedule, assets), [])
        for keys in (
            ("safety", "auto_upload_enabled"),
            ("safety", "publish_authorized"),
            ("safety", "scheduler_active"),
            ("safety", "performance_tracking_active"),
            ("platforms", "CH2", "publish_authorized"),
            ("platforms", "Instagram", "auto_upload_enabled"),
            ("platforms", "Facebook", "scheduler_active"),
        ):
            self.assertTrue(mutated(set_nested(*keys)), f"{keys} must fail closed")

        def flip_language(data):
            data["cross_platform_staging"]["platforms"]["CH2"]["language"] = "en-US"

        def drop_manual_review(data):
            data["cross_platform_staging"]["safety"]["manual_review_required"] = False

        def claim_doc_only_false(data):
            data["cross_platform_staging"]["staging_is_documentation_only"] = False

        def slot_authorizes(data):
            data["cross_platform_staging"]["aligned_time_slots"][0]["publish_authorized"] = True

        def slot_unknown_platform(data):
            data["cross_platform_staging"]["aligned_time_slots"][0]["platform"] = "Trading"

        def slot_bad_time(data):
            data["cross_platform_staging"]["aligned_time_slots"][0]["publish_time_utc"] = "25:99"

        def slot_ch1_window_only(data):
            data["cross_platform_staging"]["aligned_time_slots"][0]["publish_time_utc"] = "13:00"

        for fn in (flip_language, drop_manual_review, claim_doc_only_false,
                   slot_authorizes, slot_unknown_platform, slot_bad_time):
            self.assertTrue(mutated(fn), f"{fn.__name__} must fail closed")

        # A CH2 slot at 13:00 UTC is outside CH1's Crossover window but valid for
        # the non-CH1 platform, so staging must not borrow CH1's window rule.
        self.assertEqual(mutated(slot_ch1_window_only), [])

        # Older configs without the section stay valid: the block is additive.
        legacy = copy.deepcopy(schedule)
        del legacy["cross_platform_staging"]
        self.assertEqual(gate.validate_schedule(legacy, assets), [])

class CH1OwnerPublishConsentPhase1Tests(unittest.TestCase):
    """PHASE 1: Owner-gated consent. Default-off, offline, no upload/delete/wipe."""

    def test_default_repository_state_never_authorizes_publish(self):
        report = gate.verify_publish_consent(ROOT)
        self.assertIs(report["authorized"], False)
        self.assertIs(report["owner_verified"], False)
        self.assertIs(report["upload_executed"], False)
        self.assertIs(report["delete_capable"], False)
        self.assertIs(report["network_call_executed"], False)
        self.assertIn("owner_consent_not_supplied", report["failures"])
        summary = gate.format_consent_line(report)
        self.assertIn("CH1_OWNER_CONSENT_BLOCKED", summary)
        self.assertIn("authorized=false", summary)
        self.assertIn("network=false", summary)

    def test_partial_proof_is_rejected(self):
        report = gate.verify_publish_consent(
            ROOT, consent_path=Path("/tmp/does-not-matter.json"), slot_id="S01_A"
        )
        self.assertIs(report["authorized"], False)
        self.assertIn("all_three_owner_proof_paths_required", report["failures"])

    def test_proof_material_inside_repository_is_rejected(self):
        inside = ROOT / "config" / "ch1-youtube-launch-schedule.json"
        report = gate.verify_publish_consent(
            ROOT,
            consent_path=inside,
            owner_pubkey_path=inside,
            consent_signature_path=inside,
            slot_id="S01_A",
        )
        self.assertIs(report["authorized"], False)
        self.assertIn("owner_proof_consent_inside_repository", report["failures"])

    def test_consent_cli_is_offline_and_always_closed_by_default(self):
        for args in (["--consent-check"], ["--consent-check", "--summary-only"]):
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                self.assertEqual(gate.main(args), 0)
            self.assertIn("false", buffer.getvalue())

    def test_adversarial_swarm_blocks_every_consent_attack(self):
        adv = gate.run_adversarial_swarm_audit(ROOT)
        self.assertEqual(adv["red_team_bypasses"], [])
        consent_attacks = [
            "consent_absent_never_authorizes",
            "consent_expired_window",
            "consent_slot_not_in_scope",
            "consent_trading_access_claimed",
            "consent_delete_claimed",
            "consent_cross_pillar_asset",
            "consent_inside_repository_path",
            "consent_forged_signature",
            "consent_asset_hash_mismatch",
        ]
        blocked = adv["blocked_attacks"]
        for name in consent_attacks:
            self.assertIn(name, blocked)
        self.assertIs(adv["publish_authorized"], False)
        self.assertIs(adv["auto_self_modify_repo"], False)



if __name__ == "__main__":
    unittest.main()
