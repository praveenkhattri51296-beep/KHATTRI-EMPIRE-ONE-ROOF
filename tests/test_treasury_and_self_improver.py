from __future__ import annotations

import unittest

from scripts import agent_hiring_board, autonomous_unlist_quorum, ch1_telegram_unlist_gate, empire_10x_quality_audit, empire_24x7_watchdog, empire_auto_advance_engine, empire_full_sync_audit, empire_supermax_gpu_team, owner_priority_loyalty_gate, sovereign_empire_vault_audit
from scripts import sovereign_treasury_ledger as treasury
from scripts import video_performance_self_improver as improver


class TreasuryAndSelfImproverTests(unittest.TestCase):
    def test_treasury_has_exact_100_unique_layers_and_zero_money_movement(self) -> None:
        audit = treasury.audit_vault_layers()
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["domain_count"], 10)
        self.assertEqual(audit["layer_count"], 100)
        self.assertEqual(audit["unique_layer_count"], 100)
        self.assertTrue(audit["safe_boundaries_enforced"])
        self.assertIs(audit["honesty_boundaries"]["auto_transfers_money"], False)

    def test_hash_chained_ledger_detects_tampering(self) -> None:
        entries: list[dict] = []
        treasury.append_entry(
            entries,
            timestamp_utc="2026-12-04T18:30:00Z",
            channel="CH1",
            category="ADSENSE_REVENUE",
            credit_paise=250000,
            note="CH1 payout",
        )
        treasury.append_entry(
            entries,
            timestamp_utc="2026-12-04T18:31:00Z",
            channel="CH1",
            category="TAX_RESERVE",
            debit_paise=75000,
            note="30% tax reserve",
        )
        ok_res = treasury.verify_ledger_chain(entries)
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["net_balance_paise"], 175000)

        entries[0]["credit_paise"] = 999999
        tampered = treasury.verify_ledger_chain(entries)
        self.assertFalse(tampered["ok"])
        self.assertIn("hash_chain_tamper", tampered["reason"])

    def test_self_improver_grades_masterpiece_and_stages_ghatiya_unlist_safely(self) -> None:
        batch = improver.evaluate_batch(
            [
                {"video_id": "v1", "title": "Dark Truth", "ctr_pct": 8.4, "avg_retention_pct": 52.0, "views": 12000},
                {"video_id": "v2", "title": "Slow Flop", "ctr_pct": 1.8, "avg_retention_pct": 19.5, "views": 2500},
                {"video_id": "v3", "title": "Fresh Upload", "ctr_pct": 2.0, "avg_retention_pct": 20.0, "views": 40},
            ]
        )
        self.assertEqual(batch["masterpieces"], 1)
        self.assertEqual(batch["underperformer_unlist_candidates"], 1)
        self.assertEqual(batch["unlist_queue"][0]["video_id"], "v2")
        self.assertIs(batch["honesty_boundaries"]["auto_unlist_live_youtube"], False)
        self.assertIs(batch["honesty_boundaries"]["requires_explicit_owner_unlist_approval"], True)

    def test_master_empire_vault_and_scale_specialists_wired(self) -> None:
        master = sovereign_empire_vault_audit.audit_all_vaults()
        self.assertTrue(master["ok"])
        self.assertEqual(master["pillar_count"], 6)
        self.assertGreaterEqual(master["total_defense_layers"], 170)
        self.assertTrue(master["all_enforcers_wired"])

        hiring = agent_hiring_board.evaluate()
        self.assertEqual(hiring["vetted_scale_specialists_ready"], 2)

    def test_telegram_1tap_unlist_and_separate_notifications(self) -> None:
        import tempfile
        from pathlib import Path

        item = {
            "video_id": "vid_9999",
            "title": "Weak Hook Test",
            "ctr_pct": 1.5,
            "avg_retention_pct": 18.0,
            "verdict": "UNDERPERFORMER_GHATIYA",
            "lessons": ["Tighten 15s hook"],
        }
        payload = ch1_telegram_unlist_gate.build_unlist_tap_payload("123456", item)
        self.assertIsNotNone(payload)
        self.assertIn("Unlist Karo", payload["reply_markup"]["inline_keyboard"][0][0]["text"])

        with tempfile.TemporaryDirectory() as td:
            res = ch1_telegram_unlist_gate.request_unlist_approval(
                "",
                "",
                item,
                state_path=Path(td) / "state.json",
                learnings_path=Path(td) / "learnings.json",
            )
            self.assertTrue(res["learning_saved"])
            self.assertTrue((Path(td) / "learnings.json").is_file())

        snap = empire_24x7_watchdog.collect_snapshot(skip_network=True)
        notes = empire_24x7_watchdog.build_separate_pillar_notifications(snap)
        self.assertEqual(len(notes), 2)
        self.assertTrue(any("Tight QC" in n for n in notes))
        self.assertTrue(any("170-Layer Vault" in n for n in notes))

    def test_200_team_workforce_and_autonomous_unlist_quorum(self) -> None:
        import tempfile
        from pathlib import Path

        hiring = agent_hiring_board.evaluate()
        self.assertEqual(hiring["total_empire_workforce"], 200)
        self.assertEqual(hiring["effective_ready_roster"], 36)

        with tempfile.TemporaryDirectory() as td:
            res = autonomous_unlist_quorum.run_quorum_batch(
                [
                    {
                        "video_id": "v_flop",
                        "title": "Mature Low Performer",
                        "views": 1800,
                        "age_hours": 96,
                        "ctr_pct": 1.8,
                        "avg_retention_pct": 17.0,
                        "campaign_locked": False,
                    },
                    {
                        "video_id": "v_fresh",
                        "title": "Brand New Video",
                        "views": 500,
                        "age_hours": 12,
                        "ctr_pct": 1.8,
                        "avg_retention_pct": 17.0,
                        "campaign_locked": False,
                    },
                ],
                learnings_path=Path(td) / "learnings.json",
            )
            self.assertEqual(res["auto_unlisted_count"], 1)
            self.assertEqual(res["kept_public_count"], 1)
            self.assertIn("Bhai ho gaya", res["notifications"][0])
            self.assertIs(res["boundaries"]["permanent_delete_allowed"], False)
            self.assertIs(res["boundaries"]["stalls_auto_publish"], False)

    def test_10x_theme_quality_standards_cover_all_5_channels(self) -> None:
        audit = empire_10x_quality_audit.audit_10x_standards()
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["channels_audited"], 5)
        for ch in ("CH1", "CH2", "CH3", "Instagram", "Facebook"):
            self.assertTrue(audit["channels"][ch]["engine_wired"])
            self.assertEqual(audit["channels"][ch]["loudness_lufs"], -14)

    def test_empire_full_tight_sync_75_of_75_across_all_channels(self) -> None:
        sync = empire_full_sync_audit.evaluate()
        self.assertTrue(sync["ok"])
        self.assertEqual(sync["tight_sync_score"], "75/75")
        self.assertEqual(sync["allocated_crew_sum"], 200)
        self.assertEqual(sync["workforce_policy_total"], 200)
        self.assertTrue(sync["vault_100_and_170_ok"])
        self.assertTrue(sync["quality_10x_5ch_ok"])
        for ch in ("CH1", "CH2", "CH3", "Instagram", "Facebook"):
            self.assertTrue(sync["channels"][ch]["all_strict_wired"])

    def test_supermax_gpu_team_covers_all_5_channels_respecting_gates(self) -> None:
        rep = empire_supermax_gpu_team.evaluate()
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["nvenc_60fps_wired_channels"], 5)
        self.assertIs(rep["honesty_boundaries"]["bypasses_rule_40_or_owner_gates"], False)
        self.assertIs(rep["honesty_boundaries"]["authorizes_publish"], False)

    def test_empire_auto_advance_passes_all_machine_gates(self) -> None:
        adv = empire_auto_advance_engine.evaluate()
        self.assertTrue(adv["ok"])
        self.assertEqual(adv["owner_loyalty"], "100%_OWNER_KHATTRI_PRIORITY_LOCKED")
        self.assertEqual(adv["machine_gates"]["tight_sync_score"], "75/75")
        self.assertEqual(adv["machine_gates"]["supermax_60fps_channels"], 5)
        self.assertTrue(adv["machine_gates"]["instagram_airgap_clean"])
        self.assertIs(adv["honesty_boundaries"]["forges_human_approvals_or_secrets"], False)
        self.assertIs(adv["honesty_boundaries"]["authorizes_publish"], False)

    def test_owner_khattri_priority_and_loyalty_charter_locked(self) -> None:
        res = owner_priority_loyalty_gate.evaluate()
        self.assertTrue(res["ok"])
        self.assertEqual(res["supreme_owner"], "KHATTRI")
        self.assertEqual(res["loyalty_state"], "100%_OWNER_KHATTRI_PRIORITY_LOCKED")
        self.assertTrue(all(res["checks"].values()))

    def test_ch2_telegram_clip_gate_request_clip_requires_existing_file_and_creds(self) -> None:
        from scripts import ch2_telegram_clip_gate

        self.assertEqual(ch2_telegram_clip_gate.main(["--request-clip", "/nonexistent/sample.mp4"]), 1)

    def test_ch2_telegram_clip_gate_compact_callback_under_64_bytes_and_unlocks_autonomy(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from scripts import ch2_telegram_clip_gate

        sample_sha = "a" * 64
        sent_payloads: list[dict] = []

        def fake_call(token: str, method: str, payload: dict):
            if method == "sendMessage":
                sent_payloads.append(payload)
                return {"ok": True, "result": {"message_id": 101}}
            if method == "getUpdates":
                cb = sent_payloads[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
                return {
                    "ok": True,
                    "result": [{
                        "update_id": 1,
                        "callback_query": {
                            "id": "cb1",
                            "from": {"id": 123456},
                            "message": {"chat": {"id": "123456"}},
                            "data": cb,
                        },
                    }],
                }
            if method == "answerCallbackQuery":
                return {"ok": True, "result": True}
            return None

        with tempfile.TemporaryDirectory() as td:
            state_path = Path(td) / "ch2-clip-approvals.json"
            with (
                patch.object(ch2_telegram_clip_gate, "STATE_PATH", state_path),
                patch.object(ch2_telegram_clip_gate, "_telegram_call", side_effect=fake_call),
            ):
                ok = ch2_telegram_clip_gate.request_clip_approval(
                    "123456:ABCdef_1234567890",
                    "123456",
                    clip_sha256=sample_sha,
                    episode="tb-s01e01",
                    clip_seconds=35,
                    drive_or_file_reference="tb-s01e01-sample-clip.mp4",
                )
                self.assertTrue(ok)
                buttons = sent_payloads[0]["reply_markup"]["inline_keyboard"][0]
                for btn in buttons:
                    self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)
                changed = ch2_telegram_clip_gate.poll_clip_approvals("123456:ABCdef_1234567890", "123456")
                self.assertEqual(changed, 1)
                self.assertTrue(ch2_telegram_clip_gate.autonomy_unlocked())
                self.assertTrue(ch2_telegram_clip_gate.is_clip_approved(sample_sha))


if __name__ == "__main__":
    unittest.main()
