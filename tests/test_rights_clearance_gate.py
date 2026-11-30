import hashlib, json, shutil, tempfile, unittest
from pathlib import Path
from scripts.rights_clearance_gate import evaluate, forbidden_keys

ROOT = Path(__file__).resolve().parents[1]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class RightsClearanceGateTests(unittest.TestCase):
    def test_privacy_key_walk_is_depth_independent_and_nonmutating(self):
        leaf = {"token": "synthetic", "safe": {"performer_email": "fixture"}}
        value = leaf
        for index in range(2000):
            value = {"nested": value} if index % 2 else [value]
        self.assertEqual(
            forbidden_keys(value, {"token", "performer_email"}),
            {"token", "performer_email"},
        )
        self.assertEqual(
            leaf, {"token": "synthetic", "safe": {"performer_email": "fixture"}}
        )
        self.assertEqual(forbidden_keys({"token": "fixture"}, set()), set())

    def test_missing_receipt_is_pending_not_clearance(self):
        report, fail = evaluate(ROOT)
        self.assertFalse(fail)
        self.assertEqual(report["state"], "PENDING")
        self.assertFalse(report["full_rights_cleared"])
        self.assertFalse(report["publish_authorized"])

    def make_root(self, temp):
        root = Path(temp)
        for rel in (
            "toonbaazi/production/rights-clearance-contract.json",
            "toonbaazi/production/episodes/tb-s01e01/active-selection.json",
        ):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, p)
        ev = root / "toonbaazi/output/tb-s01e01/evidence"
        ev.mkdir(parents=True)
        selection = json.loads(
            (
                root / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
            ).read_text()
        )
        categories = ["script", "visuals", "voices", "music", "sfx", "thumbnail"]
        assets = []
        items = []
        for cat in categories:
            aid = f"{cat}-01"
            h = sha(aid.encode())
            assets.append({"asset_id": aid, "category": cat, "sha256": h})
            basis = {
                "script": "owner_original",
                "visuals": "owner_original",
                "voices": "performer_consent",
                "music": "owner_original",
                "sfx": "recorded_original",
                "thumbnail": "owner_original",
            }[cat]
            item = {
                "asset_id": aid,
                "category": cat,
                "sha256": h,
                "basis": basis,
                "evidence_reference": f"owner-vault-ref-{cat}",
                "commercial_youtube": True,
                "intended_territory_covered": True,
                "derivative_use_allowed": True,
                "checked_at": "2026-11-13T00:00:00Z",
                "verifier_role": "policy_rights_reviewer",
            }
            if cat == "voices":
                item.update(
                    {
                        "exact_take_id": "take-01",
                        "performer_or_model_identity_reference": "consent-ref-identity",
                        "consent_or_model_license_reference": "consent-ref-scope",
                        "reference_voice_consent_required": False,
                        "reference_voice_consent_verified": False,
                    }
                )
            items.append(item)
        inventory = {"schema": 1, "episode": "tb-s01e01", "assets": assets}
        inv = ev / "final-inventory.json"
        inv.write_text(json.dumps(inventory))
        receipt = {
            "schema": 1,
            "episode": "tb-s01e01",
            "candidate_sha256": selection["active_script_sha256"],
            "categories": {c: True for c in categories},
            "final_inventory_path": "toonbaazi/output/tb-s01e01/evidence/final-inventory.json",
            "final_inventory_sha256": sha(inv.read_bytes()),
            "items": items,
        }
        (ev / "rights-clearance.json").write_text(json.dumps(receipt))
        return root, receipt

    def test_exact_inventory_and_commercial_evidence_can_verify_without_publish(self):
        with tempfile.TemporaryDirectory() as temp:
            root, _ = self.make_root(temp)
            report, fail = evaluate(root)
        self.assertFalse(fail)
        self.assertEqual(report["state"], "VERIFIED")
        self.assertEqual(report["items_verified"], 6)
        self.assertTrue(report["full_rights_cleared"])
        self.assertFalse(report["publish_authorized"])

    def test_inventory_gap_private_field_or_voice_consent_gap_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            root, receipt = self.make_root(temp)
            receipt["performer_email"] = "private@example.test"
            receipt["items"][2]["reference_voice_consent_required"] = True
            (
                root / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
            ).write_text(json.dumps(receipt))
            report, fail = evaluate(root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("forbidden private fields" in x for x in fail))
        self.assertTrue(any("reference consent unverified" in x for x in fail))
        self.assertEqual(report["state"], "BLOCKED")

    def test_reference_consent_declarations_require_real_booleans(self):
        for field in (
            "reference_voice_consent_required",
            "reference_voice_consent_verified",
        ):
            for value in (None, 0, 1, "false", "true", [], {}):
                with self.subTest(
                    field=field, value=value
                ), tempfile.TemporaryDirectory() as temp:
                    root, receipt = self.make_root(temp)
                    receipt["items"][2][field] = value
                    (
                        root
                        / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                    ).write_text(json.dumps(receipt))
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertFalse(report["full_rights_cleared"])
                    self.assertFalse(report["publish_authorized"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertTrue(
                        any("consent declarations must be boolean" in x for x in fail)
                    )

    def test_reference_consent_boolean_truth_table_preserves_publish_lock(self):
        for required in (False, True):
            for verified in (False, True):
                with self.subTest(
                    required=required, verified=verified
                ), tempfile.TemporaryDirectory() as temp:
                    root, receipt = self.make_root(temp)
                    receipt["items"][2].update(
                        reference_voice_consent_required=required,
                        reference_voice_consent_verified=verified,
                    )
                    (
                        root
                        / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                    ).write_text(json.dumps(receipt))
                    report, fail = evaluate(root)
                    self.assertEqual(report["ok"], not required or verified)
                    self.assertEqual(bool(fail), required and not verified)
                    self.assertFalse(report["publish_authorized"])

    def test_voice_evidence_references_cannot_be_empty_or_nonstrings(self):
        for field in (
            "exact_take_id",
            "performer_or_model_identity_reference",
            "consent_or_model_license_reference",
        ):
            for value in (None, False, 0, "", "   ", "\t", [], {}):
                with self.subTest(
                    field=field, value=value
                ), tempfile.TemporaryDirectory() as temp:
                    root, receipt = self.make_root(temp)
                    receipt["items"][2][field] = value
                    (
                        root
                        / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                    ).write_text(json.dumps(receipt))
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertFalse(report["full_rights_cleared"])
                    self.assertFalse(report["publish_authorized"])
                    self.assertTrue(
                        any("voice evidence references incomplete" in x for x in fail)
                    )

    def test_receipt_schema_requires_integer_not_boolean_or_float_alias(self):
        for value in (True, 1.0):
            with self.subTest(schema=value), tempfile.TemporaryDirectory() as temp:
                root, receipt = self.make_root(temp)
                receipt["schema"] = value
                (
                    root / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                ).write_text(json.dumps(receipt))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertFalse(report["full_rights_cleared"])
                self.assertFalse(report["publish_authorized"])
                self.assertTrue(fail)

    def test_malformed_receipt_shapes_return_blocked_without_traceback(self):
        cases = [("root", v) for v in (None, [], True, "receipt")]
        cases += [
            (key, v)
            for key in ("categories", "final_inventory_sha256")
            for v in (None, [], {}, True, 7)
        ]
        cases += [
            ("item." + key, v)
            for key in ("category", "sha256")
            for v in (None, [], {}, True, 7)
        ]
        for key, value in cases:
            with self.subTest(
                key=key, value=value
            ), tempfile.TemporaryDirectory() as temp:
                root, receipt = self.make_root(temp)
                if key == "root":
                    receipt = value
                elif key.startswith("item."):
                    receipt["items"][0][key[5:]] = value
                else:
                    receipt[key] = value
                path = (
                    root / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                )
                path.write_text(json.dumps(receipt))
                before = path.read_bytes()
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertFalse(report["full_rights_cleared"])
                self.assertFalse(report["publish_authorized"])
                self.assertTrue(fail)
                self.assertEqual(path.read_bytes(), before)

    def test_malformed_inventory_shapes_return_blocked_without_traceback(self):
        cases = [
            None,
            [],
            True,
            {"assets": None},
            {"assets": 7},
            {"assets": {}},
            {"assets": [{"asset_id": []}]},
            {"assets": [{"asset_id": {}}]},
        ]
        for value in cases:
            with self.subTest(inventory=value), tempfile.TemporaryDirectory() as temp:
                root, receipt = self.make_root(temp)
                folder = root / "toonbaazi/output/tb-s01e01/evidence"
                path = folder / "final-inventory.json"
                path.write_text(json.dumps(value))
                receipt["final_inventory_sha256"] = sha(path.read_bytes())
                (folder / "rights-clearance.json").write_text(json.dumps(receipt))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertFalse(report["full_rights_cleared"])
                self.assertFalse(report["publish_authorized"])
                self.assertTrue(fail)

    def test_ambiguous_nonfinite_and_deep_json_evidence_blocks(self):
        for surface in ("receipt", "inventory"):
            for kind in ("duplicate", "nan", "infinite", "overflow", "deep"):
                with self.subTest(
                    surface=surface, kind=kind
                ), tempfile.TemporaryDirectory() as temp:
                    root, receipt = self.make_root(temp)
                    folder = root / "toonbaazi/output/tb-s01e01/evidence"
                    path = folder / (
                        "rights-clearance.json"
                        if surface == "receipt"
                        else "final-inventory.json"
                    )
                    raw = path.read_bytes()
                    payload = {
                        "duplicate": b'"schema":0,',
                        "nan": b'"extra":NaN,',
                        "infinite": b'"extra":Infinity,',
                        "overflow": b'"extra":1e999,',
                        "deep": b'"extra":' + b"[" * 1500 + b"0" + b"]" * 1500 + b",",
                    }[kind]
                    path.write_bytes(raw[:1] + payload + raw[1:])
                    if surface == "inventory":
                        receipt["final_inventory_sha256"] = sha(path.read_bytes())
                        (folder / "rights-clearance.json").write_text(
                            json.dumps(receipt)
                        )
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertFalse(report["full_rights_cleared"])
                    self.assertFalse(report["publish_authorized"])
                    self.assertTrue(fail)

    def test_linked_or_oversized_evidence_is_blocked(self):
        import os

        for surface in ("receipt", "inventory"):
            for kind in ("symlink", "hardlink", "oversize"):
                with self.subTest(
                    surface=surface, kind=kind
                ), tempfile.TemporaryDirectory() as temp:
                    root, receipt = self.make_root(temp)
                    folder = root / "toonbaazi/output/tb-s01e01/evidence"
                    path = folder / (
                        "rights-clearance.json"
                        if surface == "receipt"
                        else "final-inventory.json"
                    )
                    if kind == "oversize":
                        path.write_bytes(path.read_bytes() + b" " * 2000001)
                    else:
                        target = root / "fixture-original.json"
                        path.rename(target)
                        if kind == "symlink":
                            path.symlink_to(target)
                        else:
                            os.link(target, path)
                    if surface == "inventory":
                        receipt["final_inventory_sha256"] = sha(path.read_bytes())
                        (folder / "rights-clearance.json").write_text(
                            json.dumps(receipt)
                        )
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertFalse(report["full_rights_cleared"])
                    self.assertFalse(report["publish_authorized"])
                    self.assertTrue(fail)

    def test_whitespace_only_item_evidence_never_counts_as_clearance(self):
        for field in ("evidence_reference", "checked_at", "verifier_role"):
            for value in (" ", "\t", "\n", "\u2003"):
                with self.subTest(
                    field=field, value=value
                ), tempfile.TemporaryDirectory() as temp:
                    root, receipt = self.make_root(temp)
                    receipt["items"][0][field] = value
                    (
                        root
                        / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                    ).write_text(json.dumps(receipt))
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertFalse(report["full_rights_cleared"])
                    self.assertFalse(report["publish_authorized"])
                    self.assertTrue(
                        any("evidence metadata incomplete" in x for x in fail)
                    )

    def test_existing_unsafe_receipt_is_not_reported_as_missing(self):
        for kind in ("directory", "dangling_symlink"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root, _ = self.make_root(temp)
                path = (
                    root / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                )
                path.unlink()
                if kind == "directory":
                    path.mkdir()
                else:
                    path.symlink_to(root / "nonexistent-fixture")
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertTrue(report["present"])
                self.assertFalse(report["full_rights_cleared"])
                self.assertFalse(report["publish_authorized"])
                self.assertTrue(fail)

    def test_matching_invalid_candidate_hashes_cannot_clear_rights(self):
        for value in (None, "", " ", "not-a-hash", True, [], {}, "f" * 63):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as temp:
                root, receipt = self.make_root(temp)
                path = (
                    root
                    / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
                )
                selection = json.loads(path.read_text())
                selection["active_script_sha256"] = value
                path.write_text(json.dumps(selection))
                receipt["candidate_sha256"] = value
                (
                    root / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
                ).write_text(json.dumps(receipt))
                report, fail = evaluate(root)
                self.assertFalse(report["ok"])
                self.assertEqual(report["state"], "BLOCKED")
                self.assertFalse(report["full_rights_cleared"])
                self.assertFalse(report["publish_authorized"])
                self.assertTrue(fail)

    def test_invalid_authority_inputs_return_blocked_without_traceback(self):
        for surface in ("contract", "selection"):
            for kind in (
                "missing",
                "invalid_json",
                "duplicate",
                "deep",
                "nonobject",
                "empty",
                "symlink",
            ):
                with self.subTest(
                    surface=surface, kind=kind
                ), tempfile.TemporaryDirectory() as temp:
                    root, _ = self.make_root(temp)
                    path = root / (
                        "toonbaazi/production/rights-clearance-contract.json"
                        if surface == "contract"
                        else "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
                    )
                    raw = path.read_bytes()
                    if kind == "missing":
                        path.unlink()
                    elif kind == "invalid_json":
                        path.write_bytes(b"{broken")
                    elif kind == "duplicate":
                        path.write_bytes(b'{"extra":0,"extra":1,' + raw[1:])
                    elif kind == "deep":
                        path.write_bytes(
                            b'{"extra":'
                            + b"[" * 1500
                            + b"0"
                            + b"]" * 1500
                            + b","
                            + raw[1:]
                        )
                    elif kind == "nonobject":
                        path.write_bytes(b"[]")
                    elif kind == "empty":
                        path.write_bytes(b"{}")
                    else:
                        original = root / "fixture-authority.json"
                        path.rename(original)
                        path.symlink_to(original)
                    report, fail = evaluate(root)
                    self.assertFalse(report["ok"])
                    self.assertEqual(report["state"], "BLOCKED")
                    self.assertFalse(report["full_rights_cleared"])
                    self.assertFalse(report["publish_authorized"])
                    self.assertEqual(report["items_verified"], 0)
                    self.assertTrue(fail)

    def test_inventory_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root, receipt = self.make_root(temp)
            receipt["final_inventory_path"] = "../../state/private.json"
            (
                root / "toonbaazi/output/tb-s01e01/evidence/rights-clearance.json"
            ).write_text(json.dumps(receipt))
            report, fail = evaluate(root)
        self.assertIn("final inventory missing or hash mismatch", fail)
        self.assertFalse(report["full_rights_cleared"])


if __name__ == "__main__":
    unittest.main()
