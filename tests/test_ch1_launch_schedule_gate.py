"""Fail-closed regression tests for CH1 live YouTube launch & unlist schedule kit."""
from __future__ import annotations

import base64
import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from scripts import ch1_launch_schedule_gate as gate

ROOT = Path(__file__).resolve().parents[1]


class CH1LaunchScheduleGateTests(unittest.TestCase):
    def test_reviewed_public_key_is_the_owner_generated_ed25519_identity(self):
        # Independent fixture for the public-only key the owner generated
        # himself on 2026-12-01 via GENERATE-MY-OWNER-KEY.cmd (replacing the
        # earlier Drive-stored owner-pub.pem, whose matching private key the
        # owner confirmed he never actually held). No private material or
        # credential is required to run this check.
        expected = base64.b64decode("MCowBQYDK2VwAyEAfpF80/x4jjY2DUQ1xrMH6rXchW7aueycqPddCkoeQPk=")
        self.assertEqual(gate.TRUSTED_OWNER_ED25519_SPKI, expected)

    def test_account_readback_must_identify_one_exact_signed_channel(self):
        expected = gate.CH1_CONSENT_CHANNEL_ID
        match = {"id": expected}
        self.assertIsNone(gate.ch1_account_readback_failure(expected, json.dumps({"items": [match]}).encode()))
        cases = (
            ({"items": [{"id": "UC" + "x" * 22}]}, "target_mismatch"),
            ({"items": [match, match]}, "not_unique"),
            ({"items": [match], "nextPageToken": "more"}, "not_unique"),
            ({"items": []}, "not_unique"),
            ({"items": [match], "error": {}}, "malformed"),
        )
        for response, reason in cases:
            with self.subTest(reason=reason):
                self.assertEqual(gate.ch1_account_readback_failure(expected, json.dumps(response).encode()),
                                 "oauth_channel_readback_" + reason)
        for malformed in (b"\xff", b'{"items": [], "items": []}'):
            self.assertEqual(gate.ch1_account_readback_failure(expected, malformed),
                             "oauth_channel_readback_malformed")
        self.assertEqual(gate.ch1_account_readback_failure(expected, b" " * 16_385),
                         "oauth_channel_readback_response_size_invalid")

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

    def test_asset_identity_ambiguity_and_nonboolean_consent_fail_closed(self):
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text())
        for invalid in (None, [], {'assets': None}, {'assets': {}},
                        {'assets': [None]}, {'assets': [{'key': []}]},
                        {'assets': [{'key': ''}]},
                        dict(assets, assets=assets['assets'] + [copy.deepcopy(assets['assets'][0])])):
            with self.subTest(assets=invalid):
                failures = gate.validate_schedule(schedule, invalid)
                self.assertTrue(any('asset' in failure for failure in failures))
        for invalid_key in ([], {}, 1, ''):
            changed = copy.deepcopy(schedule)
            changed['slots'][0]['asset_key'] = invalid_key
            with self.subTest(asset_key=invalid_key):
                self.assertTrue(any('locked asset hash/name mismatch' in failure for failure in
                                    gate.validate_schedule(changed, assets)))
        authorized = copy.deepcopy(schedule)
        authorized['slots'][0]['publish_authorized'] = True
        for result in (1, 'true', {'ok': True}, [True]):
            with self.subTest(consent=result):
                failures = gate.validate_schedule(authorized, assets, slot_consent_verifier=lambda sid: result)
                self.assertTrue(any('no verified owner consent' in failure for failure in failures))
        self.assertFalse(any('no verified owner consent' in failure for failure in
                             gate.validate_schedule(authorized, assets, slot_consent_verifier=lambda sid: True)))

    def test_packaged_asset_identity_and_consent_rules_match_root(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_schedule_asset_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        with mock.patch(__name__ + '.gate', packaged):
            self.test_asset_identity_ambiguity_and_nonboolean_consent_fail_closed()

    def test_present_queues_require_objects_real_iso_dates_and_integer_days(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_queue_date_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        original = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text())
        for validator in (gate, packaged):
            # Preserve optional older calendars and real leap-day dates.
            absent = copy.deepcopy(original)
            absent.pop('seven_day_pre_staged_queue')
            for entry in absent['cross_platform_staging']['platforms'].values():
                entry.pop('seven_day_queue', None)
            self.assertEqual(validator._queue_failures(absent), [])
            day = copy.deepcopy(original['seven_day_pre_staged_queue']['days'][0])
            for valid_date in ('2024-02-29', '2026-12-31', '2027-01-01'):
                day['date'] = valid_date
                self.assertFalse(any('ISO date' in failure for failure in
                                     validator._queue_day_failures('CH1', day, 1, need_backup=True)))
            for pillar in ('CH1', 'CH2', 'Instagram', 'Facebook'):
                def queue_parent(doc):
                    return ((doc, 'seven_day_pre_staged_queue') if pillar == 'CH1' else
                            (doc['cross_platform_staging']['platforms'][pillar], 'seven_day_queue'))
                for invalid in (None, [], 'present but malformed'):
                    changed = copy.deepcopy(original)
                    parent, key = queue_parent(changed)
                    parent[key] = invalid
                    with self.subTest(surface=validator.__name__, pillar=pillar, invalid=invalid):
                        self.assertTrue(any('queue' in failure for failure in validator.validate_schedule(changed, assets)))
                for field, invalid in (('date', '2026-99-99'), ('date', '2026-02-30'),
                                       ('date', '2026-11-20suffix'), ('date', '20261120'),
                                       ('date', 20261120), ('date', None), ('day', True), ('day', 1.0)):
                    changed = copy.deepcopy(original)
                    parent, key = queue_parent(changed)
                    parent[key]['days'][0][field] = invalid
                    with self.subTest(surface=validator.__name__, pillar=pillar, field=field, invalid=invalid):
                        self.assertTrue(any('ISO date' in failure or 'day number' in failure for failure in
                                            validator.validate_schedule(changed, assets)))

    def test_ch1_queue_lock_flags_cannot_be_truthy_or_missing(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_queue_lock_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        original = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text())
        for validator in (gate, packaged):
            for value in (None, 0, 1, 'false', 'true', [], {}):
                changed = copy.deepcopy(original)
                changed['seven_day_pre_staged_queue']['days'][1]['locked'] = value
                with self.subTest(surface=validator.__name__, value=value):
                    self.assertTrue(any('explicit boolean locked' in failure for failure in
                                        validator.validate_schedule(changed, assets)))
            changed = copy.deepcopy(original)
            del changed['seven_day_pre_staged_queue']['days'][1]['locked']
            self.assertTrue(any('explicit boolean locked' in failure for failure in
                                validator.validate_schedule(changed, assets)))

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

        # RULE 33 / FILE 04 Section E4: the static false-lock is deleted, but config
        # may never self-authorize — a truthy publish_authorized here is a hard failure.
        bad_pub = copy.deepcopy(schedule)
        bad_pub["lifetime_guardrails"]["publish_authorized"] = True
        self.assertIn("lifetime ownership guardrail violation", gate.validate_schedule(bad_pub, assets))

        # The authority marker must stay gate-derived; any other value fails closed
        bad_auth = copy.deepcopy(schedule)
        bad_auth["lifetime_guardrails"]["publish_authority"] = "owner_flip"
        self.assertIn("lifetime ownership guardrail violation", gate.validate_schedule(bad_auth, assets))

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

    def test_offline_3tier_adversarial_swarm_blocks_all_attacks_without_auto_patching(self):
        adv = gate.run_adversarial_swarm_audit(ROOT)
        self.assertTrue(adv["ok"], adv)
        self.assertIs(adv["tier1_generator_passed_compliance"], True)
        self.assertEqual(adv["red_team_attacks_run"], 23)
        self.assertEqual(adv["red_team_attacks_blocked"], 23)
        self.assertEqual(adv["red_team_bypasses"], [])
        self.assertIs(adv["auto_self_modify_repo"], False)
        self.assertIs(adv["publish_authorized"], False)
        summary = gate.format_adversarial_summary(adv)
        self.assertIn("CH1_ADVERSARIAL_SWARM_OK", summary)
        self.assertIn("blocked=23", summary)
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

        for fn in (flip_language, drop_manual_review, claim_doc_only_false,
                   slot_authorizes, slot_unknown_platform, slot_bad_time):
            self.assertTrue(mutated(fn), f"{fn.__name__} must fail closed")

        # A CH2 slot at 13:00 UTC is outside CH1's Crossover window but valid for
        # the non-CH1 platform, so staging must not borrow CH1's window rule.
        self.assertEqual(staging["aligned_time_slots"][0]["publish_time_utc"], "13:00")

    def test_schedule_validation_is_repeatable_and_preserves_all_input_fields(self):
        paths = (ROOT / gate.SCHEDULE_REL, ROOT / gate.ASSETS_REL)
        originals = [path.read_bytes() for path in paths]
        schedule, assets = [json.loads(raw) for raw in originals]
        schedule['extension_fixture'] = {'voice': 'locked-fixture', 'rate': 0.90,
                                         'pitch_ratio': 0.98, 'empty': [], 'optional': None}
        assets['extension_fixture'] = {'sample_rate': 44100, 'loudness_lufs': -14,
                                       'script': 'Exact Unicode …\\nKeep punctuation!?'}
        before = copy.deepcopy((schedule, assets))
        for _ in range(3):
            self.assertEqual(gate.validate_schedule(schedule, assets), [])
            self.assertEqual((schedule, assets), before)
        # Repeated rejection must not silently repair, roll or deduplicate slots.
        schedule['slots'][1]['slot_id'] = schedule['slots'][0]['slot_id']
        invalid_before = copy.deepcopy((schedule, assets))
        errors = gate.validate_schedule(schedule, assets)
        self.assertTrue(any('duplicate' in error for error in errors), errors)
        for _ in range(3):
            self.assertEqual(gate.validate_schedule(schedule, assets), errors)
            self.assertEqual((schedule, assets), invalid_before)
        self.assertEqual([path.read_bytes() for path in paths], originals)

    def test_schedule_rejects_duplicate_ids_and_disagreeing_time_views(self):
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text())
        for target, field, value, failure in (
            ("ch1", "publish_time_ist", "20:35", "slot UTC and Asia/Kolkata times disagree"),
            ("ch2", "publish_time_ist", "17:30", "staging slot UTC and Asia/Kolkata times disagree"),
            ("ch2", "publish_time_utc", "12:00", "aligned UTC time differs"),
            ("ch2", "timezone", "UTC", "staging slot UTC and Asia/Kolkata times disagree"),
            ("ch2", "slot_id", schedule["slots"][0]["slot_id"], "invalid or duplicate"),
            ("ch2", "slot_id", "IG_STANDBY_1", "invalid or duplicate"),
            ("ch2", "slot_id", [], "invalid or duplicate"),
        ):
            with self.subTest(target=target, field=field, value=value):
                changed = copy.deepcopy(schedule)
                slot = (changed["slots"][0] if target == "ch1"
                        else changed["cross_platform_staging"]["aligned_time_slots"][0])
                self.assertNotEqual(slot.get(field), value)
                slot[field] = value
                errors = gate.validate_schedule(changed, assets)
                self.assertTrue(any(failure in err for err in errors), errors)
        self.assertEqual(gate._ist_clock("20:30"), "02:00")  # wrap midnight
        self.assertEqual(gate.validate_schedule(schedule, assets), [])  # CH1 queue references are not new slots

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
        self.assertIn("owner_consent_and_signature_required", report["failures"])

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

    def test_adversarial_audit_does_not_pass_if_signature_probes_cannot_run(self):
        with mock.patch.object(gate.shutil, "which", return_value=None):
            adv = gate.run_adversarial_swarm_audit(ROOT)
        self.assertFalse(adv["ok"])
        self.assertNotIn("consent_forged_signature", adv["red_team_bypasses"])
        self.assertIn("consent_forged_signature", adv["red_team_unverified"])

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


# ---------------------------------------------------------------------------
# CH1 upload execution gate (offline, fail-closed, no network call anywhere)
#
# The gate under test is _cli_main.build_upload_execution_gate. It is the only thing
# that may ever authorize a real CH1 upload, so these tests prove the closed
# default as well as the safe path. Every test runs offline and uses only the
# openssl binary; nothing here performs an upload, a deletion or a wipe.
# ---------------------------------------------------------------------------
import hashlib
import os
import shutil
import subprocess
import tempfile
from datetime import datetime as _dt, timedelta as _td, timezone as _tz

import main as _cli_main


UPLOAD_SLOT = "S04_NEW"
CHANNEL_ID = "UCuy4vdFV3fHUmbhXCKmSHtg"
PRIVATE = "https://www.googleapis.com/auth/youtube.upload"
READONLY = "https://www.googleapis.com/auth/youtube.readonly"


def bind_dispatch_fixture(vault: Path, runtime: Path) -> Path:
    """Build the paired lock and descriptor in a disposable test directory."""
    vault.mkdir(exist_ok=True)
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime.parent / "app").mkdir(exist_ok=True)
    lock = runtime / gate.CROSS_DISPATCH_LOCK
    lock.touch(mode=0o600, exist_ok=False)

    def identity(path: Path) -> list[int]:
        info = path.lstat()
        return [info.st_dev, info.st_ino]

    pin = vault.with_name(vault.name + ".ch1-dispatch-binding.json")
    # Only staged fixture dispatch files are eligible for the reviewed baseline.
    history = {}
    for lane, folder, prefix, ledger in (
        ("root", vault, "ch1-dispatch-", "ch1-stock-ledger.json"),
        ("kit", runtime, "legal-upload-", "legal-uploads-ledger.jsonl"),
    ):
        entries = [*folder.glob(f"{prefix}*.intent.json"), *folder.glob(f"{prefix}*.result.json")]
        if (folder / ledger).is_file():
            entries.append(folder / ledger)
        history[lane] = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in entries if path.is_file() and not path.is_symlink()}
    doc = {"schema": gate.CROSS_DISPATCH_SCHEMA, "vault_id": identity(vault),
           "kit_runtime": str(runtime), "kit_runtime_id": identity(runtime), "lock_id": identity(lock),
           "history": history}
    raw = json.dumps(doc).encode("utf-8")
    with os.fdopen(os.open(pin, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb") as out:
        out.write(raw)
    lock.write_bytes(b"\0" + hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n")
    return pin


def _openssl() -> str | None:
    return shutil.which("openssl")


def _slot(root: Path = ROOT) -> dict:
    schedule = json.loads((root / "config/ch1-youtube-launch-schedule.json").read_text())
    return next(s for s in schedule["slots"] if s["slot_id"] == UPLOAD_SLOT)


def _consent_document(*, now: datetime | None = None, **overrides) -> dict:
    slot = _slot()
    current = now or _dt.now(_tz.utc)
    document = {
        "authorization_id": "OWNER-TEST-UPLOAD-GATE-001",
        "owner_id": "praveenkhattri51296-beep",
        "channel_id": CHANNEL_ID,
        "slot_ids": [UPLOAD_SLOT],
        "not_before_utc": current.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at_utc": (current + _td(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_uploads": 1,
        "per_slot_sha256": {UPLOAD_SLOT: slot["sha256"]},
        "per_slot_thumbnail_sha256": {UPLOAD_SLOT: slot["v3_thumbnail"]["sha256"]},
        "trading_finance_access": False,
        "delete_authorized": False,
        "wipe_authorized": False,
        "cross_pillar_assets": False,
    }
    document.update(overrides)
    return document


def _authorized_dispatch_fixture(*, expires_at_utc="2026-11-27T16:30:00Z", not_before_utc="2026-11-27T14:00:00Z"):
    planned = _slot()
    return {"upload_authorized": True, "signed_channel_id": CHANNEL_ID, "slot_id": UPLOAD_SLOT,
            "asset_sha256": planned["sha256"], "thumbnail_sha256": planned["v3_thumbnail"]["sha256"],
            "consent_expires_at_utc": expires_at_utc, "consent_not_before_utc": not_before_utc,
            "authorization_id": "OFFLINE-ROOT-FIXTURE", "max_uploads": 2}


class _SignedOwner:
    """A throwaway Owner keypair plus a signed consent, all in a temp dir."""

    def __init__(self, directory: Path, document: dict | None = None):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.private_key = directory / "owner-priv.pem"
        self.public_key = directory / "owner-pub.pem"
        self.consent = directory / "consent.json"
        self.signature = directory / "consent.sig"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(self.private_key)],
                       check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", str(self.private_key), "-pubout", "-out", str(self.public_key)],
                       check=True, capture_output=True)
        self.sign(document or _consent_document())

    def public_der(self) -> bytes:
        return subprocess.run(["openssl", "pkey", "-pubin", "-in", str(self.public_key),
                               "-outform", "DER"], check=True, capture_output=True).stdout

    def sign(self, document: dict) -> None:
        self.consent.write_text(json.dumps(document, indent=2), encoding="utf-8")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(self.private_key),
                        "-rawin", "-in", str(self.consent), "-out", str(self.signature)],
                       check=True, capture_output=True)


def _write_session(vault: Path, scope: str = f"{PRIVATE} {READONLY}") -> None:
    vault.mkdir(parents=True, exist_ok=True)
    (vault / _cli_main.OAUTH_TOKEN_FILENAME).write_text(json.dumps({
        "client_id": "test-client.apps.googleusercontent.com",
        "client_secret": "test-secret",
        "refresh_token": "test-refresh",
        "scope": scope,
    }), encoding="utf-8")


@unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
class UploadExecutionGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.owner = _SignedOwner(self.tmp / "owner")
        self.vault = self.tmp / "private-vault"
        _write_session(self.vault)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _gate(self, **overrides):
        arguments = dict(
            slot_id=UPLOAD_SLOT,
            vault=self.vault,
            consent_path=self.owner.consent,
            owner_pubkey_path=self.owner.public_key,
            consent_signature_path=self.owner.signature,
        )
        arguments.update(overrides)
        fixture_key = self.owner.public_der()
        with mock.patch.object(gate, "TRUSTED_OWNER_ED25519_SPKI", fixture_key):
            return _cli_main.build_upload_execution_gate(ROOT, **arguments)

    def test_closed_by_default_when_no_consent_is_supplied(self) -> None:
        report = _cli_main.build_upload_execution_gate(ROOT, slot_id=UPLOAD_SLOT)
        self.assertFalse(report["upload_authorized"])
        self.assertFalse(report["upload_executed"])
        self.assertFalse(report["network_call_executed"])
        self.assertEqual(report["state"], "BLOCKED_CONSENT")
        self.assertIn("owner_consent_not_supplied", report["failures"])

    def test_offline_gate_pass_does_not_claim_account_binding_or_unattended_authority(self) -> None:
        report = self._gate()
        self.assertTrue(report["upload_authorized"], report["failures"])
        self.assertEqual(report["state"], "READY_FOR_OWNER_LAPTOP_EXECUTION")
        self.assertEqual(report["signed_channel_id"], CHANNEL_ID)
        signed = json.loads(self.owner.consent.read_bytes())
        self.assertEqual(report["consent_not_before_utc"], signed["not_before_utc"])
        self.assertEqual(report["consent_expires_at_utc"], signed["expires_at_utc"])
        self.assertFalse(report["provider_account_binding_verified"])
        self.assertFalse(report["owner_offline_publish_authorized"])
        self.assertFalse(report["network_call_executed"])
        self.assertFalse(report["upload_executed"])
        self.assertFalse(report["delete_capable"])
        self.assertFalse(report["wipe_capable"])
        self.assertFalse(report["public_publish_possible"])
        self.assertEqual(report["privacy"], "private")
        self.assertFalse(report["oauth_secret_material_exposed"])

    def test_signature_and_consent_are_enough_without_a_caller_key(self) -> None:
        report = self._gate(owner_pubkey_path=None)
        self.assertTrue(report["consent"]["owner_verified"], report["failures"])
        self.assertTrue(report["upload_authorized"], report["failures"])
        self.assertFalse(report["network_call_executed"])

    def test_signed_off_target_channel_refuses_before_vault_read(self) -> None:
        self.owner.sign(_consent_document(channel_id="UC" + "x" * 22))
        with mock.patch.object(_cli_main, "load_oauth_session") as load_vault:
            report = self._gate(owner_pubkey_path=None)
        load_vault.assert_not_called()
        self.assertTrue(report["consent"]["owner_verified"])
        self.assertIn("consent_channel_id_does_not_match_ch1_target", report["failures"])
        self.assertFalse(report["upload_authorized"])
        self.assertFalse(report["network_call_executed"])

    def test_signature_from_another_key_still_fails_with_no_caller_key(self) -> None:
        attacker = _SignedOwner(self.tmp / "other-signer")
        report = self._gate(consent_path=attacker.consent, owner_pubkey_path=None,
                            consent_signature_path=attacker.signature)
        self.assertFalse(report["consent"]["owner_verified"])
        self.assertIn("ed25519_signature_mismatch", report["failures"])
        self.assertFalse(report["upload_authorized"])

    def test_verified_bytes_are_parsed_without_rereading_the_input(self) -> None:
        doc = _consent_document(authorization_id="ORIGINAL-APPROVAL")
        self.owner.sign(doc)
        validate = gate._openssl_ed25519_verify

        def verify_then_replace(*args):
            verdict = validate(*args)
            self.assertTrue(verdict[0])
            self.owner.consent.write_text(json.dumps(dict(doc, authorization_id="REPLACEMENT")))
            return verdict

        with mock.patch.object(gate, "TRUSTED_OWNER_ED25519_SPKI", self.owner.public_der()), \
             mock.patch.object(gate, "_openssl_ed25519_verify", side_effect=verify_then_replace):
            report = gate.verify_publish_consent(ROOT, slot_id=UPLOAD_SLOT, consent_path=self.owner.consent,
                                                 consent_signature_path=self.owner.signature)
        self.assertTrue(report["authorized"], report["failures"])
        self.assertEqual(report["authorization_id"], "ORIGINAL-APPROVAL")

    def test_signed_duplicate_json_is_refused(self) -> None:
        doc = json.dumps(_consent_document()).replace('"max_uploads": 1', '"max_uploads": 1, "max_uploads": 99')
        self.owner.consent.write_text(doc, encoding="utf-8")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(self.owner.private_key),
                        "-rawin", "-in", str(self.owner.consent), "-out", str(self.owner.signature)],
                       check=True, capture_output=True)
        report = self._gate(owner_pubkey_path=None)
        self.assertFalse(report["upload_authorized"])
        self.assertTrue(report["consent"]["owner_verified"])
        self.assertIn("consent_document_unreadable_or_invalid_json", report["failures"])

    def test_missing_oauth_session_keeps_gate_closed(self) -> None:
        empty = self.tmp / "empty-vault"
        empty.mkdir()
        report = self._gate(vault=empty)
        self.assertFalse(report["upload_authorized"])
        self.assertEqual(report["state"], "BLOCKED_OAUTH_VAULT")
        self.assertIn("oauth_session_missing_in_private_vault", report["failures"])

    def test_vault_inside_repository_is_rejected(self) -> None:
        inside = ROOT / ".upload-gate-test-vault"
        try:
            _write_session(inside)
            report = self._gate(vault=inside)
            self.assertFalse(report["upload_authorized"])
            self.assertIn("vault_inside_repository_rejected", report["failures"])
        finally:
            shutil.rmtree(inside, ignore_errors=True)

    def test_vault_inside_synced_folder_is_rejected(self) -> None:
        for folder in ("Google Drive", "Dropbox", "OneDrive"):
            with self.subTest(folder=folder):
                synced = self.tmp / "My Google Drive" / folder / "private-vault"
                _write_session(synced)
                report = self._gate(vault=synced)
                self.assertFalse(report["upload_authorized"])
                self.assertEqual(report["state"], "BLOCKED_OAUTH_VAULT")
                self.assertTrue(any("vault_inside_synced_folder_rejected" in f
                                    for f in report["failures"]), report["failures"])

    def test_personal_or_delete_oauth_scopes_are_rejected(self) -> None:
        for scope in (
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/drive",
            "https://www.googleapis.com/auth/youtube.force-ssl",
            "https://www.googleapis.com/auth/youtube",
        ):
            with self.subTest(scope=scope):
                victim = self.tmp / ("vault-" + hashlib.sha256(scope.encode()).hexdigest()[:8])
                _write_session(victim, scope=scope)
                report = self._gate(vault=victim)
                self.assertFalse(report["upload_authorized"])
                self.assertEqual(report["state"], "BLOCKED_OAUTH_VAULT")
                self.assertTrue(any("oauth_session_scope_firewall_blocked" in f
                                    for f in report["failures"]), report["failures"])

    def test_forged_signature_keeps_gate_closed(self) -> None:
        attacker = _SignedOwner(self.tmp / "attacker", _consent_document())
        report = self._gate(consent_signature_path=attacker.signature)
        self.assertFalse(report["upload_authorized"])
        self.assertEqual(report["state"], "BLOCKED_CONSENT")
        self.assertIn("ed25519_signature_mismatch", report["failures"])

    def test_consent_signed_by_unpinned_key_is_rejected(self) -> None:
        attacker = _SignedOwner(self.tmp / "attacker-unpinned", _consent_document())
        report = self._gate(
            consent_path=attacker.consent,
            owner_pubkey_path=attacker.public_key,
            consent_signature_path=attacker.signature,
        )
        self.assertFalse(report["upload_authorized"])
        self.assertIn("owner_pubkey_does_not_match_approved_key", report["failures"])
        self.assertFalse(report["consent"]["owner_verified"])

    def test_delete_authorization_can_never_be_granted(self) -> None:
        self.owner.sign(_consent_document(delete_authorized=True))
        report = self._gate()
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_delete_forbidden", report["failures"])

    def test_wipe_authorization_can_never_be_granted(self) -> None:
        self.owner.sign(_consent_document(wipe_authorized=True))
        report = self._gate()
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_wipe_forbidden", report["failures"])

    def test_expired_consent_keeps_gate_closed(self) -> None:
        past = _dt.now(_tz.utc) - _td(days=1)
        self.owner.sign(_consent_document(
            not_before_utc=past.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires_at_utc=(past + _td(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ))
        report = self._gate()
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_expired", report["failures"])

    def test_consent_can_never_unlock_a_different_slot(self) -> None:
        report = self._gate(slot_id="S05_NEW")
        self.assertFalse(report["upload_authorized"])
        self.assertIn("consent_slot_not_authorized", report["failures"])

    def test_asset_hash_must_match_the_locked_schedule(self) -> None:
        asset = self.tmp / "video.mp4"
        asset.write_bytes(b"not the real master")
        thumbnail = self.tmp / "thumb.png"
        thumbnail.write_bytes(b"not the real thumbnail")
        report = self._gate(asset_path=asset, thumbnail_path=thumbnail)
        self.assertFalse(report["upload_authorized"])
        self.assertEqual(report["state"], "BLOCKED_ASSETS")
        self.assertIn("asset_hash_mismatch", report["failures"])
        self.assertIn("thumbnail_hash_mismatch", report["failures"])

    def test_matching_asset_hashes_are_hash_bound(self) -> None:
        asset = self.tmp / "video.mp4"
        asset.write_bytes(b"real master bytes")
        thumbnail = self.tmp / "thumb.png"
        thumbnail.write_bytes(b"real thumbnail bytes")
        document = _consent_document()
        document["per_slot_sha256"][UPLOAD_SLOT] = hashlib.sha256(asset.read_bytes()).hexdigest()
        document["per_slot_thumbnail_sha256"][UPLOAD_SLOT] = hashlib.sha256(thumbnail.read_bytes()).hexdigest()
        # The consent hashes must also agree with the locked schedule, so this
        # test proves the binding fails closed rather than trusting the consent.
        self.owner.sign(document)
        report = self._gate(asset_path=asset, thumbnail_path=thumbnail)
        self.assertFalse(report["upload_authorized"], report["failures"])
        self.assertTrue(any("differs_from_locked_schedule" in f for f in report["failures"]),
                        report["failures"])

    def test_report_never_leaks_secret_material(self) -> None:
        report = json.dumps(self._gate(), ensure_ascii=False)
        for secret in ("test-secret", "test-refresh", "client_secret", "refresh_token"):
            self.assertNotIn(secret, report)


@unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
class VaultPathTests(unittest.TestCase):
    def test_default_vault_follows_the_owner_private_vault_contract(self) -> None:
        vault = _cli_main.default_private_vault()
        self.assertNotIn("Google Drive", str(vault))
        self.assertNotIn("Dropbox", str(vault))

    def test_environment_override_cannot_point_into_the_repository(self) -> None:
        with self.assertRaises(ValueError):
            _cli_main.assert_vault_is_private(ROOT)


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# CH1 upload engine — the only code that may reach the network.
#
# These tests never contact YouTube. They prove the process guards fail closed
# (CI, non-TTY, missing owner acknowledgement), that the engine refuses public,
# and that when the offline gate is closed the engine performs ZERO network
# calls. The closed-offline-gate tests use a fake Owner terminal so they
# exercise consent and hash verification, not an earlier process refusal.
# ---------------------------------------------------------------------------
class _NetworkTrap:
    """Patch main._youtube_open and record any attempt.

    Any call is recorded before it is refused, so a zero count is real proof
    that the engine never tried to reach the network.
    """

    def __init__(self) -> None:
        self.calls: list[object] = []

    def __enter__(self) -> "_NetworkTrap":
        self._original = _cli_main._youtube_open

        def trap(*args, **kwargs):
            self.calls.append(args[0] if args else None)
            raise AssertionError("the engine attempted a network call")

        _cli_main._youtube_open = trap
        return self

    def __exit__(self, *exc_info) -> None:
        _cli_main._youtube_open = self._original


class UploadEngineGuardTests(unittest.TestCase):
    """Process guards: there is no override, by design."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.asset = self.tmp / "video.mp4"
        self.asset.write_bytes(b"not the real master")
        self.thumbnail = self.tmp / "thumb.png"
        self.thumbnail.write_bytes(b"not the real thumbnail")
        self.owner = _SignedOwner(self.tmp / "owner")
        self.vault = self.tmp / "private-vault"
        _write_session(self.vault)
        self._saved = {k: os.environ.get(k) for k in ("GITHUB_ACTIONS", "KHATTRI_ENGINE_ALLOW")}

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _guarded(self, **overrides):
        arguments = dict(slot_id=UPLOAD_SLOT, asset_path=self.asset,
                         thumbnail_path=self.thumbnail, vault=self.vault,
                         consent_path=self.owner.consent,
                         owner_pubkey_path=self.owner.public_key,
                         consent_signature_path=self.owner.signature)
        arguments.update(overrides)
        return _cli_main.execute_ch1_upload(**arguments)

    def test_engine_refuses_ci_runners(self) -> None:
        os.environ["GITHUB_ACTIONS"] = "true"
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"
        with self.assertRaises(_cli_main.UploadRefused) as caught:
            self._guarded()
        self.assertIn("engine_refuses_ci_runners", str(caught.exception))

    def test_engine_requires_an_interactive_owner_terminal(self) -> None:
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"
        with self.assertRaises(_cli_main.UploadRefused) as caught:
            self._guarded()
        self.assertIn("engine_requires_an_interactive_owner_terminal", str(caught.exception))

    def test_engine_requires_explicit_owner_acknowledgement(self) -> None:
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ.pop("KHATTRI_ENGINE_ALLOW", None)

        # Pretend a real terminal so the check order reaches the ack stage.
        class _Tty:
            def isatty(self):
                return True

        original = _cli_main.sys.stdin
        _cli_main.sys.stdin = _Tty()
        try:
            with self.assertRaises(_cli_main.UploadRefused) as caught:
                self._guarded()
        finally:
            _cli_main.sys.stdin = original
        self.assertIn("engine_requires_explicit_owner_confirmation_env", str(caught.exception))

    def test_guard_is_reached_before_any_network_work(self) -> None:
        os.environ["GITHUB_ACTIONS"] = "true"
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"
        with _NetworkTrap() as trap:
            with self.assertRaises(_cli_main.UploadRefused):
                self._guarded()
        self.assertEqual(trap.calls, [])


class UploadEngineFailClosedTests(unittest.TestCase):
    """Closed offline or terminal gates mean zero network calls."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.asset = self.tmp / "video.mp4"
        self.asset.write_bytes(b"not the real master")
        self.thumbnail = self.tmp / "thumb.png"
        self.thumbnail.write_bytes(b"not the real thumbnail")
        self.owner = _SignedOwner(self.tmp / "owner")
        self.vault = self.tmp / "private-vault"
        _write_session(self.vault)
        bind_dispatch_fixture(self.vault, self.tmp.resolve() / "kit/runtime")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _run(self, *, owner_terminal=True, **overrides):
        arguments = dict(slot_id=UPLOAD_SLOT, asset_path=self.asset,
                         thumbnail_path=self.thumbnail, vault=self.vault,
                         consent_path=self.owner.consent,
                         owner_pubkey_path=self.owner.public_key,
                         consent_signature_path=self.owner.signature)
        arguments.update(overrides)
        if not owner_terminal:
            return _cli_main.run_ch1_upload(**arguments)
        with (mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "false", "KHATTRI_ENGINE_ALLOW": "YES_I_AM_THE_OWNER"}),
              mock.patch.object(_cli_main.sys, "stdin", mock.Mock(isatty=lambda: True)),
              mock.patch.object(_cli_main, "_dispatch_now", return_value=_dt(2026, 11, 27, 15, tzinfo=_tz.utc))):
            return _cli_main.run_ch1_upload(**arguments)

    def test_engine_refuses_public_privacy(self) -> None:
        with self.assertRaisesRegex(_cli_main.UploadRefused, "direct_public_publish_blocked"):
            self._run(privacy="public")
        with self.assertRaisesRegex(_cli_main.UploadRefused, "ch1_execution_requires_private"):
            self._run(privacy="unlisted")

    def test_asset_hash_mismatch_makes_zero_network_calls(self) -> None:
        with _NetworkTrap() as trap:
            with self.assertRaises(_cli_main.UploadRefused) as caught:
                self._run()
        self.assertIn("offline_gate_closed", str(caught.exception))
        self.assertEqual(trap.calls, [], "the engine reached for the network while blocked")

    def test_forged_consent_makes_zero_network_calls(self) -> None:
        attacker = _SignedOwner(self.tmp / "attacker", _consent_document())
        with _NetworkTrap() as trap:
            with self.assertRaises(_cli_main.UploadRefused):
                self._run(consent_path=attacker.consent,
                          consent_signature_path=attacker.signature)
        self.assertEqual(trap.calls, [])

    def test_low_level_call_requires_owner_process_guard_before_offline_or_network_work(self) -> None:
        with (mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "false", "KHATTRI_ENGINE_ALLOW": "YES_I_AM_THE_OWNER"}),
              mock.patch.object(_cli_main.sys, "stdin", mock.Mock(isatty=lambda: False)),
              mock.patch.object(_cli_main, "build_upload_execution_gate") as offline,
              _NetworkTrap() as trap):
            with self.assertRaisesRegex(_cli_main.UploadRefused, "engine_requires_an_interactive_owner_terminal"):
                self._run(owner_terminal=False)
        offline.assert_not_called()
        self.assertEqual(trap.calls, [], "unguarded low-level call must stop before network")

    def test_direct_network_helpers_require_owner_confirmation(self) -> None:
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ.pop("KHATTRI_ENGINE_ALLOW", None)

        class _Tty:
            def isatty(self):
                return True

        helpers = (
            lambda: _cli_main.exchange_refresh_token({
                "client_id": "id", "client_secret": "secret", "refresh_token": "refresh"
            }),
            lambda: _cli_main._verify_oauth_channel("token", CHANNEL_ID),
            lambda: _cli_main._start_resumable_session(
                "token", {"youtube_api_v3_payload": {"snippet": {}, "status": {}}}, 1
            ),
            lambda: _cli_main._stream_video("https://example.invalid/session", self.asset, "token"),
            lambda: _cli_main._set_thumbnail("video-id", self.thumbnail, "token"),
        )
        with mock.patch.object(_cli_main.sys, "stdin", _Tty()):
            with _NetworkTrap() as trap:
                for helper in helpers:
                    with self.assertRaises(_cli_main.UploadRefused) as caught:
                        helper()
                    self.assertIn("engine_requires_explicit_owner_confirmation_env",
                                  str(caught.exception))
        self.assertEqual(trap.calls, [], "direct helper must refuse before network")

    def test_refreshed_token_is_checked_before_any_ch1_write(self) -> None:
        preflight = _authorized_dispatch_fixture()
        for provider_id, expected_error in (("UC" + "x" * 22, "oauth_channel_readback_target_mismatch"),
                                            (CHANNEL_ID, "AWAITING_PROVIDER_RECONCILIATION")):
            with self.subTest(provider_matches=provider_id == CHANNEL_ID):
                token_response = mock.MagicMock()
                token_response.__enter__.return_value.read.return_value = json.dumps({
                    "access_token": "test-access", "scope": f"{PRIVATE} {READONLY}",
                }).encode()
                binding_response = mock.MagicMock()
                binding_response.__enter__.return_value.status = 200
                binding_response.__enter__.return_value.read.return_value = json.dumps({
                    "items": [{"id": provider_id}],
                }).encode()
                with mock.patch.object(_cli_main, "build_upload_execution_gate", return_value=preflight), \
                     mock.patch.object(_cli_main, "_engine_guard"), \
                     mock.patch.object(_cli_main, "_youtube_open", side_effect=[token_response, binding_response]) as http, \
                     mock.patch.object(_cli_main, "_start_resumable_session",
                                       side_effect=_cli_main.UploadRefused("fixture_stops_before_write")) as first_write:
                    with self.assertRaisesRegex(_cli_main.UploadRefused, expected_error):
                        self._run()
                requests = [call.args[0] for call in http.call_args_list]
                self.assertEqual([(r.method, r.full_url) for r in requests], [
                    ("POST", _cli_main.YOUTUBE_TOKEN_URL), ("GET", _cli_main.YOUTUBE_CHANNEL_READBACK_URL),
                ])
                self.assertEqual(requests[1].get_header("Authorization"), "Bearer test-access")
                intent = self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.intent.json"
                if provider_id == CHANNEL_ID:
                    first_write.assert_called_once()
                    self.assertEqual(first_write.call_args.args[0], "test-access")
                    self.assertTrue(intent.is_file())
                else:
                    first_write.assert_not_called()
                    self.assertFalse(intent.exists())

    def test_refreshed_upload_only_scope_is_not_sufficient(self) -> None:
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "access_token": "test-access", "scope": PRIVATE,
        }).encode()
        with mock.patch.object(_cli_main, "_engine_guard"), \
             mock.patch.object(_cli_main, "_youtube_open", return_value=response):
            with self.assertRaisesRegex(_cli_main.UploadRefused, "oauth_granted_upload_and_readonly_scopes_required"):
                _cli_main.exchange_refresh_token(_cli_main.load_oauth_session(self.vault))

    def test_provider_transport_refuses_redirect_and_ignores_proxy_settings(self) -> None:
        request = _cli_main.Request(_cli_main.YOUTUBE_CHANNEL_READBACK_URL,
                                    headers={"Authorization": "Bearer fixture"})
        with mock.patch.object(_cli_main, "_engine_guard"), \
             mock.patch.object(_cli_main, "build_opener") as opener:
            _cli_main._youtube_open(request, timeout=10)
            proxy, redirect = opener.call_args.args
            self.assertEqual(proxy.proxies, {})
            self.assertIsNone(redirect.redirect_request(request, None, 302, "Redirect", {}, "https://other.invalid"))
            with self.assertRaisesRegex(_cli_main.UploadRefused, "youtube_request_endpoint_not_allowed"):
                _cli_main._youtube_open(_cli_main.Request("https://other.invalid"), timeout=10)
        opener.assert_called_once()

    def test_upload_transport_rejects_unexpected_location_without_using_credentials(self) -> None:
        with mock.patch.object(_cli_main, "_engine_guard"), _NetworkTrap() as trap:
            with self.assertRaisesRegex(_cli_main.UploadRefused, "upload_session_location_not_allowed"):
                _cli_main._stream_video("https://unapproved.invalid/upload/youtube/v3/videos?a=b", self.asset, "test-access")
        self.assertEqual(trap.calls, [])

    def test_missing_vault_session_makes_zero_network_calls(self) -> None:
        empty = self.tmp / "empty-vault"
        empty.mkdir()
        with _NetworkTrap() as trap:
            with self.assertRaises(_cli_main.UploadRefused) as caught:
                self._run(vault=empty)
        self.assertIn("offline_gate_closed", str(caught.exception))
        self.assertEqual(trap.calls, [])

    def test_expired_consent_makes_zero_network_calls(self) -> None:
        past = _dt.now(_tz.utc) - _td(days=2)
        self.owner.sign(_consent_document(
            not_before_utc=past.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires_at_utc=(past + _td(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        ))
        with _NetworkTrap() as trap:
            with self.assertRaises(_cli_main.UploadRefused):
                self._run()
        self.assertEqual(trap.calls, [])

    def test_engine_has_no_delete_or_wipe_path(self) -> None:
        source = Path(_cli_main.__file__).read_text(encoding="utf-8")
        engine = source[source.index("CH1 UPLOAD ENGINE"):]
        for forbidden in ("videos/delete", "unlink(", "shutil.rmtree", "os.remove", "os.rmdir"):
            self.assertNotIn(forbidden, engine, f"engine must not contain {forbidden}")


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Stay-awake and stock daemon.
#
# These never touch a real Windows power plan and never reach the network. The
# preview path is what CI sees; the apply path is driven with an injected runner
# so command construction is verified without changing any machine.
# ---------------------------------------------------------------------------
class StayAwakeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = os.environ.get("GITHUB_ACTIONS")

    def tearDown(self) -> None:
        if self._saved is None:
            os.environ.pop("GITHUB_ACTIONS", None)
        else:
            os.environ["GITHUB_ACTIONS"] = self._saved

    def test_preview_changes_nothing_by_default(self) -> None:
        report = _cli_main.apply_stay_awake()
        self.assertEqual(report["state"], "PREVIEW_ONLY_NOTHING_CHANGED")
        self.assertFalse(report["applied"])
        self.assertEqual(report["commands_executed"], 0)
        self.assertGreaterEqual(len(report["steps"]), 6)

    def test_never_weakens_security_surfaces(self) -> None:
        report = _cli_main.apply_stay_awake()
        self.assertFalse(report["screen_lock_disabled"])
        self.assertFalse(report["vault_guard_weakened"])
        self.assertFalse(report["consent_gate_weakened"])

    def test_plan_uses_stable_guids_not_localised_aliases(self) -> None:
        plan = _cli_main.build_stay_awake_plan()
        joined = " ".join(" ".join(step["command"]) for step in plan).lower()
        for alias in (" standby-timeout-dc", " monitor-timeout-dc", " hibernate-timeout-dc"):
            self.assertNotIn(alias, joined)
        self.assertIn("5ca83367-6e45-459f-a27b-476b1d01c936", joined)  # lid close
        self.assertIn("f15576e8-98b7-4186-b944-eafa664402d9", joined)  # away mode

    def test_apply_refuses_on_ci(self) -> None:
        os.environ["GITHUB_ACTIONS"] = "true"
        executed: list[object] = []

        def runner(*args, **kwargs):
            executed.append(args)
            raise AssertionError("power change attempted on CI")

        report = _cli_main.apply_stay_awake(apply=True, runner=runner)
        self.assertEqual(report["state"], "REFUSED_ON_CI_RUNNER")
        self.assertFalse(report["applied"])
        self.assertEqual(executed, [])

    def test_apply_runs_only_the_planned_commands(self) -> None:
        os.environ.pop("GITHUB_ACTIONS", None)
        seen: list[list[str]] = []

        class _Ok:
            returncode = 0

        def runner(command, **kwargs):
            seen.append(command)
            return _Ok()

        report = _cli_main.apply_stay_awake(apply=True, runner=runner)
        self.assertTrue(report["applied"], report)
        self.assertEqual(report["state"], "APPLIED")
        planned = [step["command"] for step in _cli_main.build_stay_awake_plan()]
        self.assertEqual(seen, planned)
        for command in seen:
            self.assertEqual(command[0], "powercfg")

    def test_failure_is_reported_not_hidden(self) -> None:
        os.environ.pop("GITHUB_ACTIONS", None)

        class _Fail:
            returncode = 1

        report = _cli_main.apply_stay_awake(apply=True, runner=lambda c, **k: _Fail())
        self.assertFalse(report["applied"])
        self.assertEqual(report["state"], "PARTIAL_OR_FAILED")
        self.assertTrue(report["failures"])


class StockDaemonTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.consents = self.tmp / "consents"
        self.consents.mkdir()
        self.owner = _SignedOwner(self.tmp / "owner")
        self._saved = {k: os.environ.get(k) for k in ("GITHUB_ACTIONS", "KHATTRI_ENGINE_ALLOW")}

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _tty(self):
        class _Tty:
            def isatty(self):
                return True

        original = _cli_main.sys.stdin
        _cli_main.sys.stdin = _Tty()
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"
        return original

    def test_refuses_without_the_owner_guard(self) -> None:
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ.pop("KHATTRI_ENGINE_ALLOW", None)
        with self.assertRaises(_cli_main.UploadRefused):
            _cli_main.run_stock_daemon(vault=self.tmp / "vault", consent_dir=self.consents)

    def test_skips_every_slot_without_consent_and_never_signs(self) -> None:
        original = self._tty()
        try:
            report = _cli_main.run_stock_daemon(
                vault=self.tmp / "vault", consent_dir=self.consents,
                owner_pubkey_path=self.owner.public_key,
            )
        finally:
            _cli_main.sys.stdin = original
        self.assertFalse(report["signed_anything"])
        self.assertFalse(report["delete_executed"])
        self.assertFalse(report["wipe_executed"])
        self.assertEqual(report["attempts"], 0)
        states = {row["state"] for row in report["receipts"]}
        self.assertEqual(states, {"SKIPPED_NO_CONSENT"})
        self.assertTrue(report["receipts_written"])

    def test_attempt_budget_is_bounded(self) -> None:
        original = self._tty()
        try:
            with self.assertRaises(_cli_main.UploadRefused):
                _cli_main.run_stock_daemon(vault=self.tmp / "vault", consent_dir=self.consents,
                                           max_attempts=999)
        finally:
            _cli_main.sys.stdin = original

    def test_writes_one_receipt_line_per_slot(self) -> None:
        original = self._tty()
        try:
            report = _cli_main.run_stock_daemon(
                vault=self.tmp / "vault", consent_dir=self.consents,
                owner_pubkey_path=self.owner.public_key, slots=["S04_NEW", "S05_NEW"],
            )
        finally:
            _cli_main.sys.stdin = original
        path = self.tmp / "vault" / "receipts" / _cli_main.STOCK_STATE_FILENAME
        self.assertTrue(path.is_file())
        lines = [line for line in path.read_text().splitlines() if line.strip()]
        self.assertEqual(len(lines), len(report["receipts"]))
        for line in lines:
            self.assertIn(json.loads(line)["slot_id"], {"S04_NEW", "S05_NEW"})

    def test_readiness_probe_makes_no_network_call(self) -> None:
        with _NetworkTrap() as trap:
            report = _cli_main.inspect_stock_readiness(
                owner_pubkey_path=self.owner.public_key, slots=["S04_NEW"],
            )
        self.assertEqual(trap.calls, [])
        self.assertFalse(report["network_call_executed"])
        self.assertEqual(report["total"], 1)
        self.assertFalse(report["slots"][0]["ready"])


# ---------------------------------------------------------------------------
# Strict daemon rules — one test per FILE 04 rule, all offline.
#
# The point of these tests is that a future reader can open FILE 04, find the
# rule this daemon refuses on, and see a test that proves the refusal still
# happens. No test touches the network, signs anything, or deletes anything.
# ---------------------------------------------------------------------------
class StrictDaemonRuleTests(unittest.TestCase):
    RULE_IDS = {"R-PAUSE", "R-AIRGAP", "R-ENGLISH", "R-PRIVACY", "R-CONSENT",
                "R-VAULT", "R-HASH", "R-TIME", "R-BUDGET", "R-NODELETE",
                "R-OWNER", "R-CI"}

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self._saved = {k: os.environ.get(k) for k in ("GITHUB_ACTIONS", "KHATTRI_ENGINE_ALLOW")}
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"

    def tearDown(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _audit(self, slot="S04_NEW", **overrides):
        arguments = dict(vault=self.vault, slot_id=slot, max_attempts=1)
        arguments.update(overrides)
        return _cli_main.audit_daemon_run(**arguments)

    def test_every_rule_is_named_and_bound_to_a_file_04_rule(self) -> None:
        self.assertEqual(set(_cli_main.DAEMON_RULES), self.RULE_IDS)
        for rule_id, text in _cli_main.DAEMON_RULES.items():
            with self.subTest(rule=rule_id):
                self.assertIn("RULE", text, "every rule must cite FILE 04")

    def test_r_ci_refuses_before_anything_else(self) -> None:
        os.environ["GITHUB_ACTIONS"] = "true"
        refusals = self._audit()
        self.assertEqual([r["rule"] for r in refusals], ["R-CI"])

    def test_r_owner_requires_explicit_acknowledgement(self) -> None:
        os.environ.pop("KHATTRI_ENGINE_ALLOW", None)
        self.assertEqual([r["rule"] for r in self._audit()], ["R-OWNER"])

    def test_r_pause_flag_stops_everything(self) -> None:
        (self.vault / _cli_main.PAUSE_FLAG_FILENAME).write_text("stop", encoding="utf-8")
        self.assertEqual([r["rule"] for r in self._audit()], ["R-PAUSE"])

    def test_ch1_stop_markers_at_checkout_or_vault_hold_before_schedule(self) -> None:
        checkout = self.tmp / "checkout"
        checkout.mkdir()
        markers = ("STOP", "PAUSE", "PAUSE.flag", "SECURITY-HALT", "SECURITY-HALT.flag",
                   "ROLLBACK-REQUESTED", "ROLLBACK-REQUESTED.flag", "UPDATE-HEALTH-REQUIRED.json",
                   "RESTART-FOR-UPDATE.flag")
        with mock.patch.object(_cli_main, "_read_daemon_schedule", side_effect=AssertionError("stop before schedule")):
            for folder in (checkout, self.vault):
                for name in markers:
                    with self.subTest(folder=folder.name, marker=name):
                        marker = folder / name
                        marker.write_bytes(b"synthetic hard stop; do not age out")
                        try:
                            self.assertEqual([row["rule"] for row in self._audit(root=checkout)], ["R-PAUSE"])
                            self.assertEqual(marker.read_bytes(), b"synthetic hard stop; do not age out")
                        finally:
                            marker.unlink()  # Fixture only.

    def test_r_budget_is_hard_capped(self) -> None:
        self.assertIn("R-BUDGET",
                      [r["rule"] for r in self._audit(max_attempts=99)])
        self.assertNotIn("R-BUDGET",
                         [r["rule"] for r in self._audit(max_attempts=1)])

    def test_r_airgap_rejects_a_slot_outside_ch1(self) -> None:
        refusals = self._audit(slot="S99_FAKE")
        self.assertEqual(refusals[0]["rule"], "R-AIRGAP")

    def test_r_vault_never_accepts_a_synced_or_in_repo_folder(self) -> None:
        inside = _cli_main.ROOT / ".strict-daemon-test-vault"
        try:
            inside.mkdir(exist_ok=True)
            rules = [r["rule"] for r in self._audit(vault=inside)]
            self.assertIn("R-VAULT", rules)
        finally:
            shutil.rmtree(inside, ignore_errors=True)

    def test_r_time_is_bound_to_the_pinned_slot_and_same_day_cutoff(self) -> None:
        zone_ist = _tz(_td(hours=5, minutes=30))
        opens = "slot_window_not_open:2026-11-27T15:00:00Z"
        closed = "slot_window_closed:2026-11-27T16:30:00Z"
        cases = (
            (_dt(2026, 11, 27, 14, 59, 59, tzinfo=_tz.utc), opens),
            (_dt(2026, 11, 27, 15, tzinfo=_tz.utc), None),
            (_dt(2026, 11, 27, 20, 30, tzinfo=zone_ist), None),
            (_dt(2026, 11, 27, 16, 29, 59, 999999, tzinfo=_tz.utc), None),
            (_dt(2026, 11, 27, 16, 30, tzinfo=_tz.utc), closed),
            (_dt(2026, 11, 28, 20, 30, tzinfo=zone_ist), closed),
            (_dt(2027, 1, 1, tzinfo=_tz.utc), closed),
            (_dt(2026, 11, 27, 15), "slot_clock_requires_explicit_offset"),
        )
        for current, reason in cases:
            with self.subTest(current=current), _NetworkTrap() as trap:
                time_failures = [r["detail"] for r in self._audit(now=current) if r["rule"] == "R-TIME"]
                self.assertEqual(time_failures, [reason] if reason else [])
                self.assertEqual(trap.calls, [])

    def test_r_time_refuses_missing_or_conflicting_calendar_evidence(self) -> None:
        root = self.tmp / "repo"
        schedule_path = root / _cli_main.CH1_LAUNCH_SCHEDULE_REL
        schedule_path.parent.mkdir(parents=True)
        fixed = json.loads((ROOT / _cli_main.CH1_LAUNCH_SCHEDULE_REL).read_bytes())
        cases = (
            ("slots", "publish_date_utc", None),
            ("slots", "publish_date_utc", "2026-02-30"),
            ("slots", "publish_date_utc", "20261127"),
            ("slots", "publish_date_utc", "2026-11-28"),
            ("slots", "day_offset", True),
            ("slots", "publish_time_utc", "24:00"),
            ("slots", "publish_time_ist", "20:31"),
            ("slots", "publish_time_utc", "23:30"),  # would roll over in IST
            ("schedule_anchor", "anchor_utc_date", None),
            ("schedule_anchor", "anchor_utc_date", "2026-11-20"),
            ("schedule_policy", "prime_time_utc", "00:00-23:59"),
            ("schedule_policy", "prime_time_ist", "00:00-23:59"),
            ("schedule_policy", "timezone_display", "UTC"),
        )
        for section, key, value in cases:
            with self.subTest(section=section, key=key, value=value):
                doc = copy.deepcopy(fixed)
                row = (next(s for s in doc[section] if s["slot_id"] == "S04_NEW")
                       if section == "slots" else doc[section])
                if value is None:
                    row.pop(key)
                else:
                    row[key] = value
                if value == "23:30":
                    row["publish_time_ist"] = "05:00"
                raw = json.dumps(doc).encode("utf-8")
                schedule_path.write_bytes(raw)
                with _NetworkTrap() as trap:
                    failures = self._audit(root=root, now=_dt(2026, 11, 27, 15, tzinfo=_tz.utc))
                self.assertEqual([r["rule"] for r in failures], ["R-TIME"])
                self.assertEqual(failures[0]["detail"], "slot_publish_moment_unresolvable")
                self.assertEqual(trap.calls, [])
                self.assertEqual(schedule_path.read_bytes(), raw)

    def test_duplicate_slot_rows_never_select_the_first_date(self) -> None:
        root = self.tmp / "repo"
        schedule_path = root / _cli_main.CH1_LAUNCH_SCHEDULE_REL
        schedule_path.parent.mkdir(parents=True)
        doc = json.loads((ROOT / _cli_main.CH1_LAUNCH_SCHEDULE_REL).read_bytes())
        slot = next(s for s in doc["slots"] if s["slot_id"] == "S04_NEW")
        doc["slots"].append({**slot, "publish_date_utc": "2026-11-28"})
        schedule_path.write_text(json.dumps(doc), encoding="utf-8")
        rows = self._audit(root=root, now=_dt(2026, 11, 27, 15, tzinfo=_tz.utc))
        self.assertEqual([(r["rule"], r["detail"]) for r in rows], [("R-TIME", "slot_schedule_ambiguous")])

    def test_ambiguous_schedule_bytes_are_not_last_value_wins(self) -> None:
        root = self.tmp / "repo"
        schedule_path = root / _cli_main.CH1_LAUNCH_SCHEDULE_REL
        schedule_path.parent.mkdir(parents=True)
        pinned = (ROOT / _cli_main.CH1_LAUNCH_SCHEDULE_REL).read_bytes()
        field = b'"publish_date_utc": "2026-11-27"'
        self.assertEqual(pinned.count(field), 1)
        for replacement in (br'"publish_date_utc": "2026-11-28", "publish\u005fdate_utc": "2026-11-27"',
                            b'"publish_date_utc": NaN'):
            with self.subTest(replacement=replacement):
                raw = pinned.replace(field, replacement)
                schedule_path.write_bytes(raw)
                rows = self._audit(root=root, now=_dt(2026, 11, 27, 15, tzinfo=_tz.utc))
                self.assertEqual([(r["rule"], r["detail"]) for r in rows],
                                 [("R-CONSENT", "launch_schedule_unreadable")])
                self.assertEqual(schedule_path.read_bytes(), raw)

    def test_english_and_privacy_rules_read_the_real_schedule(self) -> None:
        schedule = json.loads((_cli_main.ROOT / _cli_main.CH1_LAUNCH_SCHEDULE_REL).read_text())
        slot = next(s for s in schedule["slots"] if s["slot_id"] == "S04_NEW")
        self.assertEqual(slot["language"], "en-US")
        self.assertIs(slot["dubbing"], False)
        guard = schedule["lifetime_guardrails"]
        self.assertIs(guard["delete_existing_videos_allowed"], False)
        self.assertIs(guard["unlist_only_policy"], True)

    def test_rules_make_no_network_calls(self) -> None:
        with _NetworkTrap() as trap:
            self._audit(now=_dt(2027, 1, 1, tzinfo=_tz.utc))
        self.assertEqual(trap.calls, [])


class StrictDaemonRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self.dispatch_pin = None
        self.consents = self.tmp / "consents"
        self.consents.mkdir()
        self.owner = _SignedOwner(self.tmp / "owner")
        self._saved = {k: os.environ.get(k) for k in ("GITHUB_ACTIONS", "KHATTRI_ENGINE_ALLOW")}
        os.environ.pop("GITHUB_ACTIONS", None)
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"
        self._stdin = _cli_main.sys.stdin

        class _Tty:
            def isatty(self):
                return True

        _cli_main.sys.stdin = _Tty()

    def tearDown(self) -> None:
        _cli_main.sys.stdin = self._stdin
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._tmp.cleanup()

    def _run(self, **overrides):
        arguments = dict(vault=self.vault, consent_dir=self.consents,
                         owner_pubkey_path=self.owner.public_key,
                         slots=["S04_NEW"], max_attempts=1,
                         clock=lambda: _dt(2026, 11, 27, 15, tzinfo=_tz.utc))
        arguments.update(overrides)
        return _cli_main.run_strict_daemon(**arguments)

    def test_expired_slot_does_not_hold_the_next_pinned_date(self) -> None:
        with mock.patch.object(_cli_main, "run_ch1_upload") as upload, _NetworkTrap() as trap:
            report = self._run(slots=["S04_NEW", "S05_NEW"],
                               clock=lambda: _dt(2026, 11, 29, 15, tzinfo=_tz.utc))
        self.assertEqual([(r["slot_id"], r["state"]) for r in report["receipts"]],
                         [("S04_NEW", "REFUSED"), ("S05_NEW", "AWAITING_MASTER_FILE")])
        self.assertEqual([(r["rule"], r["detail"]) for r in report["receipts"][0]["refusals"]],
                         [("R-TIME", "slot_window_closed:2026-11-27T16:30:00Z")])
        self.assertEqual(report["attempts"], 0)
        self.assertEqual(report["uploaded"], 0)
        upload.assert_not_called()
        self.assertEqual(trap.calls, [])

    def test_expiring_during_preflight_cannot_dispatch_from_a_stale_clock(self) -> None:
        for suffix in ("json", "sig"):
            (self.consents / f"S04_NEW.consent.{suffix}").write_bytes(b"test fixture, never used as proof")
        clock = mock.Mock(side_effect=[
            _dt(2026, 11, 27, 16, 29, 59, tzinfo=_tz.utc),
            _dt(2026, 11, 27, 16, 30, tzinfo=_tz.utc),
        ])
        with (mock.patch.object(_cli_main, "_audit_asset_hashes", return_value=[]) as hashes,
              mock.patch.object(_cli_main, "run_ch1_upload") as upload, _NetworkTrap() as trap):
            report = self._run(masters={"S04_NEW": (self.tmp / "v.mp4", self.tmp / "t.png")}, clock=clock)
        hashes.assert_called_once()
        upload.assert_not_called()
        self.assertEqual(report["attempts"], 0)
        self.assertEqual([(r["rule"], r["detail"]) for r in report["receipts"][0]["refusals"]],
                         [("R-TIME", "slot_window_closed:2026-11-27T16:30:00Z")])
        self.assertEqual(trap.calls, [])

    def test_cutoff_after_token_readback_holds_before_first_provider_write(self) -> None:
        masters = self._dispatch_fixture()
        clock = mock.Mock(return_value=_dt(2026, 11, 27, 16, 29, 59, tzinfo=_tz.utc))

        def cross_cutoff(*_args):
            clock.return_value = _dt(2026, 11, 27, 16, 30, tzinfo=_tz.utc)

        with self._stub_dispatch(mock.Mock()) as (readback, first_write):
            readback.side_effect = cross_cutoff
            report = self._run(masters=masters, clock=clock)
        readback.assert_called_once_with("fixture", CHANNEL_ID)
        first_write.assert_not_called()
        self.assertEqual(report["uploaded"], 0)
        row = report["receipts"][0]
        self.assertEqual(row["state"], "UPLOAD_REFUSED")
        self.assertEqual(row["reason"], "pre_write_refused:R-TIME:slot_window_closed:2026-11-27T16:30:00Z")
        self.assertFalse(list(self.vault.iterdir()))

    def test_pause_during_preflight_prevents_handoff_even_in_the_window(self) -> None:
        for suffix in ("json", "sig"):
            (self.consents / f"S04_NEW.consent.{suffix}").write_bytes(b"test fixture, never used as proof")

        def pause_during_hash(*_args):
            (self.vault / _cli_main.PAUSE_FLAG_FILENAME).write_text("stop", encoding="utf-8")
            return []

        with (mock.patch.object(_cli_main, "_audit_asset_hashes", side_effect=pause_during_hash),
              mock.patch.object(_cli_main, "run_ch1_upload") as upload, _NetworkTrap() as trap):
            report = self._run(masters={"S04_NEW": (self.tmp / "v.mp4", self.tmp / "t.png")})
        self.assertEqual(report["attempts"], 0)
        self.assertEqual([r["rule"] for r in report["receipts"][0]["refusals"]], ["R-PAUSE"])
        upload.assert_not_called()
        self.assertEqual(trap.calls, [])

    def test_slot_without_a_master_file_is_never_uploaded(self) -> None:
        report = self._run()
        self.assertEqual(report["uploaded"], 0)
        self.assertEqual(report["receipts"][0]["state"], "AWAITING_MASTER_FILE")
        self.assertFalse(report["signed_anything"])

    def test_slot_without_owner_consent_is_not_uploaded(self) -> None:
        asset = self.tmp / "v.mp4"
        asset.write_bytes(b"bytes")
        thumb = self.tmp / "t.png"
        thumb.write_bytes(b"bytes")
        report = self._run(masters={"S04_NEW": (asset, thumb)})
        self.assertEqual(report["uploaded"], 0)
        self.assertEqual(report["receipts"][0]["state"], "AWAITING_OWNER_CONSENT")

    def test_pause_flag_stops_the_run_and_is_reported(self) -> None:
        (self.vault / _cli_main.PAUSE_FLAG_FILENAME).write_text("stop", encoding="utf-8")
        report = self._run()
        self.assertEqual(report["uploaded"], 0)
        self.assertEqual(report["receipts"][0]["state"], "REFUSED")
        self.assertEqual(report["receipts"][0]["refusals"][0]["rule"], "R-PAUSE")

    def test_already_uploaded_slot_is_never_repeated(self) -> None:
        ledger = self.vault / _cli_main.STOCK_LEDGER_FILENAME
        ledger.write_text(json.dumps({"schema": "khattri-ch1-stock-ledger-v1", "uploads": {
            "S04_NEW": {"video_id": "legacyVID01", "recorded_at_utc": "2026-11-27T15:00:00Z"},
        }}), encoding="utf-8")
        with _NetworkTrap() as trap:
            report = self._run()
        self.assertEqual(report["receipts"][0]["state"], "ALREADY_UPLOADED")
        self.assertEqual(report["receipts"][0]["video_id"], "legacyVID01")
        self.assertEqual(report["uploaded"], 0)
        self.assertEqual(trap.calls, [])

    def test_ledger_survives_a_corrupt_file_without_crashing(self) -> None:
        (self.vault / _cli_main.STOCK_LEDGER_FILENAME).write_text("{not json", encoding="utf-8")
        ledger = _cli_main.read_daemon_ledger(self.vault)
        self.assertEqual(ledger["uploads"], {})
        self.assertTrue(ledger.get("unreadable"))

    def _dispatch_fixture(self):
        for suffix in ("json", "sig"):
            (self.consents / f"S04_NEW.consent.{suffix}").write_bytes(b"test fixture, never used as proof")
        asset, thumbnail = self.tmp / "video.mp4", self.tmp / "thumbnail.png"
        asset.write_bytes(b"fixture video")
        thumbnail.write_bytes(b"fixture thumbnail")
        return {"S04_NEW": (asset, thumbnail)}

    def _bind_fixture(self):
        if self.dispatch_pin is None:
            self.dispatch_pin = bind_dispatch_fixture(self.vault, self.tmp.resolve() / "kit/runtime")

    @contextlib.contextmanager
    def _stub_dispatch(self, stream, **consent_times):
        self._bind_fixture()
        preflight = _authorized_dispatch_fixture(**consent_times)
        with (mock.patch.object(_cli_main, "_audit_asset_hashes", return_value=[]),
              mock.patch.object(_cli_main, "build_upload_execution_gate", return_value=preflight),
              mock.patch.object(_cli_main, "load_oauth_session", return_value={}),
              mock.patch.object(_cli_main, "exchange_refresh_token", return_value={"access_token": "fixture"}),
              mock.patch.object(_cli_main, "_verify_oauth_channel") as binding,
              mock.patch.object(_cli_main, "_start_resumable_session", return_value="fixture only") as start,
              mock.patch.object(_cli_main, "_stream_video", side_effect=stream),
              mock.patch.object(_cli_main, "_set_thumbnail", return_value=True),
              _NetworkTrap() as trap):
            yield binding, start
        self.assertEqual(trap.calls, [])

    def _manual_upload(self, masters, *, clock=None, **overrides):
        self._bind_fixture()
        asset, thumbnail = masters[UPLOAD_SLOT]
        args = {
            "slot_id": UPLOAD_SLOT, "asset_path": asset, "thumbnail_path": thumbnail,
            "vault": self.vault, "consent_path": self.consents / f"{UPLOAD_SLOT}.consent.json",
            "consent_signature_path": self.consents / f"{UPLOAD_SLOT}.consent.sig",
            "owner_pubkey_path": self.owner.public_key,
        }
        args.update(overrides)
        with mock.patch.object(_cli_main, "_dispatch_now", side_effect=clock,
                               return_value=_dt(2026, 11, 27, 15, tzinfo=_tz.utc)):
            return _cli_main.execute_ch1_upload(**args)

    def assert_unverified_provider_result_requires_reconciliation(self, response):
        masters = self._dispatch_fixture()
        with (self._stub_dispatch(lambda *_: response) as (_, start),
              mock.patch.object(_cli_main, "_set_thumbnail") as thumbnail):
            with self.assertRaises(_cli_main.UploadReconciliationRequired):
                self._manual_upload(masters)
            start.assert_called_once()
            thumbnail.assert_not_called()
        intent = self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.intent.json"
        saved = intent.read_bytes()
        self.assertFalse((self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.result.json").exists())
        with self._stub_dispatch(mock.Mock()) as (_, retry_start):
            with self.assertRaises(_cli_main.UploadRefused):
                self._manual_upload(masters)
            retry_start.assert_not_called()
        self.assertEqual(intent.read_bytes(), saved)

    def test_provider_missing_privacy_requires_reconciliation(self):
        self.assert_unverified_provider_result_requires_reconciliation({"video_id":"fixtureVID1", "status":{}})

    def test_provider_absent_status_requires_reconciliation(self):
        self.assert_unverified_provider_result_requires_reconciliation({"video_id":"fixtureVID1"})

    def test_provider_nonprivate_status_requires_reconciliation(self):
        self.assert_unverified_provider_result_requires_reconciliation({"video_id":"fixtureVID1", "status":{"privacyStatus":"unlisted"}})

    def test_provider_nonobject_result_requires_reconciliation(self):
        self.assert_unverified_provider_result_requires_reconciliation([])

    def test_manual_route_cannot_repeat_a_scheduled_success(self) -> None:
        masters = self._dispatch_fixture()
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            successful = self._run(masters=masters)
            with self.assertRaisesRegex(_cli_main.UploadRefused, "ALREADY_UPLOADED"):
                self._manual_upload(masters)
        self.assertEqual(successful["uploaded"], 1)
        binding.assert_called_once()
        start.assert_called_once()

    def test_signed_manual_completion_is_seen_by_daemon_before_vault_access(self) -> None:
        masters = self._dispatch_fixture()
        asset, thumb = masters[UPLOAD_SLOT]
        root = self.tmp / "synthetic-root"
        path = root / gate.SCHEDULE_REL
        path.parent.mkdir(parents=True)
        schedule = _cli_main._read_daemon_schedule(ROOT)
        row = next(slot for slot in schedule["slots"] if slot["slot_id"] == UPLOAD_SLOT)
        row["sha256"] = hashlib.sha256(asset.read_bytes()).hexdigest()
        row["v3_thumbnail"]["sha256"] = hashlib.sha256(thumb.read_bytes()).hexdigest()
        path.write_text(json.dumps(schedule), encoding="utf-8")
        self.owner.sign(_consent_document(
            not_before_utc="2026-11-27T14:00:00Z", expires_at_utc="2026-11-27T16:30:00Z",
            per_slot_sha256={UPLOAD_SLOT: row["sha256"]},
            per_slot_thumbnail_sha256={UPLOAD_SLOT: row["v3_thumbnail"]["sha256"]},
        ))
        consent, signature = [self.consents / f"{UPLOAD_SLOT}.consent.{ext}" for ext in ("json", "sig")]
        consent.write_bytes(self.owner.consent.read_bytes())
        signature.write_bytes(self.owner.signature.read_bytes())
        _write_session(self.vault)
        intent, result = [self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.{tag}.json" for tag in ("intent", "result")]
        upload_location = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=fixture"
        calls = []

        @contextlib.contextmanager
        def fake_provider(request, **_kwargs):
            url = request.full_url
            calls.append(request.method)
            response = mock.Mock(status=200, headers={})
            if url == _cli_main.YOUTUBE_TOKEN_URL:
                payload = {"access_token": "fixture", "scope": f"{PRIVATE} {READONLY}"}
            elif url == _cli_main.YOUTUBE_CHANNEL_READBACK_URL:
                self.assertFalse(intent.exists())
                payload = {"items": [{"id": CHANNEL_ID}]}
            elif url == _cli_main.YOUTUBE_UPLOAD_URL:
                claimed = json.loads(intent.read_bytes())
                self.assertEqual(claimed["asset_sha256"], row["sha256"])
                self.assertEqual(claimed["thumbnail_sha256"], row["v3_thumbnail"]["sha256"])
                self.assertEqual(json.loads(request.data)["status"]["privacyStatus"], "private")
                response.headers["Location"] = upload_location
                payload = {}
            elif url == upload_location:
                self.assertEqual(request.data.read(), asset.read_bytes())
                payload = {"id": "fixtureVID1", "status": {"privacyStatus": "private"}}
            elif url.startswith(_cli_main.YOUTUBE_THUMBNAIL_URL + "?"):
                self.assertEqual(json.loads(result.read_bytes())["intent_sha256"], hashlib.sha256(intent.read_bytes()).hexdigest())
                raise _cli_main.HTTPException("synthetic thumbnail response loss")
            else:
                self.fail("unexpected synthetic provider request")
            response.read.return_value = json.dumps(payload).encode()
            yield response

        now = _dt(2026, 11, 27, 15, tzinfo=_tz.utc)
        verify = gate.verify_publish_consent
        with (mock.patch.object(gate, "TRUSTED_OWNER_ED25519_SPKI", self.owner.public_der()),
              mock.patch.object(gate, "verify_publish_consent", side_effect=lambda *a, **kw: verify(*a, **kw, now=now)),
              mock.patch.object(_cli_main, "_youtube_open", side_effect=fake_provider)):
            first = self._manual_upload(masters, root=root)
        self.assertEqual(calls, ["POST", "GET", "POST", "PUT", "POST"])
        self.assertEqual(first["state"], "UPLOADED")
        self.assertIs(first["thumbnail_set"], False)
        saved = (intent.read_bytes(), result.read_bytes())
        with mock.patch.object(_cli_main, "load_oauth_session") as vault, _NetworkTrap() as trap:
            replay = self._run(root=root, masters=masters)
            with self.assertRaisesRegex(_cli_main.UploadRefused, "ALREADY_UPLOADED"):
                self._manual_upload(masters, root=root)
        vault.assert_not_called()
        self.assertEqual(trap.calls, [])
        self.assertEqual(replay["attempts"], 0)
        self.assertEqual(replay["receipts"][0]["video_id"], "fixtureVID1")
        self.assertEqual(replay["receipts"][0]["state"], "ALREADY_UPLOADED")
        self.assertEqual((intent.read_bytes(), result.read_bytes()), saved)

    def test_manual_response_loss_holds_the_scheduled_route(self) -> None:
        masters = self._dispatch_fixture()

        def lost(*_args):
            raise _cli_main.UploadRefused("fixture_provider_response_lost")

        with self._stub_dispatch(lost) as (binding, start):
            with self.assertRaises(_cli_main.UploadRefused):
                self._manual_upload(masters)
            replay = self._run(masters=masters)
        self.assertEqual(replay["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(replay["attempts"], 0)
        binding.assert_called_once()
        start.assert_called_once()

    def test_direct_cli_distinguishes_an_uncertain_handoff_from_no_attempt(self) -> None:
        masters = self._dispatch_fixture()
        asset, thumb = masters[UPLOAD_SLOT]
        args = ["ch1-upload", "--slot", UPLOAD_SLOT, "--asset", str(asset), "--thumbnail", str(thumb),
                "--vault", str(self.vault), "--consent-file", str(self.consents / f"{UPLOAD_SLOT}.consent.json"),
                "--consent-signature", str(self.consents / f"{UPLOAD_SLOT}.consent.sig")]
        with (self._stub_dispatch(mock.Mock()) as (binding, start),
              mock.patch.object(_cli_main, "_dispatch_now", return_value=_dt(2026, 11, 27, 15, tzinfo=_tz.utc))):
            start.side_effect = _cli_main.HTTPException("synthetic handoff loss")
            for _ in range(2):
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    self.assertEqual(_cli_main.cli(args), 4)
                row = json.loads(stdout.getvalue())
                self.assertEqual(row["state"], "AWAITING_PROVIDER_RECONCILIATION")
                self.assertIsNone(row["upload_executed"])
        start.assert_called_once()
        binding.assert_called_once()

    def test_manual_route_rechecks_pause_after_account_readback(self) -> None:
        masters = self._dispatch_fixture()

        def pause(*_args):
            (self.vault / _cli_main.PAUSE_FLAG_FILENAME).touch()

        with (self._stub_dispatch(mock.Mock()) as (binding, start),
              self.assertRaisesRegex(_cli_main.UploadRefused, "pre_write_refused:R-PAUSE")):
            binding.side_effect = pause
            self._manual_upload(masters)
        start.assert_not_called()
        self.assertFalse(list(self.vault.glob("ch1-dispatch-*.intent.json")))

    def test_window_is_checked_after_the_final_claim_readback(self) -> None:
        masters = self._dispatch_fixture()
        start_time = _dt(2026, 11, 27, 16, 29, 59, tzinfo=_tz.utc)
        clock = mock.Mock(return_value=start_time)
        read = _cli_main._read_daemon_record

        def boundary(path):
            saved = read(path)
            if path.name.endswith(".intent.json") and saved is not None:
                clock.return_value = start_time + _td(seconds=1)
            return saved

        with (self._stub_dispatch(mock.Mock()) as (_, start),
              mock.patch.object(_cli_main, "_read_daemon_record", side_effect=boundary),
              self.assertRaises(_cli_main.UploadReconciliationRequired)):
            self._manual_upload(masters, clock=clock)
        start.assert_not_called()
        self.assertTrue((self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.intent.json").is_file())
        self.assertFalse((self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.result.json").exists())

    def test_pause_during_claim_readback_is_checked_before_handoff(self) -> None:
        masters = self._dispatch_fixture()
        read = _cli_main._read_daemon_record

        def read_then_pause(path):
            saved = read(path)
            if path.name.endswith(".intent.json") and saved is not None:
                (self.vault / _cli_main.PAUSE_FLAG_FILENAME).touch()
            return saved

        with (self._stub_dispatch(mock.Mock(return_value={"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}})) as (_, start),
              mock.patch.object(_cli_main, "_read_daemon_record", side_effect=read_then_pause),
              self.assertRaises(_cli_main.UploadReconciliationRequired)):
            self._manual_upload(masters)
        start.assert_not_called()
        self.assertTrue((self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.intent.json").is_file())
        self.assertFalse((self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.result.json").exists())

    def test_manual_route_never_treats_damaged_legacy_history_as_empty(self) -> None:
        masters = self._dispatch_fixture()
        old = self.vault / _cli_main.STOCK_LEDGER_FILENAME
        raw = b'{"uploads":'
        old.write_bytes(raw)
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            with self.assertRaisesRegex(_cli_main.UploadRefused, "UPLOAD_HISTORY_UNVERIFIED"):
                self._manual_upload(masters)
        binding.assert_not_called()
        start.assert_not_called()
        self.assertEqual(old.read_bytes(), raw)
        self.assertFalse(list(self.vault.glob("ch1-dispatch-*.intent.json")))

    def test_manual_and_scheduled_overlap_send_at_most_once(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        masters = self._dispatch_fixture()
        both_ready = Barrier(2, timeout=8)
        def manual():
            try:
                return self._manual_upload(masters)["ok"] is True
            except _cli_main.UploadRefused:
                return False

        with (self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start),
              mock.patch.object(_cli_main, "_write_dispatch_record", wraps=_cli_main._write_dispatch_record) as writes,
              ThreadPoolExecutor(2) as pool):
            binding.side_effect = lambda *_: both_ready.wait()
            from_manual = pool.submit(manual)
            from_schedule = pool.submit(self._run, masters=masters)
            self.assertEqual(from_manual.result(timeout=12) + from_schedule.result(timeout=12)["uploaded"], 1)
        start.assert_called_once()
        self.assertEqual(binding.call_count, 2)
        intents = [call.args[0] for call in writes.call_args_list if call.args[0].name.endswith(".intent.json")]
        self.assertEqual(intents, [self.vault / f"ch1-dispatch-{UPLOAD_SLOT}.intent.json"])

    def test_response_loss_does_not_dispatch_twice_after_restart(self) -> None:
        masters = self._dispatch_fixture()
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        seen_before_transfer = []

        def lose_response(*_args):
            seen_before_transfer.append(intent.read_bytes() if intent.is_file() else None)
            raise _cli_main.UploadRefused("fixture_response_lost")

        with self._stub_dispatch(lose_response) as (binding, start):
            first = self._run(masters=masters)
            replay = self._run(masters=masters)
        start.assert_called_once()
        binding.assert_called_once()
        self.assertEqual(first["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(replay["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(replay["attempts"], 0)
        self.assertEqual(first["uploaded"] + replay["uploaded"], 0)
        self.assertEqual(seen_before_transfer, [intent.read_bytes()])
        payload = json.loads(intent.read_bytes())
        self.assertEqual((payload["slot_id"], payload["channel_id"], payload["asset_sha256"]),
                         (UPLOAD_SLOT, CHANNEL_ID, _slot()["sha256"]))
        self.assertNotIn(b"access_token", intent.read_bytes())
        self.assertFalse((self.vault / "ch1-dispatch-S04_NEW.result.json").exists())

    def test_concurrent_strict_runners_cannot_both_create_the_claim(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier

        masters = self._dispatch_fixture()
        wait_for_other_writer = Barrier(2, timeout=10)
        with (self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start),
              ThreadPoolExecutor(max_workers=2) as workers):
            binding.side_effect = lambda *_: wait_for_other_writer.wait()
            runs = [workers.submit(self._run, masters=masters) for _ in range(2)]
            reports = [run.result(timeout=15) for run in runs]
        start.assert_called_once()
        self.assertEqual(sum(report["uploaded"] for report in reports), 1)
        refused, = [report["receipts"][0]["state"] for report in reports if report["uploaded"] == 0]
        self.assertIn(refused, {"UPLOAD_REFUSED", "AWAITING_PROVIDER_RECONCILIATION"})
        self.assertEqual(self._run(masters=masters)["receipts"][0]["state"], "ALREADY_UPLOADED")

    def test_refusal_before_claim_allows_a_later_verified_preflight(self) -> None:
        masters = self._dispatch_fixture()
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            binding.side_effect = _cli_main.UploadRefused("fixture_account_readback_failed")
            refused = self._run(masters=masters)
            start.assert_not_called()
            self.assertFalse(intent.exists())
            binding.side_effect = None
            recovered = self._run(masters=masters)
        start.assert_called_once()
        self.assertEqual(refused["receipts"][0]["state"], "UPLOAD_REFUSED")
        self.assertEqual(recovered["receipts"][0]["state"], "UPLOADED")

    def test_claim_flush_failure_preserves_evidence_and_refuses_before_first_write(self) -> None:
        masters = self._dispatch_fixture()
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            with mock.patch.object(_cli_main.os, "fsync", side_effect=OSError("fixture storage error")):
                first = self._run(masters=masters)
            saved = intent.read_bytes()
            replay = self._run(masters=masters)
        start.assert_not_called()
        binding.assert_called_once()
        self.assertEqual(first["receipts"][0]["reason"], "dispatch_claim_not_verified")
        self.assertEqual(replay["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(intent.read_bytes(), saved)

    def test_expired_or_unreadable_consent_does_not_reach_account_readback(self) -> None:
        masters = self._dispatch_fixture()
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        for expiry in ("2026-11-27T15:00:00Z", "2026-11-27T16:30:00", None):
            with self.subTest(expiry=expiry), self._stub_dispatch(mock.Mock(), expires_at_utc=expiry) as (binding, start):
                report = self._run(masters=masters)
                binding.assert_not_called()
                start.assert_not_called()
                self.assertFalse(intent.exists())
                self.assertEqual(report["receipts"][0]["reason"], "pre_write_refused:R-CONSENT:consent_deadline_unverified_or_expired")

    def test_consent_clock_is_rechecked_after_account_readback(self) -> None:
        masters = self._dispatch_fixture()
        for readback_time, expected in (
            (_dt(2026, 11, 27, 15, 5, 1, tzinfo=_tz.utc), "consent_deadline_unverified_or_expired"),
            (_dt(2026, 11, 27, 15, 4, 59, tzinfo=_tz.utc), "consent_start_unverified_or_not_effective"),
        ):
            clock = mock.Mock(return_value=_dt(2026, 11, 27, 15, 5, tzinfo=_tz.utc))

            def change_clock(*_args):
                clock.return_value = readback_time

            with (self.subTest(expected=expected),
                  self._stub_dispatch(mock.Mock(), not_before_utc="2026-11-27T15:05:00Z",
                                      expires_at_utc="2026-11-27T15:05:01Z") as (binding, start)):
                binding.side_effect = change_clock
                with self.assertRaisesRegex(_cli_main.UploadRefused, expected):
                    self._manual_upload(masters, clock=clock)
            binding.assert_called_once()
            start.assert_not_called()
            self.assertFalse(list(self.vault.iterdir()))

    def test_consent_expiring_during_claim_flush_prevents_first_write(self) -> None:
        masters = self._dispatch_fixture()
        before_expiry = _dt(2026, 11, 27, 15, 0, 0, tzinfo=_tz.utc)
        at_expiry = _dt(2026, 11, 27, 15, 0, 1, tzinfo=_tz.utc)
        clock = mock.Mock(return_value=before_expiry)
        write = _cli_main._write_dispatch_record

        def expire_after_flush(path, document):
            digest = write(path, document)
            clock.return_value = at_expiry
            return digest

        with (self._stub_dispatch(mock.Mock(), expires_at_utc="2026-11-27T15:00:01Z") as (binding, start),
              mock.patch.object(_cli_main, "_write_dispatch_record", side_effect=expire_after_flush)):
            report = self._run(masters=masters, clock=clock)
        binding.assert_called_once()
        start.assert_not_called()
        self.assertEqual(report["uploaded"], 0)
        self.assertEqual(report["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertFalse((self.vault / "ch1-dispatch-S04_NEW.result.json").exists())

    def test_partial_claim_does_not_hide_behind_an_old_legacy_success(self) -> None:
        masters = self._dispatch_fixture()
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        ledger = self.vault / _cli_main.STOCK_LEDGER_FILENAME
        raw = b'{"schema":"khattri-ch1-dispatch-intent-v1","slot_id":'
        intent.write_bytes(raw)
        legacy = json.dumps({"schema": "khattri-ch1-stock-ledger-v1", "uploads": {
            "S04_NEW": {"video_id": "legacyVID01", "recorded_at_utc": "2026-11-27T15:00:00Z"},
        }}).encode()
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            torn = self._run(masters=masters)
            ledger.write_bytes(legacy)
            conflict = self._run(masters=masters)
        self.assertEqual([r["receipts"][0]["state"] for r in (torn, conflict)], ["AWAITING_PROVIDER_RECONCILIATION"] * 2)
        self.assertEqual(intent.read_bytes(), raw)
        self.assertEqual(ledger.read_bytes(), legacy)
        binding.assert_not_called()
        start.assert_not_called()

    def test_cutoff_at_claim_flush_prevents_first_write(self) -> None:
        masters = self._dispatch_fixture()
        open_time = _dt(2026, 11, 27, 16, 29, 59, tzinfo=_tz.utc)
        close_time = _dt(2026, 11, 27, 16, 30, tzinfo=_tz.utc)
        clock = mock.Mock(return_value=open_time)
        write = _cli_main._write_dispatch_record

        def reach_cutoff_after_flush(path, document):
            digest = write(path, document)
            clock.return_value = close_time
            return digest

        with (self._stub_dispatch(mock.Mock()) as (binding, start),
              mock.patch.object(_cli_main, "_write_dispatch_record", side_effect=reach_cutoff_after_flush)):
            refused = self._run(masters=masters, clock=clock)
        binding.assert_called_once()
        start.assert_not_called()
        self.assertEqual(refused["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(refused["uploaded"], 0)
        self.assertFalse((self.vault / "ch1-dispatch-S04_NEW.result.json").exists())

    def test_global_stop_after_storage_still_prevents_first_write(self) -> None:
        masters = self._dispatch_fixture()
        sync = _cli_main.os.fsync

        def stop_after_sync(fd):
            sync(fd)
            os.environ["CONTROL_PLANE_STOP"] = "1"

        with (self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (_, start),
              mock.patch.dict(os.environ, {"CONTROL_PLANE_STOP": "0"}),
              mock.patch.object(_cli_main.os, "fsync", side_effect=stop_after_sync)):
            report = self._run(masters=masters)
        start.assert_not_called()
        self.assertEqual(report["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(report["uploaded"], 0)

    def test_linked_claim_is_a_hold_for_that_slot_only(self) -> None:
        masters = self._dispatch_fixture()
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        target = self.tmp / "missing-blind-target.json"
        try:
            intent.symlink_to(target)
        except (NotImplementedError, OSError):
            self.skipTest("symlink fixtures unavailable on this host")
        clock = mock.Mock(side_effect=[_dt(2026, 11, 27, 15, tzinfo=_tz.utc), _dt(2026, 11, 29, 15, tzinfo=_tz.utc)])
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            report = self._run(masters=masters, slots=["S04_NEW", "S05_NEW"], clock=clock)
        binding.assert_not_called()
        start.assert_not_called()
        self.assertEqual([(r["slot_id"], r["state"]) for r in report["receipts"]],
                         [("S04_NEW", "AWAITING_PROVIDER_RECONCILIATION"), ("S05_NEW", "AWAITING_MASTER_FILE")])
        self.assertTrue(intent.is_symlink())
        self.assertFalse(target.exists())

    def test_missing_or_conflicting_result_holds_without_another_request(self) -> None:
        masters = self._dispatch_fixture()
        result_path = self.vault / "ch1-dispatch-S04_NEW.result.json"
        real_write = _cli_main._write_dispatch_record

        def fail_after_return(path, document):
            if path == result_path:
                raise OSError("fixture result storage failure")
            return real_write(path, document)

        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            with mock.patch.object(_cli_main, "_write_dispatch_record", side_effect=fail_after_return):
                first = self._run(masters=masters)
            replay = self._run(masters=masters)
            raw = json.dumps({"schema": "khattri-ch1-dispatch-result-v1", "video_id": "fixtureVID1",
                              "intent_sha256": "0" * 64, "recorded_at_utc": "2026-11-27T15:00:00Z"}).encode()
            result_path.write_bytes(raw)
            conflict = self._run(masters=masters)
        start.assert_called_once()
        binding.assert_called_once()
        self.assertEqual(first["receipts"][0]["state"], "UPLOAD_CONFIRMED_RECEIPT_UNVERIFIED")
        self.assertEqual([r["receipts"][0]["state"] for r in (replay, conflict)],
                         ["AWAITING_PROVIDER_RECONCILIATION"] * 2)
        self.assertEqual(result_path.read_bytes(), raw)

    def test_success_uses_immutable_result_and_preserves_legacy_history(self) -> None:
        masters = self._dispatch_fixture()
        legacy = self.vault / _cli_main.STOCK_LEDGER_FILENAME
        raw = b'{"schema":"khattri-ch1-stock-ledger-v1","uploads":{}}\n'
        legacy.write_bytes(raw)
        intent = self.vault / "ch1-dispatch-S04_NEW.intent.json"
        result = self.vault / "ch1-dispatch-S04_NEW.result.json"
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (_, start):
            first = self._run(masters=masters, slots=[UPLOAD_SLOT, UPLOAD_SLOT], max_attempts=2)
            replay = self._run(masters=masters)
        start.assert_called_once()
        self.assertEqual([row["state"] for row in first["receipts"]], ["UPLOADED", "ALREADY_UPLOADED"])
        self.assertEqual(first["uploaded"], 1)
        self.assertEqual(replay["receipts"][0]["state"], "ALREADY_UPLOADED")
        self.assertEqual(replay["receipts"][0]["video_id"], "fixtureVID1")
        self.assertEqual(replay["attempts"], 0)
        self.assertEqual(legacy.read_bytes(), raw)
        self.assertTrue(intent.is_file())
        self.assertEqual(json.loads(result.read_bytes())["video_id"], "fixtureVID1")

    def test_corrupt_or_ambiguous_legacy_history_is_not_an_empty_ledger(self) -> None:
        masters = self._dispatch_fixture()
        ledger = self.vault / _cli_main.STOCK_LEDGER_FILENAME
        for raw in (b'{not-json', b'{"schema":"khattri-ch1-stock-ledger-v1","uploads":{},"upl\\u006fads":{}}',
                    b'{"schema":"khattri-ch1-stock-ledger-v1","uploads":{"S04_NEW":null}}'):
            with self.subTest(raw=raw):
                ledger.write_bytes(raw)
                with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
                    replay = self._run(masters=masters)
                binding.assert_not_called()
                start.assert_not_called()
                self.assertEqual(replay["receipts"][0]["state"], "UPLOAD_HISTORY_UNVERIFIED")
                self.assertEqual(replay["attempts"], 0)
                self.assertEqual(ledger.read_bytes(), raw)

    def test_future_dated_receipts_are_not_treated_as_completed_uploads(self) -> None:
        masters = self._dispatch_fixture()
        legacy = self.vault / _cli_main.STOCK_LEDGER_FILENAME
        result = self.vault / "ch1-dispatch-S04_NEW.result.json"
        with self._stub_dispatch(lambda *_: {"video_id": "fixtureVID1", "status": {"privacyStatus": "private"}}) as (binding, start):
            first = self._run(masters=masters, clock=lambda: _dt(2026, 11, 27, 16, tzinfo=_tz.utc))
            saved = result.read_bytes()
            replay = self._run(masters=masters)
            legacy.write_text(json.dumps({"schema": "khattri-ch1-stock-ledger-v1", "uploads": {
                "S04_NEW": {"video_id": "legacyVID01", "recorded_at_utc": "2099-01-01T00:00:00Z"},
            }}), encoding="utf-8")
            corrupt = self._run(masters=masters)
        self.assertEqual(first["receipts"][0]["state"], "UPLOADED")
        self.assertEqual(replay["receipts"][0]["state"], "AWAITING_PROVIDER_RECONCILIATION")
        self.assertEqual(corrupt["receipts"][0]["state"], "UPLOAD_HISTORY_UNVERIFIED")
        self.assertEqual(result.read_bytes(), saved)
        binding.assert_called_once()
        start.assert_called_once()

    def test_daemon_has_no_delete_or_wipe_call(self) -> None:
        source = Path(_cli_main.__file__).read_text(encoding="utf-8")
        block = source[source.index("STRICT DAEMON RULES"):source.index("def build_legal_ch1_upload_plan")]
        for forbidden in ("videos/delete", "unlink(", "rmtree", "os.remove", "os.rmdir"):
            self.assertNotIn(forbidden, block)

    def test_r_hash_rejects_a_wrong_master_file(self) -> None:
        asset = self.tmp / "v.mp4"
        asset.write_bytes(b"wrong bytes entirely")
        thumb = self.tmp / "t.png"
        thumb.write_bytes(b"wrong thumb")
        refusals = _cli_main._audit_asset_hashes(
            _cli_main.ROOT, "S04_NEW", asset, thumb)
        self.assertEqual([r["rule"] for r in refusals], ["R-HASH", "R-HASH"])
        details = " ".join(r["detail"] for r in refusals)
        self.assertIn("video_hash_mismatch", details)
        self.assertIn("thumbnail_hash_mismatch", details)

    def test_r_hash_rejects_a_missing_master_file(self) -> None:
        missing = self.tmp / "not-here.mp4"
        refusals = _cli_main._audit_asset_hashes(
            _cli_main.ROOT, "S04_NEW", missing, missing)
        self.assertEqual(len(refusals), 2)
        self.assertIn("missing_or_unsafe", refusals[0]["detail"])


class PillarIsolationLockTests(unittest.TestCase):
    """RULE 15 zero-mix law: every pillar stays in its own lane, forever."""

    def test_every_pillar_declares_no_delete(self) -> None:
        report = _cli_main.audit_pillar_isolation()
        for pillar, doc in report["pillars"].items():
            self.assertIs(doc["delete_allowed"], False, pillar)

    def test_no_pillar_is_publish_authorized_today(self) -> None:
        report = _cli_main.audit_pillar_isolation()
        for pillar, doc in report["pillars"].items():
            self.assertIs(doc["publish_allowed"], False, pillar)
            self.assertTrue(doc["publish_blocker"], pillar)
        self.assertIs(report["publish_authorized"], False)

    def test_ch1_ch2_never_reference_each_other(self) -> None:
        self.assertFalse(
            _cli_main.pillar_cross_reference_allowed("CH1", "CH2")["ok"])
        self.assertFalse(
            _cli_main.pillar_cross_reference_allowed("CH2", "CH1")["ok"])

    def test_trading_is_sealed_from_every_pillar(self) -> None:
        for actor in ("CH1", "CH2", "INSTAGRAM", "FACEBOOK"):
            verdict = _cli_main.pillar_cross_reference_allowed(actor, "TRADING")
            self.assertFalse(verdict["ok"], actor)
            self.assertEqual(verdict["rule"], "R-AIRGAP")
            self.assertIn("sealed_pillar_reference", verdict["detail"])
        self.assertIs(
            _cli_main.PILLAR_ISOLATION["TRADING"]["agent_access"], False)

    def test_unknown_pillar_is_refused_not_defaulted(self) -> None:
        for bad in ("", "CH9", "ch1 ", None, 7):
            verdict = _cli_main.resolve_pillar(bad)
            if bad == "ch1 ":
                continue  # whitespace-trimmed names resolve on purpose
            self.assertFalse(verdict["ok"], bad)
        self.assertFalse(_cli_main.resolve_pillar("CH3")["ok"])
        self.assertFalse(_cli_main.resolve_pillar(None)["ok"])

    def test_same_pillar_reference_is_allowed(self) -> None:
        self.assertTrue(
            _cli_main.pillar_cross_reference_allowed("CH1", "ch1")["ok"])

    def test_isolation_audit_reports_zero_findings(self) -> None:
        report = _cli_main.audit_pillar_isolation()
        self.assertEqual(report["findings"], [])
        self.assertTrue(report["ok"])
        self.assertIs(report["upload_performed"], False)
        self.assertIs(report["network_used"], False)
        self.assertIs(report["deletion_performed"], False)
        self.assertEqual(report["pillar_count"], 5)
        self.assertEqual(report["sealed_pillars"], ["TRADING"])

    def test_cli_lock_exits_zero_and_touches_nothing(self) -> None:
        self.assertEqual(_cli_main.run_pillar_isolation_lock(), 0)


class Ch1GoPackTests(unittest.TestCase):
    """FILE 04 Section E4: the pack is prepared, the Owner signs, nothing else moves."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pack_builds_an_unsigned_consent_document(self) -> None:
        report = _cli_main.build_ch1_go_pack(self.tmp)
        self.assertTrue(report["ok"], report.get("reason"))
        self.assertIs(report["signed_here"], False)
        self.assertIs(report["private_key_read"], False)
        self.assertIs(report["upload_executed"], False)
        self.assertIs(report["network_call_executed"], False)
        doc = json.loads(Path(report["consent_file"]).read_text())
        self.assertEqual(tuple(sorted(doc)), tuple(sorted(_cli_main.GO_PACK_CONSENT_KEYS)))

    def test_pack_never_grants_trading_delete_wipe_or_mix(self) -> None:
        report = _cli_main.build_ch1_go_pack(self.tmp)
        doc = report["consent"]
        for key in ("trading_finance_access", "delete_authorized",
                    "wipe_authorized", "cross_pillar_assets"):
            self.assertIs(doc[key], False, key)

    def test_pack_binds_the_locked_schedule_hashes(self) -> None:
        report = _cli_main.build_ch1_go_pack(self.tmp, slots=["S01_A", "S04_NEW"])
        self.assertTrue(report["ok"], report.get("reason"))
        self.assertEqual(set(report["consent"]["slot_ids"]), {"S01_A", "S04_NEW"})
        for item in report["slots"]:
            self.assertRegex(item["sha256"], r"^[0-9a-f]{64}$")
            self.assertRegex(item["thumbnail_sha256"], r"^[0-9a-f]{64}$")

    def test_pack_refuses_to_write_inside_the_repository(self) -> None:
        report = _cli_main.build_ch1_go_pack(_cli_main.ROOT / "tmp-go-pack")
        self.assertFalse(report["ok"])
        self.assertEqual(report["reason"], "out_dir_inside_repository_forbidden")

    def test_go_pack_refuses_other_channel_before_creating_output(self) -> None:
        target = self.tmp / "no-output"
        report = _cli_main.build_ch1_go_pack(target, channel_id="UC" + "x" * 22)
        self.assertEqual(report["reason"], "consent_channel_id_does_not_match_ch1_target")
        self.assertFalse(report["ok"])
        self.assertFalse(target.exists())

    def test_go_pack_keeps_an_existing_consent_document_unchanged(self) -> None:
        existing = self.tmp / "ch1-go-consent.json"
        original = b"prior consent record; do not replace\n"
        existing.write_bytes(original)
        report = _cli_main.build_ch1_go_pack(self.tmp)
        self.assertEqual(report["reason"], "existing_consent_document_preserved")
        self.assertFalse(report["ok"])
        self.assertEqual(existing.read_bytes(), original)

    def test_pack_refuses_an_unknown_slot(self) -> None:
        report = _cli_main.build_ch1_go_pack(self.tmp, slots=["S99_NOPE"])
        self.assertFalse(report["ok"])
        self.assertIn("unknown_slot", report["reason"])

    def test_pack_document_with_throwaway_key_is_rejected_as_unpinned(self) -> None:
        """A cryptographically valid throwaway key cannot impersonate the Owner."""
        if not shutil.which("openssl"):
            self.skipTest("openssl not available")
        key = self.tmp / "k.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                       check=True, capture_output=True)
        pub = self.tmp / "k.pub"
        subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)],
                       check=True, capture_output=True)
        report = _cli_main.build_ch1_go_pack(self.tmp)
        consent = Path(report["consent_file"])
        sig = Path(str(consent) + ".sig")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                        "-in", str(consent), "-out", str(sig)], check=True, capture_output=True)
        verdict = _cli_main.verify_owner_consent_for_slot(
            _cli_main.ROOT,
            consent_path=consent,
            owner_pubkey_path=pub,
            consent_signature_path=sig,
            slot_id="S01_A",
        )
        self.assertFalse(verdict["authorized"])
        self.assertIn("owner_pubkey_does_not_match_approved_key", verdict["failures"])
        self.assertFalse(verdict["owner_verified"])
        self.assertIs(verdict["upload_executed"], False)

    def test_a_tampered_pack_fails_verification(self) -> None:
        if not shutil.which("openssl"):
            self.skipTest("openssl not available")
        key = self.tmp / "k.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                       check=True, capture_output=True)
        pub = self.tmp / "k.pub"
        subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)],
                       check=True, capture_output=True)
        report = _cli_main.build_ch1_go_pack(self.tmp)
        consent = Path(report["consent_file"])
        sig = Path(str(consent) + ".sig")
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                        "-in", str(consent), "-out", str(sig)], check=True, capture_output=True)
        doc = json.loads(consent.read_text())
        doc["max_uploads"] = 99
        consent.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        verdict = _cli_main.verify_owner_consent_for_slot(
            _cli_main.ROOT,
            consent_path=consent,
            owner_pubkey_path=pub,
            consent_signature_path=sig,
            slot_id="S01_A",
        )
        self.assertFalse(verdict["authorized"])


class DaemonAuditSeesRealFilesTests(unittest.TestCase):
    """An audit must judge the real files, never report clean for a missing master."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        # The audit asks for the Owner's explicit acknowledgement before it judges
        # anything real; without this every test would stop at R-OWNER.
        self._prev_allow = os.environ.get("KHATTRI_ENGINE_ALLOW")
        os.environ["KHATTRI_ENGINE_ALLOW"] = "YES_I_AM_THE_OWNER"

    def tearDown(self) -> None:
        if self._prev_allow is None:
            os.environ.pop("KHATTRI_ENGINE_ALLOW", None)
        else:
            os.environ["KHATTRI_ENGINE_ALLOW"] = self._prev_allow
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _audit(self, **kwargs):
        return _cli_main.audit_daemon_run(
            _cli_main.ROOT, slot_id="S01_A", master=kwargs.pop("master", None), **kwargs)

    def test_missing_master_is_reported_not_hidden(self) -> None:
        refusals = self._audit(master=(self.tmp / "gone.mp4", self.tmp / "gone.png"))
        rules = [r["rule"] for r in refusals]
        self.assertIn("R-HASH", rules)
        details = " ".join(r["detail"] for r in refusals)
        self.assertIn("video_missing_or_unsafe", details)
        self.assertIn("thumbnail_missing_or_unsafe", details)

    def test_wrong_bytes_are_reported_as_a_hash_mismatch(self) -> None:
        video = self.tmp / "v.mp4"
        video.write_bytes(b"not the locked master")
        thumb = self.tmp / "t.png"
        thumb.write_bytes(b"not the locked thumb")
        refusals = self._audit(master=(video, thumb))
        details = " ".join(r["detail"] for r in refusals if r["rule"] == "R-HASH")
        self.assertIn("video_hash_mismatch", details)

    def test_absent_consent_is_reported_as_not_supplied(self) -> None:
        refusals = self._audit(consent_dir=self.tmp)
        self.assertIn("R-CONSENT", [r["rule"] for r in refusals])
        self.assertIn("owner_consent_not_supplied",
                      " ".join(r["detail"] for r in refusals))

    def test_valid_temporary_ed25519_signature_passes_crypto_check_not_identity(self) -> None:
        """A generated test key proves signature mechanics, never Owner identity."""
        if not shutil.which("openssl"):
            self.skipTest("openssl not available")
        key = self.tmp / "k.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                       check=True, capture_output=True)
        pub = self.tmp / "k.pub"
        subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)],
                       check=True, capture_output=True)
        pack = _cli_main.build_ch1_go_pack(self.tmp / "pack")
        consent = Path(pack["consent_file"])
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                        "-in", str(consent), "-out", str(self.tmp / "S01_A.consent.sig")],
                       check=True, capture_output=True)
        shutil.copy(consent, self.tmp / "S01_A.consent.json")
        refusals = self._audit(consent_dir=self.tmp, owner_pubkey_path=pub)
        self.assertIn("R-CONSENT", [r["rule"] for r in refusals])
        self.assertIn("owner_pubkey_does_not_match_approved_key",
                      " ".join(r["detail"] for r in refusals))

    def test_tampered_consent_is_refused(self) -> None:
        if not shutil.which("openssl"):
            self.skipTest("openssl not available")
        key = self.tmp / "k.pem"
        subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(key)],
                       check=True, capture_output=True)
        pub = self.tmp / "k.pub"
        subprocess.run(["openssl", "pkey", "-in", str(key), "-pubout", "-out", str(pub)],
                       check=True, capture_output=True)
        pack = _cli_main.build_ch1_go_pack(self.tmp / "pack")
        consent = Path(pack["consent_file"])
        subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", str(key), "-rawin",
                        "-in", str(consent), "-out", str(self.tmp / "S01_A.consent.sig")],
                       check=True, capture_output=True)
        doc = json.loads(consent.read_text())
        doc["max_uploads"] = 99
        (self.tmp / "S01_A.consent.json").write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        refusals = self._audit(consent_dir=self.tmp, owner_pubkey_path=pub)
        self.assertIn("R-CONSENT", [r["rule"] for r in refusals])


class AllPillarStrictRulesTests(unittest.TestCase):
    """RULE 15: the same 12 strict rules bind every pillar, not just CH1."""

    def test_every_pillar_is_judged_by_all_twelve_rules(self) -> None:
        report = _cli_main.audit_all_pillars_strict()
        self.assertEqual(report["rule_count"], 12)
        self.assertEqual(set(report["pillars"]), set(_cli_main.PILLAR_ISOLATION))

    def test_no_pillar_is_ever_authorized_to_publish(self) -> None:
        report = _cli_main.audit_all_pillars_strict()
        self.assertIs(report["publish_authorized"], False)
        for pillar, doc in report["pillars"].items():
            for refusal in doc["refusals"]:
                self.assertNotEqual(refusal["rule"], "R-PRIVACY",
                                    f"{pillar} leaked publish authority")

    def test_no_pillar_can_delete(self) -> None:
        report = _cli_main.audit_all_pillars_strict()
        for pillar, doc in report["pillars"].items():
            rules = [r["rule"] for r in doc["refusals"]]
            self.assertNotIn("R-NODELETE", rules, pillar)

    def test_trading_stays_sealed_and_free_of_false_findings(self) -> None:
        report = _cli_main.audit_all_pillars_strict()
        self.assertEqual(report["pillars"]["TRADING"]["refusals"], [])
        self.assertIn("TRADING", report["sealed_pillars"] if "sealed_pillars" in report
                      else _cli_main.audit_pillar_isolation()["sealed_pillars"])

    def test_ch2_reports_the_honest_gap_it_really_has(self) -> None:
        """CH2 has no locked asset hash yet — that must surface, not be hidden."""
        refusals = _cli_main.apply_strict_rules_to_pillar("CH2")
        rules = [r["rule"] for r in refusals]
        self.assertIn("R-HASH", rules)
        self.assertIn("no_locked_asset_hash",
                      " ".join(r["detail"] for r in refusals))

    def test_r_hash_never_borrows_another_pillars_evidence(self) -> None:
        """The bug this closes: R-HASH only ever looked at CH1's own slot hashes.

        CH1's six slot hashes are real, so a version of this test that reads
        them for CH2 would silently mark CH2 proven. Each pillar must be judged
        on its own declaration only.
        """
        schedule = json.loads(
            (_cli_main.ROOT / _cli_main.CH1_LAUNCH_SCHEDULE_REL).read_text(encoding="utf-8"))
        self.assertTrue(_cli_main._pillar_declares_locked_hash("CH1", schedule),
                        "CH1 must be proven by its own slot hashes")
        for pillar in ("CH2", "INSTAGRAM", "FACEBOOK"):
            self.assertFalse(_cli_main._pillar_declares_locked_hash(pillar, schedule),
                             f"{pillar} must not inherit CH1 evidence")

    def test_a_pillar_without_asset_roots_is_never_asked_for_a_hash(self) -> None:
        """TRADING is sealed and owns no asset roots, so R-HASH must stay silent."""
        self.assertEqual(_cli_main.PILLAR_ISOLATION["TRADING"]["asset_roots"], ())
        rules = [r["rule"] for r in _cli_main.apply_strict_rules_to_pillar("TRADING")]
        self.assertNotIn("R-HASH", rules)

    def test_r_vault_ignores_a_public_key_even_when_it_is_named_pem(self) -> None:
        """A public key in the tree is not a secret; R-VAULT must not cry wolf.

        This was a real false positive: the Owner's signed public attestation
        lives in the working tree as owner-pub.pem, and the old rule only looked
        at the file extension, so a harmless public key was reported as a leaked
        private key and turned a clean pillar red.
        """
        self.assertFalse(_cli_main._carries_private_key(
            _cli_main.ROOT / "google_drive" / "owner-pub.pem")
            if (_cli_main.ROOT / "google_drive" / "owner-pub.pem").is_file()
            else False)

    def test_r_vault_still_catches_real_private_key_material(self) -> None:
        """The fix must not weaken the rule: real private PEM headers still trip it."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "leaked.pem"
            key.write_bytes(b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
            self.assertTrue(_cli_main._carries_private_key(key))
            for header in (b"RSA PRIVATE KEY", b"EC PRIVATE KEY",
                           b"OPENSSH PRIVATE KEY", b"ENCRYPTED PRIVATE KEY",
                           b"ED25519 PRIVATE KEY"):
                key.write_bytes(b"-----BEGIN " + header + b"-----\nAAAA\n")
                self.assertTrue(_cli_main._carries_private_key(key), header)
            pub = Path(tmp) / "ok.pem"
            pub.write_bytes(b"-----BEGIN PUBLIC KEY-----\nAAAA\n-----END PUBLIC KEY-----\n")
            self.assertFalse(_cli_main._carries_private_key(pub))
            cert = Path(tmp) / "ok.crt"
            cert.write_bytes(b"-----BEGIN CERTIFICATE-----\nAAAA\n")
            self.assertFalse(_cli_main._carries_private_key(cert))

    def test_r_vault_fails_closed_on_an_unreadable_file(self) -> None:
        """A file we cannot inspect is not evidence of safety."""
        missing = _cli_main.ROOT / "does-not-exist-at-all.pem"
        self.assertTrue(_cli_main._carries_private_key(missing))

    def test_a_fake_or_truncated_hash_is_not_proof(self) -> None:
        for bad in (None, "", "f" * 63, "F" * 64, "z" * 64, "f" * 65,
                    "f64814843b65e560ade481db3b00d1f9688c3cf2db91f94dd3176cb4c94f064",
                    0, 12345, ["f" * 64], {"sha256": "f" * 64}):
            self.assertFalse(_cli_main._is_sha256(bad), repr(bad))
        self.assertTrue(_cli_main._is_sha256("f" * 64))
        self.assertTrue(_cli_main._is_sha256(
            "f64814843b65e560ade481db3b00d1f9688c3cf2db91f94dd3176cb4c94f0641"))

    def test_an_unknown_pillar_is_refused_not_guessed(self) -> None:
        refusals = _cli_main.apply_strict_rules_to_pillar("CH9")
        self.assertEqual(len(refusals), 1)
        self.assertEqual(refusals[0]["rule"], "R-AIRGAP")

    def test_the_audit_never_uploads_networks_or_deletes(self) -> None:
        report = _cli_main.audit_all_pillars_strict()
        for key in ("upload_performed", "network_used", "deletion_performed"):
            self.assertIs(report[key], False, key)

    def test_cli_exits_nonzero_while_a_real_gap_exists(self) -> None:
        report = _cli_main.audit_all_pillars_strict()
        expected = 0 if not report["total_refusals"] else 1
        self.assertEqual(_cli_main.run_all_pillar_strict_audit(), expected)


class CH1PackagingHoleTests(unittest.TestCase):
    """Two holes that a probe found open in the launched gate, now closed.

    Both wrote real defects through as `ok: true` before this class existed, so
    each test below is a regression guard, not a hypothetical.
    """

    def setUp(self) -> None:
        self.schedule = json.loads(
            (ROOT / "config" / "ch1-youtube-launch-schedule.json").read_text("utf-8"))
        self.assets = json.loads(
            (ROOT / "config" / "ch1-selected-assets.json").read_text("utf-8"))

    def test_a_thumbnail_digest_shared_by_two_slots_is_refused(self):
        """Reusing one image as two thumbnails is a packaging defect, not a coincidence."""
        clone = copy.deepcopy(self.schedule)
        donor = clone["slots"][0]
        clone["slots"][1]["v3_thumbnail"]["sha256"] = donor["v3_thumbnail"]["sha256"]
        failures = gate.validate_schedule(clone, self.assets)
        matched = [f for f in failures if "duplicate thumbnail digest" in f]
        self.assertEqual(len(matched), 1, failures)
        # the message must name both slots, or the Owner cannot fix it
        self.assertIn(donor["slot_id"], matched[0])
        self.assertIn(clone["slots"][1]["slot_id"], matched[0])

    def test_the_committed_schedule_has_no_shared_thumbnail_digest(self):
        failures = gate.validate_schedule(self.schedule, self.assets)
        self.assertEqual([f for f in failures if "duplicate thumbnail" in f], [])

    def test_diagnostic_fearbait_in_a_viewer_facing_field_is_refused(self):
        """The boolean `diagnostic_fearbait_forbidden` was honoured but the copy never read."""
        claims = {
            "primary_title": "The disorder that runs your family",
            "backup_title": "Get a diagnosis before it gets worse",
            "pinned_comment": "You have a disorder and this is the cure",
            "description": "This video explains your disorder and how to cure your fear.",
        }
        for field_name, text in claims.items():
            with self.subTest(field=field_name):
                clone = copy.deepcopy(self.schedule)
                clone["slots"][0][field_name] = text
                failures = gate.validate_schedule(clone, self.assets)
                self.assertTrue(
                    [f for f in failures if "fearbait" in f and field_name in f],
                    f"{field_name} slipped through: {failures}")

    def test_a_negated_disclaimer_is_not_fearbait(self):
        """Every committed description says 'without armchair diagnosis'; that is a promise."""
        for slot in self.schedule["slots"]:
            with self.subTest(slot=slot["slot_id"]):
                self.assertEqual(gate.fearbait_terms(slot["description"]), set())

    def test_fearbait_terms_ignores_negation_but_keeps_the_claim(self):
        for text in ("without armchair diagnosis", "no diagnosis here",
                     "never a fake diagnosis", "not a disorder"):
            self.assertEqual(gate.fearbait_terms(text), set(), text)
        for text, term in (("get a diagnosis now", "diagnos"),
                           ("armchair diagnosis", "diagnos"),
                           ("this explains your disorder", "disorder"),
                           ("narcissistic family systems", "narcissis"),
                           ("avoid the toxic person", "toxic person"),
                           ("how to cure your anxiety", "cure your")):
            self.assertIn(term, gate.fearbait_terms(text), text)

    def test_the_gate_still_passes_on_the_committed_pair(self):
        """The new checks must not red-line the shipped schedule."""
        self.assertEqual(gate.validate_schedule(self.schedule, self.assets), [])


class CH1OwnerReviewScorecardTests(unittest.TestCase):
    """The one-page review surface must not lie about readiness."""

    def setUp(self) -> None:
        self.card = gate.build_scorecard(ROOT)

    def test_every_slot_gets_a_row_with_the_four_review_fields(self):
        self.assertEqual(self.card["slots_total"], 6)
        for row in self.card["rows"]:
            with self.subTest(slot=row["slot_id"]):
                for key in ("primary_title", "publish_ist",
                            "master_sha256", "thumbnail_sha256"):
                    self.assertTrue(row.get(key), key)

    def test_a_rights_pending_slot_is_never_reported_ready(self):
        """status is LOCKED_PREVIEW_READY_RIGHTS_QC_PENDING — a prefix test lied here."""
        pending = [r for r in self.card["rows"]
                   if r["asset_status"] == "LOCKED_PREVIEW_READY_RIGHTS_QC_PENDING"]
        self.assertTrue(pending, "fixture expected at least one rights-pending slot")
        for row in pending:
            self.assertEqual(row["rights_state"], "RIGHTS_QC_PENDING", row["slot_id"])
            self.assertEqual(row["preflight_overall"], "PENDING", row["slot_id"])
        self.assertEqual(self.card["rights_qc_pending"], len(pending))
        self.assertEqual(self.card["ready"] + self.card["pending"]
                         + self.card["blocked"], self.card["slots_total"])

    def test_pending_is_not_pass_in_the_rendered_page(self):
        page = gate.render_scorecard_markdown(self.card)
        self.assertIn("PENDING", page)
        self.assertIn("PENDING is never reported as PASS", page)
        self.assertIn("publish_authorized=false", page)

    def test_the_rendered_table_keeps_one_row_per_slot(self):
        page = gate.render_scorecard_markdown(self.card)
        body = [ln for ln in page.splitlines() if ln.startswith("| S0") or ln.startswith("| L0")]
        self.assertEqual(len(body), self.card["slots_total"])

    def test_a_pipe_in_a_title_cannot_break_the_table(self):
        clone = copy.deepcopy(self.card)
        clone["rows"][0]["primary_title"] = "A | B | C"
        page = gate.render_scorecard_markdown(clone)
        row = [ln for ln in page.splitlines() if ln.startswith("| S01_A")][0]
        # 9 columns => 10 pipes, no matter what the title contains
        self.assertEqual(row.count("|") - row.count("\\|"), 10)

    def test_a_blocked_preflight_makes_the_scorecard_not_ok(self):
        slot = json.loads(
            (ROOT / "config" / "ch1-youtube-launch-schedule.json").read_text("utf-8"))["slots"][0]
        slot = copy.deepcopy(slot)
        slot["v3_thumbnail"]["width"] = 1920
        report = gate.preflight_slot(slot, ROOT)
        self.assertEqual(report["overall"], "BLOCKED")
        self.assertEqual(report["checks"]["spec"]["state"], "BLOCKED")

    def test_a_malformed_digest_blocks_the_manifest_check(self):
        slot = json.loads(
            (ROOT / "config" / "ch1-youtube-launch-schedule.json").read_text("utf-8"))["slots"][0]
        for bad in (None, "", "F" * 64, "f" * 63, "z" * 64):
            clone = copy.deepcopy(slot)
            clone["sha256"] = bad
            self.assertEqual(
                gate.preflight_slot(clone, ROOT)["checks"]["sha256_manifest"]["state"],
                "BLOCKED", repr(bad))

    def test_preflight_reads_policy_from_the_shipped_copy(self):
        slot = json.loads(
            (ROOT / "config" / "ch1-youtube-launch-schedule.json").read_text("utf-8"))["slots"][0]
        self.assertEqual(
            gate.preflight_slot(slot, ROOT)["checks"]["policy_originality"]["state"], "PASS")
        clone = copy.deepcopy(slot)
        clone["description"] = "x" * 40 + " This is the disorder behind your family."
        self.assertEqual(
            gate.preflight_slot(clone, ROOT)["checks"]["policy_originality"]["state"], "BLOCKED")

    def test_the_scorecard_never_authorises_anything(self):
        self.assertIs(self.card["publish_authorized"], False)
        self.assertIs(self.card["automated_direct_youtube_push_allowed"], False)
        self.assertEqual(self.card["signatures_present"], 0)


class CH1ScorecardWritePathTests(unittest.TestCase):
    """--scorecard-write must refuse to drop Owner material inside the Git tree."""

    def test_write_inside_the_repo_is_refused(self):
        target = ROOT / "docs" / "should-not-exist-scorecard.md"
        code = gate.main(["--scorecard-write", "--out", str(target)])
        self.assertEqual(code, 2)
        self.assertFalse(target.exists())

    def test_write_outside_the_repo_succeeds_in_a_temp_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "scorecard.md"
            code = gate.main(["--scorecard-write", "--out", str(target)])
            self.assertEqual(code, 0)
            self.assertTrue(target.exists())
            body = target.read_text("utf-8")
            self.assertIn("OWNER_REVIEW_SCORECARD_V1", body)
            self.assertIn("publish_authorized=false", body)


class CH1RunbookScorecardDriftTests(unittest.TestCase):
    """The committed scorecard must equal what the gate renders right now."""

    RUNBOOK = ROOT / "docs" / "CH1-YOUTUBE-LAUNCH-RUNBOOK.md"

    def test_the_runbook_carries_a_generated_scorecard(self):
        body = self.RUNBOOK.read_text("utf-8")
        self.assertIn("## 8. Owner Review Scorecard (one page, generated)", body)
        self.assertIn("| Slot | Day | IST | Hook | Title |", body)

    def test_the_committed_table_matches_a_fresh_render(self):
        """A stale page is worse than no page: it reassures the Owner falsely."""
        body = self.RUNBOOK.read_text("utf-8")
        fresh = gate.render_scorecard_markdown(gate.build_scorecard(ROOT))
        fresh_lines = [ln for ln in fresh.splitlines()
                       if ln.startswith("| ") or ln.startswith("**Gate:**")]
        missing = [ln for ln in fresh_lines if ln not in body]
        self.assertEqual(missing, [], "runbook scorecard is stale; re-run --scorecard")

    def test_the_runbook_states_ready_is_not_publishable(self):
        body = self.RUNBOOK.read_text("utf-8")
        self.assertIn("It does not mean publishable", body)


class SevenDayQueueEnforcementTests(unittest.TestCase):
    """The seven-day queues were documentation-only for one PR. Nothing read them.

    Each test below writes a defect that the gate previously accepted as
    `ok: true`, so these are regression guards for real holes, not hypotheses.
    """

    def setUp(self) -> None:
        self.schedule = json.loads(
            (ROOT / "config" / "ch1-youtube-launch-schedule.json").read_text("utf-8"))
        self.assets = json.loads(
            (ROOT / "config" / "ch1-selected-assets.json").read_text("utf-8"))
        self.platforms = self.schedule["cross_platform_staging"]["platforms"]

    def failures(self, mutate) -> list[str]:
        clone = copy.deepcopy(self.schedule)
        mutate(clone)
        return gate.validate_schedule(clone, self.assets)

    def test_all_four_queues_pass_as_committed(self):
        self.assertEqual(gate.validate_schedule(self.schedule, self.assets), [])

    def test_every_pillar_carries_exactly_seven_days(self):
        self.assertEqual(len(self.schedule["seven_day_pre_staged_queue"]["days"]), 7)
        for name in ("CH2", "Instagram", "Facebook"):
            self.assertEqual(len(self.platforms[name]["seven_day_queue"]["days"]), 7, name)

    def test_every_day_carries_one_backup_title_and_one_backup_hook(self):
        queues = [("CH1", self.schedule["seven_day_pre_staged_queue"])]
        queues += [(n, self.platforms[n]["seven_day_queue"])
                   for n in ("CH2", "Instagram", "Facebook")]
        for pillar, queue in queues:
            for day in queue["days"]:
                # A theme-only CH1 day genuinely has no master and so no title.
                if day.get("locked") is False:
                    continue
                with self.subTest(pillar=pillar, day=day["day"]):
                    for key in ("primary_title", "backup_title",
                                "backup_thumbnail_hook"):
                        self.assertTrue(str(day.get(key, "")).strip(), key)

    def test_social_queue_lock_field_cannot_bypass_required_packaging(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_social_queue_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        for validator in (gate, packaged):
            for pillar in ('CH2', 'Instagram', 'Facebook'):
                changed = copy.deepcopy(self.schedule)
                day = changed['cross_platform_staging']['platforms'][pillar]['seven_day_queue']['days'][0]
                day['locked'] = False
                for key in ('primary_title', 'backup_title', 'backup_thumbnail_hook'):
                    day.pop(key, None)
                with self.subTest(surface=validator.__name__, pillar=pillar):
                    failures = validator.validate_schedule(changed, self.assets)
                    for key in ('primary_title', 'backup_title', 'backup_thumbnail_hook'):
                        self.assertTrue(any('missing ' + key in failure for failure in failures), failures)

    def test_queue_honest_claim_requires_nonempty_text_on_both_surfaces(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_queue_claim_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        for validator in (gate, packaged):
            for pillar in ('CH1', 'CH2', 'Instagram', 'Facebook'):
                for value in (None, False, True, 0, 1, [], {}, '  '):
                    changed = copy.deepcopy(self.schedule)
                    queue = (changed['seven_day_pre_staged_queue'] if pillar == 'CH1' else
                             changed['cross_platform_staging']['platforms'][pillar]['seven_day_queue'])
                    queue['days'][0]['claim'] = value
                    with self.subTest(surface=validator.__name__, pillar=pillar, value=value):
                        failures = validator.validate_schedule(changed, self.assets)
                        self.assertTrue(any('missing its honest claim' in f for f in failures), failures)

    def test_a_missing_backup_hook_fails_closed(self):
        failures = self.failures(lambda d: d["cross_platform_staging"]["platforms"]
                                 ["CH2"]["seven_day_queue"]["days"][0]
                                 .pop("backup_thumbnail_hook"))
        self.assertTrue([f for f in failures if "backup_thumbnail_hook" in f], failures)

    def test_a_backup_title_that_clones_the_primary_fails_closed(self):
        def clone(d):
            day = d["cross_platform_staging"]["platforms"]["Facebook"][
                "seven_day_queue"]["days"][0]
            day["backup_title"] = day["primary_title"]
        failures = self.failures(clone)
        self.assertTrue([f for f in failures if "not a real alternative" in f], failures)

    def test_a_backup_that_is_the_primary_plus_a_word_fails_closed(self):
        """A real defect: this shipped as 'Seven days of choosing yourself. Recap.'"""
        def padded(d):
            day = d["cross_platform_staging"]["platforms"]["Facebook"][
                "seven_day_queue"]["days"][0]
            day["backup_title"] = day["primary_title"].rstrip(".") + ". Recap."
        failures = self.failures(padded)
        self.assertTrue([f for f in failures if "not a real alternative" in f], failures)

    def test_a_genuinely_different_backup_is_accepted(self):
        """The rule must not red-line honest backups, including CH1's prefixed ones."""
        pairs = [
            ("The Quiet No | Why Over-Explaining Weakens Your Boundary #shorts",
             "The Quiet No | Stop Explaining Your No #shorts"),
            ("Your boundaries are not a debate.",
             "Your boundaries are not up for a vote."),
            ("You left quietly. That was strength.",
             "Leaving quietly is still leaving. That counts."),
            ("Seven days of choosing yourself.",
             "A week of small choices added up to a different you."),
        ]
        for primary, backup in pairs:
            with self.subTest(backup=backup):
                self.assertFalse(gate._backup_is_a_clone(primary, backup))

    def test_clone_detection_handles_missing_and_blank_titles(self):
        for primary, backup in ((None, None), ("", ""), ("A", None), (None, "B"),
                                ("   ", "   ")):
            self.assertFalse(gate._backup_is_a_clone(primary, backup))

    def test_ch1_time_outside_the_global_crossover_fails_closed(self):
        def late(d):
            d["seven_day_pre_staged_queue"]["days"][0]["publish_time_ist"] = "23:15"
        failures = self.failures(late)
        self.assertTrue([f for f in failures if "19:30-22:00" in f], failures)

    def test_ch2_time_outside_india_prime_time_fails_closed(self):
        def early(d):
            d["cross_platform_staging"]["platforms"]["CH2"]["seven_day_queue"][
                "days"][0]["publish_time_ist"] = "09:00"
        failures = self.failures(early)
        self.assertTrue([f for f in failures if "17:30-20:30" in f], failures)

    def test_a_pillar_that_reuses_another_pillars_assets_fails_closed(self):
        def reuse(d):
            d["cross_platform_staging"]["platforms"]["Instagram"]["seven_day_queue"][
                "asset_reuse_from_ch1_ch2_trading"] = True
        failures = self.failures(reuse)
        self.assertTrue([f for f in failures if "asset_reuse" in f], failures)

    def test_a_title_shared_across_two_pillars_fails_closed(self):
        def share(d):
            ch1_title = d["seven_day_pre_staged_queue"]["days"][0]["primary_title"]
            d["cross_platform_staging"]["platforms"]["Facebook"]["seven_day_queue"][
                "days"][0]["primary_title"] = ch1_title
        failures = self.failures(share)
        self.assertTrue([f for f in failures if "RULE 15 cross-pillar copy" in f], failures)

    def test_a_fabricated_digest_cannot_ride_through_a_locked_day(self):
        """'f'*64 is well formed, so shape alone is not proof. The manifest decides."""
        def fake(d):
            d["seven_day_pre_staged_queue"]["days"][0]["sha256"] = "f" * 64
        failures = self.failures(fake)
        self.assertTrue([f for f in failures if "disagrees with the slot manifest" in f],
                        failures)

    def test_a_locked_day_naming_an_unknown_slot_fails_closed(self):
        def unknown(d):
            d["seven_day_pre_staged_queue"]["days"][0]["slot_id"] = "S99_Z"
        failures = self.failures(unknown)
        self.assertTrue([f for f in failures if "manifest does not hold" in f], failures)

    def test_fearbait_copy_in_a_queue_day_fails_closed(self):
        def claim(d):
            d["cross_platform_staging"]["platforms"]["Instagram"]["seven_day_queue"][
                "days"][0]["backup_title"] = "You have a disorder"
        failures = self.failures(claim)
        self.assertTrue([f for f in failures if "fearbait" in f], failures)

    def test_a_short_queue_fails_closed(self):
        failures = self.failures(
            lambda d: d["cross_platform_staging"]["platforms"]["CH2"][
                "seven_day_queue"]["days"].pop())
        self.assertTrue([f for f in failures if "exactly 7 days" in f], failures)

    def test_ch1_voice_and_language_locks_cannot_drift(self):
        for key, value, needle in (("voice", "VOICE-B", "VOICE-A-DARK-REFINED"),
                                   ("dubbing_allowed", True, "dubbing_allowed"),
                                   ("english_only", False, "english_only")):
            with self.subTest(key=key):
                failures = self.failures(
                    lambda d, k=key, v=value: d["seven_day_pre_staged_queue"]
                    .__setitem__(k, v))
                self.assertTrue([f for f in failures if needle in f], failures)


class FourPillarScorecardTests(unittest.TestCase):
    """One screen must cover all four pillars without flattering any of them."""

    def setUp(self) -> None:
        self.card = gate.build_four_pillar_scorecard(ROOT)

    def test_every_pillar_appears_with_seven_days(self):
        self.assertEqual([p["pillar"] for p in self.card["pillars"]],
                         ["CH1", "CH2", "Instagram", "Facebook"])
        for p in self.card["pillars"]:
            self.assertEqual(p["days"], 7, p["pillar"])
        self.assertEqual(len(self.card["rows"]), 28)

    def test_a_ch2_production_step_is_never_reported_ready(self):
        """CH2 declares no asset hash, so its days are steps, not publishable slots."""
        ch2 = [r for r in self.card["rows"] if r["pillar"] == "CH2"]
        self.assertEqual(len(ch2), 7)
        for row in ch2:
            self.assertEqual(row["state"], "PRODUCTION_GATE", row["day"])
        summary = [p for p in self.card["pillars"] if p["pillar"] == "CH2"][0]
        self.assertEqual(summary["ready"], 0)
        self.assertEqual(summary["production_gate"], 7)

    def test_a_theme_only_ch1_day_is_reported_separately(self):
        theme = [r for r in self.card["rows"]
                 if r["pillar"] == "CH1" and r["state"] == "THEME_ONLY"]
        self.assertEqual(len(theme), 3)
        for row in theme:
            self.assertIs(row["locked"], False)
            self.assertIsNone(row["sha256"])
            self.assertIn("no master", gate.render_four_pillar_markdown(self.card))

    def test_locked_ch1_days_carry_a_real_digest(self):
        locked = [r for r in self.card["rows"]
                  if r["pillar"] == "CH1" and r["locked"] is True]
        self.assertEqual(len(locked), 4)
        for row in locked:
            self.assertTrue(gate._well_formed_sha256(row["sha256"]), row["slot_id"])

    def test_social_pillars_are_ready_but_not_authorized(self):
        for name in ("Instagram", "Facebook"):
            summary = [p for p in self.card["pillars"] if p["pillar"] == name][0]
            self.assertEqual(summary["ready"], 7, name)
        self.assertIs(self.card["publish_authorized"], False)
        self.assertIs(self.card["automated_direct_youtube_push_allowed"], False)
        self.assertIs(self.card["trading_finance_access"], False)
        self.assertIs(self.card["deletion_performed"], False)

    def test_midnight_is_a_real_clock_but_does_not_bypass_posting_window(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_midnight_diagnostic_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        original = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        for validator in (gate, packaged):
            for pillar in ('CH1', 'CH2', 'Instagram', 'Facebook'):
                changed = copy.deepcopy(original)
                queue = (changed['seven_day_pre_staged_queue'] if pillar == 'CH1' else
                         changed['cross_platform_staging']['platforms'][pillar]['seven_day_queue'])
                queue['days'][0].update(publish_time_utc='18:30', publish_time_ist='00:00')
                with self.subTest(surface=validator.__name__, pillar=pillar):
                    row = next(r for r in validator.queue_rows(changed)
                               if r['pillar'] == pillar and r['day'] == 1)
                    self.assertEqual(row['publish_ist'], '00:00')
                    self.assertNotIn('no IST time', row['defects'])
                    self.assertTrue(any('outside' in defect for defect in row['defects']))
                    self.assertEqual(row['state'], 'PENDING')

    def test_clock_window_parser_agrees_with_canonical_utc_parser(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_canonical_clock_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        for validator in (gate, packaged):
            for value in ('18:3', '1:30', ' 18:30', '18:30 ', '+18:30',
                          '18:+30', '１８:３０', '18:30\n', '18:3_0', None, True, 1830):
                with self.subTest(surface=validator.__name__, invalid=value):
                    self.assertIsNone(validator._minutes(value))
                    self.assertFalse(validator._in_window(value, ('00:00', '23:59')))
            for value, minutes in (('00:00', 0), ('18:30', 1110), ('23:59', 1439)):
                with self.subTest(surface=validator.__name__, valid=value):
                    self.assertEqual(validator._minutes(value), minutes)

    def test_queue_scorecard_reuses_day_validation_instead_of_false_ready(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_scorecard_day_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        original = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        for validator in (gate, packaged):
            for pillar in ('Instagram', 'Facebook'):
                for defect in ('date', 'backup', 'clock', 'social_lock', 'claim'):
                    changed = copy.deepcopy(original)
                    day = changed['cross_platform_staging']['platforms'][pillar]['seven_day_queue']['days'][0]
                    if defect == 'date':
                        day['date'] = '2026-02-30'
                    elif defect == 'backup':
                        day['backup_title'] = day['primary_title']
                    elif defect == 'clock':
                        day.update(publish_time_utc='13:00', publish_time_ist='19:30')
                    elif defect == 'claim':
                        day['claim'] = None
                    else:
                        day['locked'] = False
                        day.pop('backup_title')
                    with self.subTest(surface=validator.__name__, pillar=pillar, defect=defect):
                        row = next(r for r in validator.queue_rows(changed)
                                   if r['pillar'] == pillar and r['day'] == 1)
                        self.assertEqual(row['state'], 'PENDING', row)
                        self.assertTrue(row['defects'])

    def test_queue_rows_handle_malformed_containers_without_inventing_rows(self):
        import importlib.util
        path = ROOT / 'kit-source-v11.23/app/scripts/ch1_launch_schedule_gate.py'
        spec = importlib.util.spec_from_file_location('_scorecard_shape_kit', path)
        packaged = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packaged)
        original = json.loads((ROOT / gate.SCHEDULE_REL).read_text())
        for validator in (gate, packaged):
            for value in (True, 1, 'invalid', ['invalid']):
                changed = copy.deepcopy(original)
                changed['cross_platform_staging'] = value
                with self.subTest(surface=validator.__name__, staging=value):
                    rows = validator.queue_rows(changed)
                    self.assertEqual(len(rows), 7)
                    self.assertTrue(all(r['pillar'] == 'CH1' for r in rows))
                changed = copy.deepcopy(original)
                changed['seven_day_pre_staged_queue']['days'] = value
                with self.subTest(surface=validator.__name__, days=value):
                    rows = validator.queue_rows(changed)
                    self.assertEqual(len(rows), 21)
                    self.assertFalse(any(r['pillar'] == 'CH1' for r in rows))
                    self.assertTrue(validator._queue_failures(changed))

    def test_the_rendered_page_states_the_locks(self):
        page = gate.render_four_pillar_markdown(self.card)
        for needle in ("publish_authorized=false",
                       "automated_direct_youtube_push_allowed=false",
                       "trading_finance_access=false"):
            self.assertIn(needle, page)
        self.assertIn("THEME ONLY", page)


class BoundedRetryResilienceTests(unittest.TestCase):
    """A local script must retry reads within a budget and never retry writes."""

    def test_the_envelope_is_bounded_and_read_only(self):
        envelope = gate.bounded_read_attempts()
        self.assertTrue(envelope["available"])
        self.assertTrue(envelope["read_retry_allowed"])
        self.assertGreater(envelope["max_read_attempts"], 1)
        self.assertLessEqual(envelope["max_read_attempts"],
                             gate.PREFLIGHT_MAX_READ_ATTEMPTS)

    def test_writes_and_financial_operations_are_never_retried(self):
        envelope = gate.bounded_read_attempts()
        self.assertIs(envelope["writes_retried"], False)
        self.assertIs(envelope["financial_retried"], False)

    def test_the_preflight_reports_the_retry_check_as_a_pass(self):
        slot = json.loads((ROOT / "config/ch1-youtube-launch-schedule.json")
                          .read_text("utf-8"))["slots"][0]
        check = gate.preflight_slot(slot, ROOT)["checks"]["retry_resilience"]
        self.assertEqual(check["state"], "PASS")
        self.assertGreater(check["max_read_attempts"], 1)

    def test_both_invocation_styles_agree(self):
        """Script mode previously failed the autopilot import and blocked every slot."""
        script = ROOT / "scripts" / "ch1_launch_schedule_gate.py"
        direct = subprocess.run([sys.executable, str(script), "--scorecard",
                                 "--summary-only"], cwd=ROOT, capture_output=True,
                                text=True, timeout=120)
        module = subprocess.run([sys.executable, "-m", "scripts.ch1_launch_schedule_gate",
                                 "--scorecard", "--summary-only"], cwd=ROOT,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(direct.returncode, 0, direct.stderr)
        self.assertEqual(module.returncode, 0, module.stderr)
        self.assertEqual(direct.stdout, module.stdout)
        self.assertIn("OWNER_REVIEW_SCORECARD OK", direct.stdout)


class FourPillarRunbookDriftTests(unittest.TestCase):
    """The committed four-pillar page must equal a fresh render."""

    RUNBOOK = ROOT / "docs" / "CH1-YOUTUBE-LAUNCH-RUNBOOK.md"

    def test_the_runbook_carries_the_four_pillar_section(self):
        body = self.RUNBOOK.read_text("utf-8")
        self.assertIn("## 9. Four-Pillar Pre-Staged Package", body)
        self.assertIn("| Pillar | Lang | Days | READY |", body)

    def test_the_committed_page_matches_a_fresh_render(self):
        body = self.RUNBOOK.read_text("utf-8")
        fresh = gate.render_four_pillar_markdown(
            gate.build_four_pillar_scorecard(ROOT))
        wanted = [ln for ln in fresh.splitlines()
                  if ln.startswith("| ") or ln.startswith("**Gate:**")]
        missing = [ln for ln in wanted if ln not in body]
        self.assertEqual(missing, [], "runbook four-pillar page is stale")

    def test_the_runbook_does_not_claim_ch2_is_ready(self):
        body = self.RUNBOOK.read_text("utf-8")
        self.assertIn("CH2 is `PRODUCTION_GATE`", body)
        self.assertIn("R-HASH", body)


# ---------------------------------------------------------------------------
# FILE 04 Section E4 (RULE 9/33): gate-derived publish authority.
#
# These tests pin the exact semantic the Owner ordered on 2026-11-20: the
# static publish_authorized=false lock is deleted, and publish_authorized is
# now a DERIVED value. It can only be true when the config explicitly claims the
# slot AND a fresh, Ed25519-signed Owner consent exists for that exact slot with
# matching asset hashes. Without that proof, every path stays fail-closed.
# Nothing here performs or authorizes an upload, a delete, or a wipe.
# ---------------------------------------------------------------------------
class GateDerivedPublishAuthorityTests(unittest.TestCase):
    @staticmethod
    def _fake_root(directory: Path, *, claim_slots: list[str]) -> Path:
        """A throwaway root with the committed config, optionally claiming slots."""
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "config").mkdir(parents=True, exist_ok=True)
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text(encoding="utf-8"))
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text(encoding="utf-8"))
        for slot in schedule["slots"]:
            if slot["slot_id"] in claim_slots:
                slot["publish_authorized"] = True
        (directory / gate.SCHEDULE_REL).write_text(json.dumps(schedule, indent=2), encoding="utf-8")
        (directory / gate.ASSETS_REL).write_text(json.dumps(assets, indent=2), encoding="utf-8")
        return directory

    def _consent_kwargs(self, owner: "_SignedOwner") -> dict:
        return {
            "consent_path": owner.consent,
            "owner_pubkey_path": owner.public_key,
            "consent_signature_path": owner.signature,
        }

    def test_committed_config_rests_fully_unauthorized(self) -> None:
        report, failures = gate.run_gate(ROOT)
        self.assertEqual(failures, [])
        self.assertIs(report["publish_authorized"], False)
        self.assertEqual(report["slots_gate_authorized"], [])
        self.assertTrue(all(v is False for v in report["slot_publish_authorized"].values()))
        self.assertEqual(report["permission_model"], "gate_derived_per_slot (FILE 04 Section E4)")
        self.assertEqual(report["state"], "LAUNCH_KIT_VERIFIED_OWNER_APPLY_PENDING")

    def test_config_claiming_true_without_any_proof_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = self._fake_root(Path(tmp) / "root", claim_slots=[UPLOAD_SLOT])
            report, failures = gate.run_gate(fake)
        self.assertFalse(report["ok"])
        self.assertIs(report["publish_authorized"], False)
        self.assertTrue(any(UPLOAD_SLOT in f for f in failures), failures)
        self.assertEqual(report["slots_gate_authorized"], [])

    @unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
    def test_valid_signature_from_unpinned_test_key_cannot_authorize_slot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = self._fake_root(Path(tmp) / "root", claim_slots=[UPLOAD_SLOT])
            owner = _SignedOwner(Path(tmp) / "owner")
            report, failures = gate.run_gate(fake, **self._consent_kwargs(owner))
        self.assertTrue(failures)
        self.assertIs(report["publish_authorized"], False)
        self.assertEqual(report["slots_gate_authorized"], [])
        self.assertFalse(report["slot_publish_authorized"][UPLOAD_SLOT])

    @unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
    def test_consent_scoped_to_another_slot_does_not_authorize(self) -> None:
        other = "S05_NEW"
        with tempfile.TemporaryDirectory() as tmp:
            fake = self._fake_root(Path(tmp) / "root", claim_slots=[UPLOAD_SLOT])
            slot = _slot()
            doc = _consent_document(
                slot_ids=[other],
                per_slot_sha256={other: "0" * 64},
                per_slot_thumbnail_sha256={other: slot["v3_thumbnail"]["sha256"]},
            )
            owner = _SignedOwner(Path(tmp) / "owner", doc)
            report, failures = gate.run_gate(fake, **self._consent_kwargs(owner))
        self.assertIs(report["publish_authorized"], False)
        self.assertTrue(failures)
        self.assertEqual(report["slots_gate_authorized"], [])

    @unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
    def test_config_claim_unverified_while_consented_slot_is_authorized_but_gate_blocked(self) -> None:
        # Both S04_NEW and S05_NEW are claimed, but consent covers only S04_NEW:
        # the unclaimed-but-configured S05_NEW fails the whole gate closed.
        with tempfile.TemporaryDirectory() as tmp:
            fake = self._fake_root(Path(tmp) / "root", claim_slots=[UPLOAD_SLOT, "S05_NEW"])
            owner = _SignedOwner(Path(tmp) / "owner")  # consents to UPLOAD_SLOT only
            report, failures = gate.run_gate(fake, **self._consent_kwargs(owner))
        self.assertIs(report["publish_authorized"], False)
        self.assertFalse(report["ok"])
        self.assertTrue(any("S05_NEW" in f for f in failures), failures)

    @unittest.skipIf(_openssl() is None, "openssl binary is required for Ed25519 consent proofs")
    def test_expired_consent_keeps_the_gate_closed(self) -> None:
        past = _dt.now(_tz.utc) - _td(days=2)
        with tempfile.TemporaryDirectory() as tmp:
            fake = self._fake_root(Path(tmp) / "root", claim_slots=[UPLOAD_SLOT])
            owner = _SignedOwner(Path(tmp) / "owner", _consent_document(now=past))
            report, failures = gate.run_gate(fake, **self._consent_kwargs(owner))
        self.assertIs(report["publish_authorized"], False)
        self.assertIs(report["ok"], False)
        self.assertEqual(report["slots_gate_authorized"], [])

    def test_boundaries_may_not_carry_a_publish_key_at_all(self) -> None:
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text(encoding="utf-8"))
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text(encoding="utf-8"))
        bad = copy.deepcopy(schedule)
        bad["boundaries"]["publish_authorized"] = False  # even a false lock is gone (RULE 33)
        self.assertIn("schedule boundary overclaim detected", gate.validate_schedule(bad, assets))

    def test_slot_publish_authorized_must_be_an_explicit_boolean(self) -> None:
        schedule = json.loads((ROOT / gate.SCHEDULE_REL).read_text(encoding="utf-8"))
        assets = json.loads((ROOT / gate.ASSETS_REL).read_text(encoding="utf-8"))
        bad = copy.deepcopy(schedule)
        bad["slots"][0]["publish_authorized"] = "yes"
        self.assertTrue(any("explicit boolean" in f for f in gate.validate_schedule(bad, assets)))

    def test_scorecards_derive_false_without_consent(self) -> None:
        card = gate.build_scorecard(ROOT)
        four = gate.build_four_pillar_scorecard(ROOT)
        self.assertIs(card["publish_authorized"], False)
        self.assertIs(four["publish_authorized"], False)
