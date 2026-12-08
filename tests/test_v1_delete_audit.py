import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from scripts import v1_delete_audit as audit


class V1DeleteAuditTests(unittest.TestCase):
    def setUp(self):
        self.operator = json.loads((audit.ROOT / audit.CONTRACT).read_bytes())
        self.policy = json.loads((audit.ROOT / audit.RETENTION).read_bytes())
        self.pin = self.operator["ecosystem_index"]["canonical_source_of_truth"]["owner_rules_document"]
        self.export = b"Synthetic V1 Master audit input, never a live grant."
        self.pin.update(export_size_bytes=len(self.export), export_sha256=hashlib.sha256(self.export).hexdigest())
        self.master = {"id": self.pin["drive_file_id"], "parents": [self.pin["drive_parent_id"]],
                       "name": self.pin["name"], "mime_type": audit.DOC, "trashed": False}
        route = self.policy["section_17_audit"]["delete_folder"]
        self.folder = {"id": route["id"], "parents": [route["parent_id"]], "name": "Delete",
                       "mime_type": audit.FOLDER, "trashed": False}
        self.now = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
        self.inventory = {"source_export_sha256": self.pin["export_sha256"], "delete_folder_id": route["id"],
                          "complete_for_scope": True, "observed_at_utc": self.now.isoformat(),
                          "protected_ids": ["fixture_active"], "disposable_versions": {}}

    def candidate(self, item_id="fixture_temp", name="orphan.tmp", **extra):
        digest = "a" * 64
        self.inventory["disposable_versions"][item_id] = {
            "version": "7", "sha256": digest, "unreferenced": True, "kind": "owned_disposable_scratch",
        }
        return {"id": item_id, "parents": [self.folder["id"]], "name": name, "version": "7",
                "sha256": digest, "mime_type": "application/octet-stream", "trashed": False, **extra}

    def run_audit(self, items, **overrides):
        operands = {"master": self.master, "exported": self.export, "delete_folder": self.folder,
                    "inventory": self.inventory, "items": items, "now_utc": self.now}
        report = audit.audit_items(self.operator, self.policy, **(operands | overrides))
        self.assertIs(report["mutation_authorized"], False)
        return report

    def test_actual_checked_in_policy_mirrors_and_build_input_are_present(self):
        result = audit.check_config()
        self.assertEqual(result["state"], "SECTION_17_CONFIG_SYNCED")
        self.assertIs(result["live_readiness_verified"], False)
        self.assertIs(result["mutation_authorized"], False)
        self.assertEqual(self.policy["section_17_audit"]["delete_folder"]["id"], "19SRTEJbSo1b6XaZV_KYZmIAZU5MFSCzy")
        from tools.build_laptop_kit import MIRRORED_POLICY_RELS
        self.assertIn(audit.RETENTION, MIRRORED_POLICY_RELS)

    @staticmethod
    def _config_fixture(root, overrides=None):
        overrides = overrides or {}
        for name in (audit.CONTRACT, audit.RETENTION):
            raw = overrides[name] if name in overrides else (audit.ROOT / name).read_bytes()
            for prefix in ("", "kit-source-v11.23/app"):
                path = root / prefix / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)

    def test_mirror_drift_has_no_green_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            self._config_fixture(root)
            copy = root / "kit-source-v11.23/app" / audit.RETENTION
            copy.write_bytes(copy.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "mirror_drift"):
                audit.check_config(root)

    def test_identical_mirrors_refuse_duplicate_json_fields(self):
        for config, pinned, conflicting in (
            (audit.CONTRACT, b'"delete_off": true', b'"delete_\\u006fff": false'),
            (audit.RETENTION, b'"authorizes_move_or_delete": false', b'"authorizes_move_or_delete": true'),
        ):
            with self.subTest(config=config), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                raw = (audit.ROOT / config).read_bytes()
                self.assertEqual(raw.count(pinned), 1)
                ambiguous = raw.replace(pinned, conflicting + b", " + pinned, 1)
                # Last-wins decoding hides this conflict, even with exact mirror parity.
                self.assertEqual(json.loads(ambiguous), json.loads(raw))
                self._config_fixture(root, {config: ambiguous})
                with self.assertRaisesRegex(ValueError, "duplicate_config_field"):
                    audit.check_config(root)

    def test_identical_mirrors_refuse_non_json_constants(self):
        raw = (audit.ROOT / audit.RETENTION).read_bytes().lstrip()
        self.assertTrue(raw.startswith(b"{"))
        for literal in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(literal=literal), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                invalid = b'{"fixture_extra": ' + literal + b", " + raw[1:]
                self._config_fixture(root, {audit.RETENTION: invalid})
                with self.assertRaisesRegex(ValueError, "non_json_config_constant"):
                    audit.check_config(root)

    def test_config_sync_verdict_never_implies_readiness_or_authorization(self):
        """`ok` means the two checked-in contracts agree -- nothing more.

        Added with the 2026-12-08 fix that gave check_config() a standard `ok`
        key. The protections that matter here stay exactly as they were: this
        gate must never claim live readiness and must never authorize a delete.
        """
        result = audit.check_config()
        self.assertTrue(result["ok"])
        self.assertFalse(result["live_readiness_verified"])
        self.assertFalse(result["mutation_authorized"])
        self.assertEqual(result["mode"], "METADATA_REVIEW_ONLY")

    def test_canonical_active_and_protected_lookalikes_never_pass(self):
        keep = [self.candidate(self.master["id"], "renamed.tmp"),
                self.candidate("fixture_active", "safe-looking.tmp"),
                self.candidate("fixture_release", "kit.ZIP ."),
                self.candidate("fixture_checksum", "SHA256-current.txt"),
                self.candidate("fixture_legacy", "legacy.docx"),
                self.candidate("fixture_vault", "safe-looking.tmp", protected=True),
                self.candidate("fixture_money", "Trading memo.txt")]
        prior = self.operator["ecosystem_index"]["owner_rules_references"]["previous_double_click_master"]
        keep.append(self.candidate(prior["drive_file_id"], "not-an-archive.tmp"))
        out_of_scope = self.candidate("fixture_d_drive", "D:\\protected.tmp")
        report = self.run_audit(keep + [out_of_scope, self.candidate()])
        self.assertEqual(report["counts"], {"AUDIT_READY": 1, "PROTECTED_KEEP": len(keep), "SCOPED_WAIT": 1})
        for row in keep:
            self.assertNotIn(row["name"], json.dumps(report))

    def test_existing_retention_names_and_indexed_archives_override_disposable_claims(self):
        archive = next(v["historical_kit_v11_1"] for v in self.operator["ecosystem_index"]["vaults"]
                       if "historical_kit_v11_1" in v)
        rows = [self.candidate("fixture_inbox", "Mobile Uploads candidate.tmp"),
                self.candidate("fixture_finance", "Bank statement.txt"),
                self.candidate(archive["sha256_file_drive_id"], "ordinary-note.tmp"),
                self.candidate("fixture_disposable")]
        self.assertEqual([row["state"] for row in self.run_audit(rows)["items"]],
                         ["PROTECTED_KEEP", "PROTECTED_KEEP", "PROTECTED_KEEP", "AUDIT_READY"])

    def test_bad_protection_config_is_not_a_review_pass(self):
        self.policy["cloud"]["protected_name_patterns"] = ["  "]
        with self.assertRaisesRegex(ValueError, "section_17_policy_drift"):
            self.run_audit([self.candidate()])

    def test_scope_wait_reenters_only_after_exact_fresh_item_proof(self):
        a = self.candidate("fixture_item_a", previous_state="HOLD", version="8")
        b = self.candidate("fixture_item_b", previous_state="READY", parents=["fixture_wrong_route"])
        other = self.candidate("fixture_other")
        self.assertEqual(self.run_audit([a, b, other])["counts"], {"AUDIT_READY": 1, "SCOPED_WAIT": 2})
        self.inventory["disposable_versions"][a["id"]]["version"] = "8"
        report = self.run_audit([a, b, other])
        self.assertEqual([r["state"] for r in report["items"]], ["AUDIT_READY", "SCOPED_WAIT", "AUDIT_READY"])
        self.assertEqual(self.run_audit([a, b, other]), report)

    def test_wrong_master_bytes_parent_object_or_folder_cannot_use_cached_ready(self):
        item = self.candidate(previous_state="AUDIT_READY")
        for override in (
            {"exported": b"x" * len(self.export)},
            {"master": {**self.master, "id": "fixture_same_title"}},
            {"master": {**self.master, "name": "Old display name"}},
            {"master": {**self.master, "parents": ["fixture_archive"]}},
            {"master": {**self.master, "trashed": True}},
            {"delete_folder": {**self.folder, "id": "fixture_same_folder"}},
            {"delete_folder": {**self.folder, "parents": ["fixture_wrong_root"]}},
            {"inventory": {**self.inventory, "complete_for_scope": False}},
            {"inventory": {**self.inventory, "observed_at_utc": (self.now - timedelta(minutes=16)).isoformat()}},
            {"inventory": {**self.inventory, "observed_at_utc": (self.now + timedelta(seconds=1)).isoformat()}},
        ):
            with self.subTest(override=next(iter(override))):
                self.assertEqual(self.run_audit([item], **override)["counts"], {"SCOPED_WAIT": 1})
        self.assertEqual(self.run_audit([item])["counts"], {"AUDIT_READY": 1})

    def test_duplicate_requires_distinct_exact_retained_copy_outside_queue(self):
        row = self.candidate()
        match = self.inventory["disposable_versions"][row["id"]]
        match.update(kind="exact_duplicate", retained_copy={"id": "fixture_keeper", "version": "2", "sha256": "b" * 64,
                                                            "retained_outside_delete_and_trash": True})
        self.assertEqual(self.run_audit([row])["counts"], {"SCOPED_WAIT": 1})
        match["retained_copy"]["sha256"] = row["sha256"]
        self.assertEqual(self.run_audit([row])["counts"], {"AUDIT_READY": 1})
        self.assertEqual(self.run_audit([row, row])["counts"], {"SCOPED_WAIT": 2})
        keeper = self.candidate("fixture_keeper")
        self.inventory["disposable_versions"].pop(keeper["id"])
        self.assertEqual(self.run_audit([row, keeper])["items"], [
            {"state": "SCOPED_WAIT", "reason": "retained_exact_copy_unverified"},
            {"state": "SCOPED_WAIT", "reason": "exact_disposable_proof_missing"},
        ])

    def test_retained_copy_cannot_also_be_disposable_in_another_batch(self):
        duplicate = self.candidate("fixture_duplicate")
        keeper = self.candidate("fixture_retained_copy")
        independent = self.candidate("fixture_independent")
        records = self.inventory["disposable_versions"]
        records[duplicate["id"]].update(kind="exact_duplicate", retained_copy={
            "id": keeper["id"], "version": keeper["version"], "sha256": keeper["sha256"],
            "retained_outside_delete_and_trash": True,
        })
        batch = [duplicate, independent]  # Keeper is in the same inventory, not this batch.
        self.assertEqual(self.run_audit(batch)["items"], [
            {"state": "SCOPED_WAIT", "reason": "retained_exact_copy_unverified"},
            {"state": "AUDIT_READY", "reason": "review_only_no_mutation"},
        ])
        # Reviewing the keeper in a separate batch cannot ignore the other
        # side of the same inventory contradiction.
        self.assertEqual(self.run_audit([keeper, independent])["items"], [
            {"state": "SCOPED_WAIT", "reason": "retained_exact_copy_unverified"},
            {"state": "AUDIT_READY", "reason": "review_only_no_mutation"},
        ])
        refreshed = self.now + timedelta(seconds=1)
        fresh_inventory = {**self.inventory, "observed_at_utc": refreshed.isoformat(),
                           "disposable_versions": {key: proof for key, proof in records.items() if key != keeper["id"]}}
        self.assertEqual(self.run_audit(batch, inventory=fresh_inventory, now_utc=refreshed)["counts"],
                         {"AUDIT_READY": 2})
        fresh_inventory["disposable_versions"] = {
            key: proof for key, proof in records.items() if key != duplicate["id"]
        }
        self.assertEqual(self.run_audit([keeper, independent], inventory=fresh_inventory, now_utc=refreshed)["counts"],
                         {"AUDIT_READY": 2})

    def test_inconsistent_versions_or_hashes_for_one_keeper_hold_only_its_dependents(self):
        first = self.candidate("fixture_duplicate_one")
        second = self.candidate("fixture_duplicate_two")
        independent = self.candidate("fixture_independent")
        records = self.inventory["disposable_versions"]
        retained = {"id": "fixture_shared_keeper", "version": "2", "sha256": first["sha256"],
                    "retained_outside_delete_and_trash": True}
        records[first["id"]].update(kind="exact_duplicate", retained_copy=retained)
        for version, digest in (("3", first["sha256"]), ("2", "b" * 64)):
            with self.subTest(version=version, differing_digest=digest != first["sha256"]):
                second["sha256"] = digest
                records[second["id"]].update(kind="exact_duplicate", sha256=digest,
                                              retained_copy={**retained, "version": version, "sha256": digest})
                # Both batches must agree that the shared retained-copy proof
                # is unresolved, without blocking unrelated proven scratch.
                for duplicate in (first, second):
                    self.assertEqual(self.run_audit([duplicate, independent])["items"], [
                        {"state": "SCOPED_WAIT", "reason": "retained_exact_copy_unverified"},
                        {"state": "AUDIT_READY", "reason": "review_only_no_mutation"},
                    ])

        # Consistent sharing of one proven keeper is fine on a fresh pass.
        second["sha256"] = first["sha256"]
        records[second["id"]].update(sha256=first["sha256"], retained_copy=dict(retained))
        refreshed = self.now + timedelta(seconds=1)
        fresh_inventory = {**self.inventory, "observed_at_utc": refreshed.isoformat()}
        self.assertEqual(self.run_audit([first, second, independent], inventory=fresh_inventory,
                                        now_utc=refreshed)["counts"], {"AUDIT_READY": 3})

    def test_malformed_copy_claim_cannot_create_a_conflict_for_another_item(self):
        duplicate = self.candidate("fixture_malformed_claim")
        other = self.candidate("fixture_other_item")
        record = self.inventory["disposable_versions"][duplicate["id"]]
        record.update(kind="exact_duplicate", retained_copy={
            "id": other["id"], "version": other["version"], "sha256": "b" * 64,
            "retained_outside_delete_and_trash": True,
        })
        self.assertEqual(self.run_audit([duplicate, other])["items"], [
            {"state": "SCOPED_WAIT", "reason": "retained_exact_copy_unverified"},
            {"state": "AUDIT_READY", "reason": "review_only_no_mutation"},
        ])

    def test_trash_age_uses_explicit_real_trash_time_strictly_over_90_days(self):
        row = self.candidate(trashed=True, created_at_utc="2000-01-01T00:00:00Z")
        boundary = self.now - timedelta(days=90)
        for value in (None, boundary.isoformat(), boundary.isoformat().replace("+00:00", "-00:00"),
                      self.now.isoformat(), (self.now + timedelta(days=1)).isoformat()):
            with self.subTest(value=value):
                self.assertEqual(self.run_audit([{**row, "trashed_at_utc": value}])["counts"], {"SCOPED_WAIT": 1})
        row["trashed_at_utc"] = (boundary - timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
        self.assertEqual(self.run_audit([row])["counts"], {"AUDIT_READY": 1})

    def test_a_mutation_flag_cannot_turn_this_review_into_an_executor(self):
        self.policy["section_17_audit"]["authorizes_move_or_delete"] = True
        with self.assertRaisesRegex(ValueError, "section_17_policy_drift"):
            self.run_audit([self.candidate()])
