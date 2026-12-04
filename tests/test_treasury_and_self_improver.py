from __future__ import annotations

import unittest

from scripts import agent_hiring_board, ch1_telegram_unlist_gate, empire_24x7_watchdog, sovereign_empire_vault_audit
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


if __name__ == "__main__":
    unittest.main()
