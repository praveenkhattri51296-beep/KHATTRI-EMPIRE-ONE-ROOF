import json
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
            manifest = {
                "schema": "CHANNEL_PRODUCTION_KIT_V1",
                "channel_id": channel,
                "identity": {"contract": identity_rel, "key": identity_key, "value": identity_value},
                "source_policy": {"allowed_channels": source_specs[channel]},
                "production_team": [{"role": "producer", "entrypoint": "scripts/entry.py"}],
                "security_gates": ["scripts/gate.py"],
                "scheduler": {"workflow": "workflows/ops.yml"},
                "publishing": {"default_enabled": False, "required_environment_names": ["CHANNEL_TEST_TOKEN"]},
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

    def test_operational_holds_are_not_mislabeled_as_live_or_ready(self):
        report = gate.evaluate(gate.ROOT)
        self.assertEqual(report["state"], "BLOCKED_OPERATIONAL")
        self.assertEqual(report["operationally_ready_channels"], [])
        self.assertTrue(all(row["state"] == "BLOCKED_OPERATIONAL" for row in report["channels"]))
        self.assertTrue(all(any("24/7 runtime" in item for item in row["operational_blockers"]) for row in report["channels"]))
        ch3 = next(row for row in report["channels"] if row["channel"] == "CH3")
        self.assertTrue(any("not fact verification" in item for item in ch3["operational_blockers"]))
        self.assertTrue(any("independent_fact_checker" in item for item in ch3["implementation_gaps"]))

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
