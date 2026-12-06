import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import channel_kit_operations_gate as gate  # noqa: E402


class TestChannelKitOperationsGate(unittest.TestCase):
    def _fixture(self, root: Path) -> None:
        channels = list(gate.EXPECTED_CHANNELS)
        kit_paths = {
            "CH2": "channel-kits/ch2/kit.json",
            "Facebook": "channel-kits/facebook/kit.json",
            "CH3": "channel-kits/ch3/kit.json",
            "Instagram": "channel-kits/instagram/kit.json",
        }
        (root / "config").mkdir(parents=True)
        (root / "config" / "channel-kit-registry.json").write_text(json.dumps({
            "schema": "CHANNEL_KIT_REGISTRY_V1",
            "managed_channels": channels,
            "excluded_channels": {"CH1": "owner-confirmed exclusion"},
            "kits": kit_paths,
            "runtime_truth": "No live runtime is inferred.",
        }), encoding="utf-8")
        for relative in ["config/viral-caption-seo-policy.json", *gate.CAPTION_SEO_PROFILES.values()]:
            source_path = gate.ROOT / relative
            target_path = root / relative
            target_path.parent.mkdir(parents=True, exist_ok=True)
            target_path.write_text(source_path.read_text(encoding="utf-8"), encoding="utf-8")
        release_contract = json.loads(
            (gate.ROOT / "config/facebook-source-release-contract.json").read_text(encoding="utf-8")
        )
        (root / "config" / "facebook-source-release-contract.json").write_text(
            json.dumps(release_contract), encoding="utf-8"
        )
        (root / "config" / "facebook-content-strategy.json").write_text(json.dumps({
            "channel": "Facebook",
            "source_channels": ["CH2"],
            "native_presentation": {
                "profile_id": "FACEBOOK_NATIVE_CUT_V1",
                "must_differ_visibly_from_source": True,
                "required_edits": [
                    "vertical_safe_reframe", "burned_in_native_captions", "facebook_branding_overlay",
                ],
                "exact_source_copy_allowed": False,
            },
        }), encoding="utf-8")
        (root / "config" / "ch3-content-direction.json").write_text(json.dumps({
            "persona_type": "disclosed_ai_standalone_research_desk", "disclosed_as_ai": True,
        }), encoding="utf-8")
        (root / "config" / "instagram-persona-strategy.json").write_text(json.dumps({
            "persona_type": "instagram-distinct-identity", "disclosed_as_ai": True,
        }), encoding="utf-8")
        workflow = root / "workflows" / "ops.yml"
        workflow.parent.mkdir()
        workflow.write_text(
            "on:\n  schedule:\npermissions:\n  contents: read\n"
            "      persist-credentials: false\n",
            encoding="utf-8",
        )
        (root / "scripts").mkdir()
        (root / "scripts" / "entry.py").write_text("# entry\n", encoding="utf-8")
        (root / "scripts" / "gate.py").write_text("# gate\n", encoding="utf-8")
        (root / gate.CAPTION_SEO_FRAMEWORK).write_text("# caption and SEO fixture\n", encoding="utf-8")

        identity_specs = {
            "CH2": ("channel_identity", "Toonbaazi"),
            "Facebook": ("channel", "Facebook"),
            "CH3": ("persona_type", "disclosed_ai_standalone_research_desk"),
            "Instagram": ("persona_type", "instagram-distinct-identity"),
        }
        source_specs = {"CH2": ["CH2"], "Facebook": ["CH2"], "CH3": ["CH3"], "Instagram": []}
        for channel in channels:
            kit_path = root / kit_paths[channel]
            kit_path.parent.mkdir(parents=True)
            identity_key, identity_value = identity_specs[channel]
            identity_rel = f"config/identity-{channel.lower()}.json"
            (root / identity_rel).write_text(json.dumps({identity_key: identity_value}), encoding="utf-8")
            identity = {"contract": identity_rel, "key": identity_key, "value": identity_value}
            source_policy = {"allowed_channels": source_specs[channel]}
            if channel == "Facebook":
                identity["identity_scope"] = "Facebook has its own separate kit, tools and production team."
                source_policy.update({
                    "release_contract": "config/facebook-source-release-contract.json",
                    "require_ch2_review_checks_all_pass": True,
                    "require_source_release_hashes": True,
                })
            manifest = {
                "schema": "CHANNEL_PRODUCTION_KIT_V1",
                "channel_id": channel,
                "identity": identity,
                "source_policy": source_policy,
                "production_team": [{"role": "producer", "entrypoint": "scripts/entry.py"}],
                "security_gates": ["scripts/gate.py"],
                "scheduler": {"workflow": "workflows/ops.yml"},
                "publishing": {"default_enabled": False, "required_environment_names": ["CHANNEL_TEST_TOKEN"]},
                "caption_seo": {
                    "framework": gate.CAPTION_SEO_FRAMEWORK,
                    "policy": "config/viral-caption-seo-policy.json",
                    "profile": gate.CAPTION_SEO_PROFILES[channel],
                    "output_field": "caption_seo",
                    "viral_outcome_guaranteed": False,
                    "publishing_enabled": False,
                },
            }
            if channel in gate.PROFILE_PICTURE_PATHS:
                picture_path = root / gate.PROFILE_PICTURE_PATHS[channel]
                picture_path.parent.mkdir(parents=True, exist_ok=True)
                picture_path.write_bytes(
                    b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 1024, 1024)
                )
                manifest["branding"] = {
                    "profile_picture": gate.PROFILE_PICTURE_PATHS[channel],
                    "format": "PNG",
                    "dimensions": [1024, 1024],
                    "crop_safe": "Centered mark inside the circular-crop-safe area.",
                }
            kit_path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_current_repo_defines_four_separate_kits_and_keeps_ch1_excluded(self):
        report = gate.evaluate(gate.ROOT)
        self.assertTrue(report["contracts_valid"], report["contract_failures"])
        self.assertEqual(report["managed_channels"], ["CH2", "Facebook", "CH3", "Instagram"])
        self.assertEqual(report["excluded_channels"], ["CH1"])
        self.assertEqual(len(report["channels"]), 4)
        self.assertEqual(report["external_network_calls"], 0)
        self.assertFalse(report["owner_credentials_read"])
        self.assertFalse(report["publishing_performed"])

    def test_ch3_and_instagram_profile_pictures_are_real_square_pngs(self):
        for channel in ("CH3", "Instagram"):
            kit_path = gate.ROOT / f"channel-kits/{channel.lower()}/kit.json"
            manifest = json.loads(kit_path.read_text(encoding="utf-8"))
            issues, gaps = gate._branding_contract(gate.ROOT, manifest, channel)
            with self.subTest(channel=channel):
                self.assertEqual(issues, [])
                self.assertEqual(gaps, [])
                self.assertEqual(
                    gate._png_dimensions(gate.ROOT / gate.PROFILE_PICTURE_PATHS[channel]),
                    (1024, 1024),
                )

    def test_owner_confirmed_instagram_and_facebook_team_boundaries_are_explicit(self):
        instagram = json.loads((gate.ROOT / "channel-kits/instagram/kit.json").read_text(encoding="utf-8"))
        instagram_strategy = json.loads((gate.ROOT / "config/instagram-persona-strategy.json").read_text(encoding="utf-8"))
        facebook = json.loads((gate.ROOT / "channel-kits/facebook/kit.json").read_text(encoding="utf-8"))
        facebook_strategy = json.loads((gate.ROOT / "config/facebook-content-strategy.json").read_text(encoding="utf-8"))
        release_contract = json.loads((gate.ROOT / "config/facebook-source-release-contract.json").read_text(encoding="utf-8"))
        master_panel = json.loads((gate.ROOT / "config/master-control-panel.json").read_text(encoding="utf-8"))
        units = {row["id"]: row for row in master_panel["units"]}

        self.assertEqual(instagram_strategy["decided_by"], "owner")
        self.assertEqual(instagram["source_policy"]["allowed_channels"], [])
        self.assertIn("own content and production team", " ".join(instagram_strategy["rationale"]))
        self.assertEqual(facebook_strategy["source_channels"], ["CH2"])
        self.assertIn("own separate kit, tools and production team", facebook["identity"]["identity_scope"])
        self.assertEqual(facebook["source_policy"]["release_contract"], "config/facebook-source-release-contract.json")
        self.assertTrue(facebook["source_policy"]["require_source_release_hashes"])
        self.assertEqual(release_contract["ownership_boundary"]["source_release_receipt_writer"], "CH2_RELEASE_PIPELINE_ONLY")
        self.assertEqual(release_contract["ownership_boundary"]["facebook_native_output_owner"], "FACEBOOK")
        self.assertTrue(release_contract["ownership_boundary"]["facebook_production_team_and_toolchain_separate_from_ch2"])
        self.assertFalse(release_contract["ownership_boundary"]["credentials_shared_between_teams"])
        self.assertFalse(release_contract["ownership_boundary"]["work_queues_shared_between_teams"])
        self.assertFalse(release_contract["ownership_boundary"]["source_release_grants_facebook_publish_authority"])
        self.assertEqual(units["FACEBOOK"]["source_allowlist"], ["CH2"])
        self.assertNotEqual(units["FACEBOOK"]["work_queue"], units["CH2"]["work_queue"])

    def test_facebook_source_contract_cannot_merge_teams_or_grant_publish_authority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            contract_path = root / "config/facebook-source-release-contract.json"
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            contract["ownership_boundary"]["facebook_production_team_and_toolchain_separate_from_ch2"] = False
            contract["ownership_boundary"]["source_release_grants_facebook_publish_authority"] = True
            contract_path.write_text(json.dumps(contract), encoding="utf-8")
            report = gate.evaluate(root, channel="Facebook")
        self.assertFalse(report["contracts_valid"])
        self.assertTrue(any("ownership" in item.casefold() for item in report["contract_failures"]))

    def test_channel_scoped_evaluation_does_not_require_other_channel_kits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            (root / "channel-kits/instagram/kit.json").unlink()
            report = gate.evaluate(root, channel="CH2")
        self.assertTrue(report["contracts_valid"], report["contract_failures"])
        self.assertEqual([row["channel"] for row in report["channels"]], ["CH2"])
        self.assertEqual(report["state"], "BLOCKED_OPERATIONAL")

    def test_operational_holds_are_not_mislabeled_as_live_or_ready(self):
        report = gate.evaluate(gate.ROOT)
        self.assertEqual(report["state"], "BLOCKED_OPERATIONAL")
        self.assertEqual(report["activation_state"], "NOT_LIVE")
        self.assertFalse(report["account_creation_blocks_local_build"])
        self.assertEqual(report["operationally_ready_channels"], [])
        self.assertTrue(all(row["state"] == "BLOCKED_OPERATIONAL" for row in report["channels"]))
        self.assertTrue(all(row["activation_state"] == "NOT_LIVE" for row in report["channels"]))
        self.assertTrue(all(any("24/7 runtime" in item for item in row["operational_blockers"]) for row in report["channels"]))
        ch3 = next(row for row in report["channels"] if row["channel"] == "CH3")
        self.assertEqual(ch3["preparation_state"], "PREPARED_FOR_PLATFORM_SETUP")
        self.assertFalse(ch3["implementation_gaps"])
        self.assertTrue(any("not fact verification" in item for item in ch3["operational_blockers"]))
        self.assertTrue(any("independent fact-check approval is unavailable" in item for item in ch3["operational_blockers"]))

    def test_account_binding_does_not_block_preparing_the_local_kit(self):
        report = gate.evaluate(gate.ROOT)
        facebook = next(row for row in report["channels"] if row["channel"] == "Facebook")
        self.assertEqual(facebook["preparation_state"], "PREPARED_FOR_PLATFORM_SETUP")
        self.assertEqual(facebook["activation_state"], "NOT_LIVE")
        self.assertFalse(facebook["implementation_gaps"])
        self.assertFalse(any("publisher entrypoint is not implemented" in item for item in facebook["operational_blockers"]))
        self.assertTrue(any("owner-approved Page binding" in item for item in facebook["operational_blockers"]))
        instagram = next(row for row in report["channels"] if row["channel"] == "Instagram")
        self.assertFalse(any("publisher entrypoint is not implemented" in item for item in instagram["operational_blockers"]))
        self.assertTrue(any("owner-approved account binding" in item for item in instagram["operational_blockers"]))
        self.assertIn("CH2", report["prepared_for_platform_setup_channels"])
        self.assertIn("Facebook", report["prepared_for_platform_setup_channels"])
        self.assertIn("Instagram", report["prepared_for_platform_setup_channels"])
        self.assertIn("CH3", report["prepared_for_platform_setup_channels"])
        self.assertEqual(report["preparation_in_progress_channels"], [])
        self.assertEqual(report["preparation_state"], "PREPARED_FOR_PLATFORM_SETUP")

    def test_fixture_contracts_pass_structural_checks_but_not_operations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            report = gate.evaluate(root)
        self.assertTrue(report["contracts_valid"], report["contract_failures"])
        self.assertEqual(report["state"], "BLOCKED_OPERATIONAL")
        self.assertTrue(all(not row["kit_issues"] for row in report["channels"]))

    def test_ch2_review_status_must_match_complete_source_release_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_dir = root / "config"
            config_dir.mkdir()
            contract_path = gate.ROOT / "config/facebook-source-release-contract.json"
            contract = json.loads(contract_path.read_text(encoding="utf-8"))
            (config_dir / "facebook-source-release-contract.json").write_text(json.dumps(contract), encoding="utf-8")
            review_path = root / "toonbaazi/production/episodes/tb-s01e01/review-status.json"
            review_path.parent.mkdir(parents=True)
            checks = {name: "pass" for name in contract["required_review_checks"]}
            review_path.write_text(json.dumps({"checks": checks}), encoding="utf-8")
            self.assertEqual(gate._source_review(root), (True, []))
            checks.pop(contract["required_review_checks"][0])
            review_path.write_text(json.dumps({"checks": checks}), encoding="utf-8")
            ok, failures = gate._source_review(root)
            self.assertFalse(ok)
            self.assertTrue(any("check set" in failure for failure in failures))

    def test_identity_mismatch_fails_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            identity = root / "config/identity-ch3.json"
            identity.write_text(json.dumps({"persona_type": "CH2 Toonbaazi"}), encoding="utf-8")
            report = gate.evaluate(root)
        self.assertFalse(report["contracts_valid"])
        self.assertTrue(any("identity" in failure.lower() for failure in report["contract_failures"]))

    def test_symlinked_registry_is_rejected_before_json_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            registry = root / gate.REGISTRY_REL
            target = root / "registry-copy.json"
            target.write_bytes(registry.read_bytes())
            registry.unlink()
            try:
                registry.symlink_to(target)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {type(exc).__name__}")
            report = gate.evaluate(root)
        self.assertFalse(report["ok"])
        self.assertEqual(report["state"], "INVALID_REGISTRY")
        self.assertEqual(report["channels"], [])

    def test_symlinked_kit_manifest_cannot_be_counted_as_prepared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            kit = root / "channel-kits/ch2/kit.json"
            target = root / "replacement-kit.json"
            target.write_bytes(kit.read_bytes())
            kit.unlink()
            try:
                kit.symlink_to(target)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {type(exc).__name__}")
            report = gate.evaluate(root)
        self.assertFalse(report["contracts_valid"])
        ch2 = next(row for row in report["channels"] if row["channel"] == "CH2")
        self.assertEqual(ch2["state"], "MISSING_KIT")
        self.assertEqual(ch2["preparation_state"], "PREPARATION_IN_PROGRESS")

    def test_symlinked_ch2_review_status_does_not_count_as_clearance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / "config/facebook-source-release-contract.json"
            config.parent.mkdir(parents=True)
            contract = json.loads(
                (gate.ROOT / "config/facebook-source-release-contract.json").read_text(encoding="utf-8")
            )
            config.write_text(json.dumps(contract), encoding="utf-8")
            review = root / "toonbaazi/production/episodes/tb-s01e01/review-status.json"
            review.parent.mkdir(parents=True)
            review.write_text(json.dumps({
                "checks": {name: "pass" for name in contract["required_review_checks"]},
            }), encoding="utf-8")
            target = root / "review-copy.json"
            target.write_bytes(review.read_bytes())
            review.unlink()
            try:
                review.symlink_to(target)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"symlinks unavailable: {type(exc).__name__}")
            ok, failures = gate._source_review(root)
        self.assertFalse(ok)
        self.assertTrue(any("missing or unreadable" in failure for failure in failures))

    def test_malformed_facebook_edit_policy_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            strategy_path = root / "config/facebook-content-strategy.json"
            strategy = json.loads(strategy_path.read_text(encoding="utf-8"))
            strategy["native_presentation"]["required_edits"] = [{"bad": "shape"}]
            strategy_path.write_text(json.dumps(strategy), encoding="utf-8")
            report = gate.evaluate(root)
        facebook = next(row for row in report["channels"] if row["channel"] == "Facebook")
        self.assertTrue(any("distinct-presentation policy is incomplete" in item for item in facebook["operational_blockers"]))

    def test_unsafe_kit_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            registry_path = root / gate.REGISTRY_REL
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["kits"]["CH3"] = "../outside/kit.json"
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            report = gate.evaluate(root)
        self.assertFalse(report["contracts_valid"])
        self.assertTrue(any("unsafe" in failure for failure in report["contract_failures"]))

    def test_external_publishing_must_be_disabled_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._fixture(root)
            kit = root / "channel-kits/ch2/kit.json"
            manifest = json.loads(kit.read_text(encoding="utf-8"))
            manifest["publishing"]["default_enabled"] = True
            kit.write_text(json.dumps(manifest), encoding="utf-8")
            report = gate.evaluate(root)
        self.assertFalse(report["contracts_valid"])
        self.assertTrue(any("disabled by default" in failure for failure in report["contract_failures"]))


if __name__ == "__main__":
    unittest.main()
