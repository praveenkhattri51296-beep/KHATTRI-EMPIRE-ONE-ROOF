import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from autopilot.command_gate import CommandRejected, OperatorCommandGate

ROOT = Path(__file__).resolve().parents[1]


class OperatorCommandGateTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 12, 20, 0, tzinfo=timezone.utc)
        self.gate = OperatorCommandGate()

    def command(self, **changes):
        command = {
            "id": "cmd-safe-cycle-0001",
            "action": "safe_cycle",
            "issued_at": (self.now - timedelta(seconds=5)).isoformat(),
            "expires_at": (self.now + timedelta(minutes=5)).isoformat(),
            "expected": {"external_publish": False},
            "payload": {},
        }
        command.update(changes)
        return command

    def test_exact_fresh_fail_closed_command_is_claimed_once(self):
        claimed = self.gate.claim(self.command(), now=self.now)
        self.assertEqual(claimed["action"], "safe_cycle")
        self.assertEqual(claimed["expected"], {"external_publish": False})
        with self.assertRaisesRegex(CommandRejected, "replay"):
            self.gate.claim(self.command(), now=self.now)

    def test_publish_cloud_laptop_and_payload_actions_are_not_available(self):
        for action in ("publish", "upload", "drive_write", "laptop_install", "trade",
                       "auto_delete", "activate_rules", "sync_rules"):
            with self.subTest(action=action), self.assertRaises(CommandRejected):
                self.gate.claim(self.command(id=f"cmd-rejected-{action}-0001", action=action), now=self.now)
        with self.assertRaisesRegex(CommandRejected, "no payload"):
            self.gate.claim(self.command(id="cmd-payload-rejected-0001", payload={"slug": "x"}), now=self.now)

    def test_stale_long_future_and_state_drift_commands_fail(self):
        cases = [
            self.command(id="cmd-expired-command-0001", expires_at=(self.now - timedelta(seconds=1)).isoformat()),
            self.command(id="cmd-too-long-command-0001", expires_at=(self.now + timedelta(minutes=11)).isoformat()),
            self.command(id="cmd-future-command-0001", issued_at=(self.now + timedelta(minutes=3)).isoformat(), expires_at=(self.now + timedelta(minutes=4)).isoformat()),
            self.command(id="cmd-state-drift-command-0001", expected={"external_publish": True}),
        ]
        for command in cases:
            with self.subTest(command=command["id"]), self.assertRaises(CommandRejected):
                self.gate.claim(command, now=self.now)

    def test_exact_boolean_and_string_action_are_required(self):
        for invalid in (0, "false", None, [], {}):
            with self.subTest(expected=invalid), self.assertRaises(CommandRejected):
                self.gate.claim(self.command(expected={"external_publish": invalid}), now=self.now)
        for invalid in ([], {}, 0, None):
            with self.subTest(action=invalid), self.assertRaises(CommandRejected):
                self.gate.claim(self.command(action=invalid), now=self.now)

    def test_live_claims_are_not_evicted_at_capacity(self):
        original = self.command(id="cmd-original-replay-0001")
        self.gate.claim(original, now=self.now)
        for index in range(999):
            self.gate.claim(self.command(id=f"cmd-bounded-entry-{index:04d}"), now=self.now)
        with self.assertRaisesRegex(CommandRejected, "ledger full"):
            self.gate.claim(self.command(id="cmd-extra-entry-0001"), now=self.now)
        with self.assertRaisesRegex(CommandRejected, "replay"):
            self.gate.claim(original, now=self.now)
        later = self.now + timedelta(minutes=6)
        fresh = self.command(id="cmd-fresh-after-expiry-0001", issued_at=later.isoformat(),
                             expires_at=(later + timedelta(minutes=1)).isoformat())
        self.gate.claim(fresh, now=later)
        with self.assertRaisesRegex(CommandRejected, "expired"):
            self.gate.claim(original, now=later)

    def test_clock_rollback_cannot_revive_a_pruned_command(self):
        original = self.command(id="cmd-clock-rollback-original")
        self.gate.claim(original, now=self.now)
        later = self.now + timedelta(minutes=6)
        fresh = self.command(id="cmd-clock-rollback-forward", issued_at=later.isoformat(),
                             expires_at=(later + timedelta(minutes=1)).isoformat())
        self.gate.claim(fresh, now=later)
        with self.assertRaisesRegex(CommandRejected, "clock moved backwards"):
            self.gate.claim(original, now=self.now + timedelta(minutes=1))

    def test_contract_excludes_retired_remote_bridge(self):
        contract = json.loads((ROOT / "config/operator-command-contract.json").read_text(encoding="utf-8"))
        self.assertEqual(contract["allowed_actions"], ["safe_cycle"])
        self.assertFalse(contract["transport"]["google_drive_mailbox"])
        self.assertFalse(contract["transport"]["oauth"])
        self.assertFalse(contract["transport"]["laptop_scheduled_task"])
        self.assertFalse(contract["safe_cycle"]["external_publish"])
        self.assertFalse(contract["safe_cycle"]["cloud_mutation"])
        self.assertFalse(contract["safe_cycle"]["credential_access"])
        self.assertFalse(contract["safe_cycle"]["permanent_deletion"])
        self.assertIn("Babloo or retired-channel upload paths", contract["rejected_legacy_features"])
        rows = {row.get("row"): row for row in contract["ecosystem_index"]["unverified_or_stale"]}
        self.assertEqual(rows["B1"]["drive_id"], "1Oy3l5KJ-3J5jN7uRI7pgxTrxu8D5uBF8")
        self.assertFalse(rows["B1"]["resolves"])
        self.assertEqual(rows["B1"]["canonical_id"], "153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ")
        self.assertEqual(rows["B2"]["drive_id"], "153apZwoAoIuR6vneJrMHz2_BAAUuNLpJ")
        self.assertTrue(rows["B2"]["resolves"])
        self.assertNotEqual(rows["B1"]["drive_id"], rows["B2"]["drive_id"])
        self.assertEqual(rows["B2"]["retired_ids"][0]["id"], rows["B1"]["drive_id"])

    def test_repo_and_kit_use_same_file04_home_without_copying_rules(self):
        contract_path = ROOT / "config/operator-command-contract.json"
        index = json.loads(contract_path.read_text(encoding="utf-8"))["ecosystem_index"]
        self.assertEqual(ROOT / index["parity"]["repo_config"], contract_path)
        self.assertTrue((ROOT / index["parity"]["repo_doc"]).is_file())
        doc = index["canonical_source_of_truth"]["owner_rules_document"]
        file_url = f"https://drive.google.com/file/d/{doc['drive_file_id']}/view"
        folder_url = f"https://drive.google.com/drive/folders/{doc['drive_folder_id']}"
        for name in ("README.md", index["parity"]["repo_doc"],
                     "kit-source-v11.23/README-START-HERE-V11.txt"):
            with self.subTest(name=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertEqual(text.count(file_url), 1)
                self.assertEqual(text.count(folder_url), 1)
        self.assertEqual(len({doc["drive_folder_id"], doc["archive_folder_id"],
                              doc["drive_file_id"]}), 3)
        self.assertTrue(index["locks"]["second_file_04_forbidden"])
        self.assertTrue(index["locks"]["delete_off"])
        self.assertTrue(index["locks"]["dropbox_write_forbidden"])

    def test_single_v1_home_keeps_historical_kit_receipts_out_of_active_navigation(self):
        contract = json.loads((ROOT / "config/operator-command-contract.json").read_text(encoding="utf-8"))
        index = contract["ecosystem_index"]
        rules = index["canonical_source_of_truth"]["owner_rules_document"]
        homes = [row for row in index["vaults"] if row["drive_id"] == "1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0"]
        self.assertEqual(len(homes), 1)
        home, = homes
        self.assertEqual(home["row"], rules["home_vault_row"])
        self.assertEqual(home["status"], "CANONICAL_V1_HOME_UPDATE_HOLD")
        self.assertTrue(home["fail_closed"])
        self.assertNotIn("holds", home)
        self.assertFalse(any(key.startswith("current_kit_") for key in home))
        self.assertTrue(home["historical_root_inventory"])
        self.assertNotEqual(home["historical_kit_v11_1"]["zip_drive_id"],
                            home["historical_kit_v11_2"]["zip_drive_id"])

    def test_unified_guardrails_is_an_exact_id_reference_and_not_an_authority(self):
        contract = json.loads((ROOT / "config/operator-command-contract.json").read_text(encoding="utf-8"))
        index = contract["ecosystem_index"]
        source = index["owner_rules_references"]["unified_guardrails"]
        active = index["canonical_source_of_truth"]["owner_rules_document"]
        self.assertEqual(source["drive_file_id"], "1M4bAKZOnq6TSz3wah0e34iZD9sWbd18GMyABtz5WclE")
        self.assertNotEqual(source["drive_file_id"], active["drive_file_id"])
        self.assertEqual(source["state"], "REFERENCE_ONLY_REVIEW_HOLD")
        self.assertRegex(source["observed_text_export_sha256"], r"^[0-9a-f]{64}$")
        self.assertNotIn("body", source)
        self.assertFalse(source["authorizes_actions"])
        self.assertEqual(contract["allowed_actions"], ["safe_cycle"])
        self.assertTrue(index["locks"]["delete_off"])
        self.assertFalse(index["boundaries"]["authorizes_publish"])

    def test_operator_contract_reports_guarded_upload_source_truthfully(self):
        contract = json.loads((ROOT / "config/operator-command-contract.json").read_text(encoding="utf-8"))
        reality = contract["ecosystem_index"]["ch1_live_auto_reality"]
        source = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertTrue(reality["repository_contains_publish_call"])
        self.assertEqual(reality["main_py_mode"], "DRY_RUN_PLAN_PLUS_GUARDED_NETWORK_UPLOAD_EXECUTOR_PRESENT")
        self.assertIn("def execute_ch1_upload(", source)
        self.assertIn("def _start_resumable_session(", source)
        self.assertIn("not execution evidence", reality["honest_status_until_then"])
        self.assertEqual(reality["owner_key_gate"], "SOURCE_TRUSTED_PUBLIC_KEY_PRESENT_NO_LIVE_CONSENT")
        self.assertIn("interactive", reality["honest_status_until_then"])
        self.assertFalse(reality["owner_order_claim_effective_for_runtime"])
        self.assertFalse(contract["ecosystem_index"]["boundaries"]["authorizes_publish"])
        self.assertFalse(contract["ecosystem_index"]["platform_authority"]["CH1"]["publish_authorized"])

    def test_file04_hold_does_not_change_any_platform_authority(self):
        config = ROOT / "config"
        index = json.loads((config / "operator-command-contract.json").read_bytes())["ecosystem_index"]
        self.assertIn("FILE 04 v19 lines 24/25", index["ch1_live_auto_reality"]["what_remains_manual"])
        self.assertIn("line 32", index["ch1_live_auto_reality"]["what_remains_manual"])
        for pillar in ("CH1", "CH2", "Instagram", "Facebook"):
            with self.subTest(pillar=pillar):
                flags = index["platform_authority"][pillar]
                for flag in ("publish_authorized", "auto_upload_enabled", "scheduler_active"):
                    self.assertIs(flags[flag], False)
        for filename in ("unattended-safety-contract.json", "strict-line-progression.json"):
            self.assertIs(json.loads((config / filename).read_bytes())["boundaries"]["publish"], False)
        schedule = json.loads((config / "ch1-youtube-launch-schedule.json").read_bytes())
        self.assertIs(schedule["lifetime_guardrails"]["public_go_live_manual"], True)
        self.assertIs(next(slot["publish_authorized"] for slot in schedule["slots"]
                           if slot["slot_id"] == "S04_NEW"), False)
        activation_rule = index["platform_authority"]["activation_rule"]
        self.assertIn("GO alone does not flip flags", activation_rule)
        self.assertEqual(schedule["cross_platform_staging"]["activation_rule"], activation_rule)
        self.assertIn("not verified signed consent", schedule["truth"])


if __name__ == "__main__":
    unittest.main()
