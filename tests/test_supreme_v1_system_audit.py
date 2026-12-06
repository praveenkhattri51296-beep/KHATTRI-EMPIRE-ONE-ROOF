from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import supreme_v1_system_audit as audit  # noqa: E402


class SupremeV1SystemAuditTests(unittest.TestCase):
    def _copy_inputs(self, target: Path) -> None:
        config = target / "config"
        config.mkdir(parents=True)
        for relative in (audit.MAP_REL, audit.AGENTS_REL, audit.CANON_REL, audit.CHANNEL_KIT_REGISTRY_REL):
            shutil.copyfile(ROOT / relative, config / relative.name)
        for relative in (
            Path("config/master-control-panel.json"),
            Path("config/pillar-brand-signature-contract.json"),
            Path("config/one-roof-extension-hooks.json"),
            Path("config/ch1-control-contract.json"),
        ):
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        for _registry_key, relative in audit.EXPECTED_PILLAR_KIT_BINDINGS.values():
            source_kit = ROOT / relative
            kit = target / relative
            kit.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source_kit, kit)
            kit_document = json.loads(source_kit.read_text(encoding="utf-8"))
            identity = kit_document.get("identity", {})
            identity_contract = identity.get("contract") if isinstance(identity, dict) else None
            resources = [
                member.get("entrypoint")
                for member in kit_document.get("production_team", [])
                if isinstance(member, dict)
            ] + kit_document.get("security_gates", [])
            if isinstance(identity_contract, str):
                resources.append(identity_contract)
            publishing = kit_document.get("publishing", {})
            if isinstance(publishing, dict):
                resources.append(publishing.get("publisher"))
            for resource in {item for item in resources if isinstance(item, str)}:
                source = ROOT / resource
                if source.is_file():
                    destination = target / resource
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source, destination)
        for relative in audit.EXPECTED_PIPELINE_PUBLISHER_CODE_PATHS.values():
            source = ROOT / relative
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
        for paths in audit.EXPECTED_SUPPORT_COMPONENT_PATHS.values():
            for relative in paths:
                source = ROOT / relative
                destination = target / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, destination)
        for relative in audit.EXPECTED_SHARED_WORKFLOW_PATHS.values():
            workflow = target / relative
            workflow.parent.mkdir(parents=True, exist_ok=True)
            workflow.write_text("# isolated audit fixture", encoding="utf-8")
        for relative in ("scripts/channel_kit_operations_gate.py",):
            source = ROOT / relative
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)

    @staticmethod
    def _blocked_non_ch1(_root: Path) -> dict:
        return {
            "contracts_valid": True,
            "state": "BLOCKED_OPERATIONAL",
            "operationally_ready_channels": [],
            "channels": [],
            "external_network_calls": 0,
            "owner_credentials_read": False,
            "publishing_performed": False,
        }

    def test_repository_map_reports_scope_without_claiming_readiness(self):
        report = audit.evaluate(ROOT)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["state"], "TARGET_NOT_OPERATIONAL")
        self.assertFalse(report["readiness_achieved"])
        preparation = report["channel_preparation"]
        self.assertEqual(preparation["state"], "PREPARED_FOR_PLATFORM_SETUP")
        self.assertEqual(preparation["activation_state"], "NOT_LIVE")
        self.assertFalse(preparation["account_creation_blocks_local_build"])
        self.assertEqual(preparation["prepared_for_platform_setup_channels"], ["CH2", "Facebook", "CH3", "Instagram"])
        self.assertEqual(preparation["preparation_in_progress_channels"], [])
        cloud = report["cloud_preparation"]
        self.assertEqual(cloud["state"], "CLOUD_ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED")
        self.assertFalse(cloud["account_creation_blocks_local_preparation"])
        self.assertFalse(cloud["drive_or_dropbox_store_secrets"])
        self.assertFalse(cloud["drive_or_dropbox_are_live_runtime"])
        self.assertFalse(cloud["live_24_7_runtime_attested"])
        self.assertEqual(report["vision"]["entertainment_pillar_count"], 5)
        self.assertEqual(report["vision"]["trading_pillar_count"], 1)
        self.assertEqual(report["vision"]["security_layer_target"], 26)
        self.assertEqual(report["vision"]["security_layer_inventory_count"], 26)
        self.assertEqual(report["vision"]["agent_inventory"]["configured_name_total"], 34)
        self.assertEqual(report["vision"]["production_team_role_count"], 24)
        self.assertEqual(report["vision"]["configured_team_tool_entrypoint_count"], 24)
        self.assertEqual(report["vision"]["implemented_team_tool_entrypoint_count"], 24)
        self.assertEqual(report["vision"]["unconfigured_production_roles"], 0)
        self.assertEqual(report["vision"]["unimplemented_production_roles"], 0)
        self.assertEqual(report["implementation_gaps"], [])
        self.assertEqual(report["pillar_security"]["state"], "LOCAL_SECURITY_PRIMITIVES_TESTED_SETUP_REQUIRED")
        self.assertFalse(report["pillar_security"]["trust_roots_provisioned"])
        self.assertFalse(report["pillar_security"]["managed_vaults_provisioned"])
        self.assertFalse(report["pillar_security"]["readiness_achieved"])
        master_panel = report["master_control_panel"]
        self.assertTrue(master_panel["ok"], master_panel["failures"])
        self.assertEqual(master_panel["state"], "CONTRACTS_VALID_NOT_DEPLOYED")
        self.assertTrue(master_panel["local_account_independent_prep"])
        self.assertEqual(master_panel["unit_ids"], ["CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING"])
        self.assertFalse(master_panel["publishing_enabled"])
        self.assertFalse(master_panel["trading_unlocked"])
        self.assertFalse(master_panel["live_24_7_verified"])
        teams = report["pillar_team_inventory"]
        self.assertEqual([row["pillar"] for row in teams], ["CH2", "FACEBOOK", "INSTAGRAM", "CH3"])
        team_rows = {row["pillar"]: row for row in teams}
        ch2_roles = {row["role"] for row in team_rows["CH2"]["team_roles"]}
        facebook_roles = {row["role"] for row in team_rows["FACEBOOK"]["team_roles"]}
        ch2_tools = {row["entrypoint"] for row in team_rows["CH2"]["team_roles"]}
        facebook_tools = {row["entrypoint"] for row in team_rows["FACEBOOK"]["team_roles"]}
        self.assertFalse(ch2_roles & facebook_roles)
        self.assertFalse(ch2_tools & facebook_tools)
        self.assertEqual(teams[-1]["missing_tool_roles"], [])
        self.assertIn("scripts/ch3_independent_review_handoff.py", [
            role["entrypoint"]
            for role in json.loads((ROOT / "channel-kits/ch3/kit.json").read_text(encoding="utf-8"))["production_team"]
        ])
        self.assertTrue(all(row["publisher_disabled_by_default"] for row in teams))
        self.assertEqual(
            {row["pillar"]: row["publisher"] for row in teams},
            {
                "CH2": None,
                "FACEBOOK": "scripts/facebook_graph_publish.py",
                "INSTAGRAM": "scripts/instagram_graph_publish.py",
                "CH3": "scripts/ch3_youtube_publish.py",
            },
        )
        self.assertTrue(all(row["publisher_implemented"] for row in teams if row["pillar"] != "CH2"))
        self.assertEqual(
            [row["id"] for row in report["pillars"]],
            ["CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING"],
        )
        self.assertFalse(report["ch1_channel_files_read"])
        self.assertFalse(report["ch1_channel_files_written"])
        self.assertFalse(report["ch1_write_attempted"])
        self.assertFalse(report["owner_credentials_read"])
        self.assertEqual(report["external_network_calls"], 0)
        self.assertFalse(report["publishing_performed"])
        self.assertFalse(report["trading_executed"])
        conflict_ids = {row["pillar"] for row in report["canon_conflicts"]}
        self.assertEqual(conflict_ids, {"INSTAGRAM", "TRADING"})

    def test_workflow_topology_maps_one_roof_without_sharing_pillar_access(self):
        report = audit.evaluate(ROOT)
        topology = report["workflow_topology"]
        self.assertEqual(topology["state"], audit.EXPECTED_CONTROL_PLANE_STATE)
        self.assertEqual(topology["model"], audit.EXPECTED_CONTROL_PLANE_MODEL)
        self.assertEqual(
            [row["id"] for row in topology["shared_workflows"]],
            ["control_plane_guard", "non_ch1_readiness", "telegram_status", "ch2_inbox_processor"],
        )
        control_plane = next(row for row in topology["shared_workflows"] if row["id"] == "non_ch1_readiness")
        self.assertEqual(tuple(control_plane["channels"]), audit.EXPECTED_CONTROL_PLANE_CHANNELS)
        self.assertEqual(tuple(control_plane["jobs"]), audit.EXPECTED_CONTROL_PLANE_JOBS)
        self.assertEqual(control_plane["default_permissions"], "none")
        self.assertEqual(control_plane["report_access"], ["actions:read", "contents:read"])
        self.assertEqual(
            control_plane["ch1_workflow_metadata_read_scope"],
            "FIXED_ALLOWLIST_GITHUB_ACTIONS_RUN_METADATA_ONLY; NO_SOURCE_LOG_ARTIFACT_SECRET_READ_OR_DISPATCH",
        )
        ch1_inventory = topology["ch1_workflow_inventory"]
        self.assertTrue(ch1_inventory["workflow_run_metadata_included_in_roof"])
        self.assertTrue(ch1_inventory["metadata_allowlist_matches_inventory"])
        self.assertEqual(ch1_inventory["state"], "EXISTING_CH1_WORKFLOWS_INCLUDED_STATUS_ONLY")
        self.assertEqual(ch1_inventory["standalone_workflow_count"], len(audit.CH1_WORKFLOW_FILES))
        self.assertEqual(ch1_inventory["workflow_filenames"], sorted(audit.CH1_WORKFLOW_FILES))
        self.assertEqual(ch1_inventory["metadata_allowlist"], list(audit.CH1_WORKFLOW_FILES))
        self.assertFalse(ch1_inventory["workflow_contents_read"])
        self.assertFalse(ch1_inventory["workflow_logs_or_artifacts_read"])
        self.assertFalse(ch1_inventory["workflow_execution_attempted"])
        self.assertFalse(ch1_inventory["workflow_dispatch_attempted"])
        self.assertFalse(ch1_inventory["readiness_attested"])
        self.assertEqual(control_plane["report_artifact_retention_days"], 14)
        notifier = next(row for row in topology["shared_workflows"] if row["id"] == "telegram_status")
        self.assertEqual(notifier["actions_permission"], "actions:read")
        self.assertTrue(notifier["consolidated_telegram_stream"])
        self.assertTrue(notifier["default_branch_only"])
        ch2 = next(row for row in topology["shared_workflows"] if row["id"] == "ch2_inbox_processor")
        self.assertEqual(ch2["mode"], "OWNER_GATED_EPHEMERAL_PRE_RENDERED_INBOX_PROCESSOR")
        self.assertTrue(ch2["default_branch_only"])
        self.assertEqual(ch2["telegram_delivery"], "CONSOLIDATED_NOTIFIER_ONLY")
        self.assertFalse(topology["health_and_retry"]["heartbeat_state_is_live_host_evidence"])
        self.assertFalse(topology["health_and_retry"]["blind_external_publish_retry"])
        self.assertFalse(topology["health_and_retry"]["publisher_reconciliation_implemented_by_shared_control_plane"])
        self.assertFalse(topology["storage_roles"]["drive_or_dropbox_is_secret_vault"])
        metadata_bridge = next(
            row for row in topology["existing_support_components"]
            if row["id"] == "ch1_workflow_metadata_bridge"
        )
        self.assertEqual(metadata_bridge["repository_state"], "LOCAL_READ_ONLY_METADATA_IMPLEMENTED_NOT_LIVE")
        self.assertEqual(
            [row["id"] for row in topology["pillar_pipelines"]],
            ["CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING"],
        )
        source_boundaries = {
            row["id"]: row["source_channels"] for row in topology["pillar_pipelines"]
        }
        self.assertEqual(source_boundaries["CH1"], ["CH1"])
        self.assertEqual(source_boundaries["CH2"], ["CH2"])
        self.assertEqual(source_boundaries["FACEBOOK"], ["CH2"])
        facebook_pipeline = next(row for row in topology["pillar_pipelines"] if row["id"] == "FACEBOOK")
        self.assertEqual(
            facebook_pipeline["production_team_boundary"],
            audit.EXPECTED_FACEBOOK_PRODUCTION_TEAM_BOUNDARY,
        )
        self.assertEqual(source_boundaries["INSTAGRAM"], [])
        self.assertEqual(source_boundaries["CH3"], ["CH3"])
        self.assertEqual(source_boundaries["TRADING"], [])
        pipeline_by_id = {row["id"]: row for row in topology["pillar_pipelines"]}
        for pillar_id, code_path in audit.EXPECTED_PIPELINE_PUBLISHER_CODE_PATHS.items():
            with self.subTest(publisher_pillar=pillar_id):
                self.assertEqual(pipeline_by_id[pillar_id]["publisher_code_path"], code_path)
                self.assertTrue(pipeline_by_id[pillar_id]["publisher_code_present"])
                self.assertFalse(pipeline_by_id[pillar_id]["publisher_enabled_by_master"])
        self.assertFalse(topology["global_rules"]["credentials_shared_between_pillars"])
        self.assertFalse(topology["global_rules"]["queues_shared_between_pillars"])
        self.assertFalse(topology["global_rules"]["master_plane_can_publish"])
        self.assertFalse(topology["global_rules"]["master_plane_can_trade"])
        ch1_pipeline = next(row for row in topology["pillar_pipelines"] if row["id"] == "CH1")
        self.assertEqual(ch1_pipeline["mode"], "OWNER_PROTECTED_INCLUDED_STATUS_ONLY_NO_WRITE")
        self.assertEqual(ch1_pipeline["roof_status_scope"], "READ_ONLY_FIXED_ALLOWLISTED_GITHUB_ACTIONS_RUN_METADATA")
        queue_paths = {
            row["id"]: row["work_queue"]["path"]
            for row in topology["pillar_pipelines"]
        }
        self.assertEqual(queue_paths["CH1"], None)
        self.assertEqual(queue_paths["CH2"], "runtime/ch2-autopilot/inbox")
        ch2_pipeline = next(row for row in topology["pillar_pipelines"] if row["id"] == "CH2")
        self.assertEqual(ch2_pipeline["work_queue"]["persistence"], "RUNNER_LOCAL_EPHEMERAL_NOT_CARRIED_ACROSS_RUNS")
        self.assertFalse(ch2_pipeline["cross_run_publish_reconciliation"])
        self.assertEqual(queue_paths["FACEBOOK"], "facebook/production/post-queue")
        self.assertEqual(queue_paths["INSTAGRAM"], "instagram/production/post-queue")
        self.assertEqual(queue_paths["CH3"], None)
        self.assertEqual(queue_paths["TRADING"], None)
        queue_inventory = topology["queue_inventory"]
        self.assertEqual(queue_inventory["schema"], "KHATTRI_ONE_ROOF_QUEUE_INVENTORY_V1")
        self.assertTrue(queue_inventory["queue_paths_are_separate"])
        self.assertFalse(queue_inventory["queue_contents_read"])
        queue_rows = {row["pillar"]: row for row in queue_inventory["queues"]}
        self.assertEqual(queue_rows["CH1"]["state"], "STATUS_ONLY_NO_QUEUE")
        self.assertEqual(queue_rows["CH3"]["state"], "NO_QUEUE_DESIGNATED_NOT_IMPLEMENTED")
        self.assertEqual(queue_rows["TRADING"]["state"], "LOCKED_NO_QUEUE")
        self.assertIn(queue_rows["CH2"]["state"], {
            "INPUT_DIRECTORY_ABSENT", "EPHEMERAL_INPUT_DIRECTORY_PRESENT_NOT_DURABLE"
        })
        self.assertIn(queue_rows["FACEBOOK"]["state"], {
            "LOCAL_QUEUE_DIRECTORY_ABSENT", "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ"
        })
        self.assertIn(queue_rows["INSTAGRAM"]["state"], {
            "LOCAL_QUEUE_DIRECTORY_ABSENT", "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ"
        })
        self.assertFalse(any(row["contents_read"] or row["publishing_performed"] for row in queue_rows.values()))
        support = topology["existing_support_components"]
        support_states = {row["id"]: row["repository_state"] for row in support}
        self.assertEqual(support_states["synthetic_retry_planner"], "SYNTHETIC_ONLY")
        self.assertEqual(support_states["legacy_heartbeat_probe"], "READ_ONLY_CONTENT_TIMESTAMP")
        self.assertEqual(support_states["integration_health_snapshot"], "STALE_NOT_LIVE_HEALTH")
        self.assertEqual(support_states["non_ch1_owner_approval_crypto"], "LOCAL_CRYPTO_IMPLEMENTED_TESTED_NOT_PROVISIONED")
        self.assertEqual(support_states["pillar_security_contract_gate"], "READ_ONLY_CONTRACT_GATE_TESTED_NOT_DEPLOYMENT")
        self.assertEqual(support_states["one_roof_master_control_panel"], "READ_ONLY_CONTROL_PANEL_CONTRACTS_VALID_NOT_DEPLOYED")

    def test_workflow_topology_rejects_a_shared_pillar_credential_rule(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["workflow_orchestration"]["global_rules"]["credentials_shared_between_pillars"] = True
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("credentials_shared_between_pillars" in item for item in report["failures"]))

    def test_facebook_toolchain_must_remain_separate_from_ch2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            facebook_path = root / "channel-kits/facebook/kit.json"
            ch2_path = root / "channel-kits/ch2/kit.json"
            facebook = json.loads(facebook_path.read_text(encoding="utf-8"))
            ch2 = json.loads(ch2_path.read_text(encoding="utf-8"))
            facebook["production_team"][0]["entrypoint"] = ch2["production_team"][0]["entrypoint"]
            facebook_path.write_text(json.dumps(facebook), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("Facebook production tools must remain separate from CH2" in item for item in report["failures"]))

    def test_roof_source_boundary_must_match_the_existing_pillar_kit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            facebook = next(
                row for row in document["workflow_orchestration"]["pillar_pipelines"]
                if row["id"] == "FACEBOOK"
            )
            facebook["source_channels"] = ["CH3"]
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("FACEBOOK roof source boundary" in item for item in report["failures"]))

    def test_pillar_work_queues_cannot_be_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            pipelines = document["workflow_orchestration"]["pillar_pipelines"]
            facebook = next(row for row in pipelines if row["id"] == "FACEBOOK")
            instagram = next(row for row in pipelines if row["id"] == "INSTAGRAM")
            facebook["work_queue"]["path"] = instagram["work_queue"]["path"]
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("FACEBOOK work queue" in item for item in report["failures"]))

    def test_queue_inventory_reports_directory_presence_without_claiming_queue_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            facebook_queue = root / "facebook/production/post-queue"
            facebook_queue.mkdir(parents=True)
            (facebook_queue / "queued-item.json").write_text('{"state":"unknown"}', encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        inventory = report["workflow_topology"]["queue_inventory"]
        facebook = next(row for row in inventory["queues"] if row["pillar"] == "FACEBOOK")
        self.assertTrue(inventory["queue_paths_are_separate"])
        self.assertTrue(facebook["directory_present"])
        self.assertEqual(facebook["state"], "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ")
        self.assertFalse(facebook["contents_read"])
        self.assertFalse(inventory["queue_contents_read"])

    def test_symlinked_pillar_queue_path_is_rejected_without_following_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            outside = Path(tmp) / "outside"
            self._copy_inputs(root)
            outside.mkdir()
            queue = root / "facebook/production/post-queue"
            queue.parent.mkdir(parents=True, exist_ok=True)
            try:
                queue.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is not available on this platform")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
            self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse(report["ok"])
        self.assertEqual(report["state"], "AUDIT_INVALID")
        self.assertTrue(any("FACEBOOK work queue directory is unsafe" in item for item in report["failures"]))

    def test_support_component_cannot_be_promoted_to_live_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            probe = next(
                row for row in document["workflow_orchestration"]["existing_support_components"]
                if row["id"] == "legacy_heartbeat_probe"
            )
            probe["repository_state"] = "LIVE_24X7_HEARTBEAT"
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("legacy_heartbeat_probe must not overstate" in item for item in report["failures"]))

    def test_kit_tool_entrypoint_rejects_a_windows_absolute_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            kit_path = root / audit.EXPECTED_PILLAR_KIT_BINDINGS["CH2"][1]
            kit = json.loads(kit_path.read_text(encoding="utf-8"))
            kit["production_team"][0]["entrypoint"] = r"C:\outside\tool.py"
            kit_path.write_text(json.dumps(kit), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("CH2 production team entrypoint is unsafe" in item for item in report["failures"]))
        self.assertNotIn(r"C:\outside\tool.py", json.dumps(report))

    def test_unexpected_publisher_value_is_not_echoed_into_the_report(self):
        marker = "SYNTHETIC_SECRET_MARKER"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            kit_path = root / audit.EXPECTED_PILLAR_KIT_BINDINGS["CH2"][1]
            kit = json.loads(kit_path.read_text(encoding="utf-8"))
            kit["publishing"]["publisher"] = marker
            kit_path.write_text(json.dumps(kit), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("publisher binding" in item for item in report["failures"]))
        self.assertNotIn(marker, json.dumps(report))

    def test_workflow_topology_rejects_ch1_workflow_in_roof_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["workflow_orchestration"]["shared_workflows"][0]["path"] = ".github/workflows/ch1-daily-produce.yml"
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("control_plane_guard workflow path" in item for item in report["failures"]))

    def test_missing_shared_workflow_is_reported_as_an_implementation_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            (root / audit.EXPECTED_SHARED_WORKFLOW_PATHS["telegram_status"]).unlink()
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertTrue(report["ok"], report["failures"])
        self.assertEqual(report["state"], "TARGET_NOT_OPERATIONAL")
        self.assertTrue(any("telegram_status workflow is not present" in item for item in report["implementation_gaps"]))

    def test_ch1_workflows_are_included_by_fixed_metadata_allowlist_only(self):
        filenames = audit.CH1_WORKFLOW_FILES
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            workflow_dir = root / ".github" / "workflows"
            for filename in filenames:
                (workflow_dir / filename).write_text("synthetic fixture only\n", encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)

        inventory = report["workflow_topology"]["ch1_workflow_inventory"]
        self.assertTrue(inventory["inventory_complete"])
        self.assertEqual(inventory["state"], "EXISTING_CH1_WORKFLOWS_INCLUDED_STATUS_ONLY")
        self.assertEqual(inventory["standalone_workflow_count"], len(filenames))
        self.assertEqual(inventory["workflow_filenames"], sorted(filenames))
        self.assertEqual(inventory["metadata_allowlist"], list(filenames))
        self.assertTrue(inventory["metadata_allowlist_matches_inventory"])
        self.assertTrue(inventory["workflow_run_metadata_included_in_roof"])
        self.assertEqual(inventory["workflow_metadata_scope"], "FIXED_ALLOWLIST_GITHUB_ACTIONS_RUN_METADATA_ONLY")
        self.assertFalse(inventory["workflow_contents_read"])
        self.assertFalse(inventory["workflow_logs_or_artifacts_read"])
        self.assertFalse(inventory["workflow_execution_attempted"])
        self.assertFalse(inventory["workflow_dispatch_attempted"])
        self.assertFalse(inventory["readiness_attested"])
        self.assertTrue(report["ok"], report["failures"])

    def test_new_ch1_workflow_must_be_added_to_metadata_allowlist_before_it_is_rostered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            workflow_dir = root / ".github" / "workflows"
            for filename in audit.CH1_WORKFLOW_FILES:
                (workflow_dir / filename).write_text("synthetic fixture only\n", encoding="utf-8")
            (workflow_dir / "ch1-extra-diagnostic.yaml").write_text("synthetic fixture only\n", encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)

        inventory = report["workflow_topology"]["ch1_workflow_inventory"]
        self.assertFalse(report["ok"])
        self.assertFalse(inventory["metadata_allowlist_matches_inventory"])
        self.assertTrue(any("CH1 Actions metadata allowlist" in item for item in report["failures"]))

    def test_malformed_pipeline_id_fails_without_crashing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["workflow_orchestration"]["pillar_pipelines"][0]["id"] = []
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("workflow topology must map all six" in item for item in report["failures"]))

    def test_invalid_non_ch1_contract_cannot_yield_a_successful_system_audit(self):
        def invalid_contract(_root: Path) -> dict:
            report = self._blocked_non_ch1(_root)
            report["contracts_valid"] = False
            return report

        report = audit.evaluate(ROOT, non_ch1_evaluator=invalid_contract)
        self.assertFalse(report["ok"])
        self.assertEqual(report["state"], "AUDIT_INVALID")
        self.assertTrue(any("non-CH1 channel-kit contracts" in item for item in report["failures"]))

    def test_readiness_predicate_requires_complete_matching_evidence(self):
        def ready_evidence() -> dict:
            channels = []
            for name in audit.EXPECTED_NON_CH1_CHANNELS:
                channels.append({
                    "channel": name,
                    "state": "READY",
                    "preparation_state": "PREPARED_FOR_PLATFORM_SETUP",
                    "activation_state": "CHECKS_PASS_NOT_LIVE",
                    "kit_issues": [],
                    "implementation_gaps": [],
                    "operational_blockers": [],
                })
            return {
                "failures": [],
                "implementation_gaps": [],
                "canon_conflicts": [],
                "runtime_live": True,
                "pillar_security_report": {
                    "ok": True,
                    "readiness_achieved": True,
                    "trading_unlocked": False,
                    "publishing_performed": False,
                },
                "master_panel_report": {
                    "ok": True,
                    "live_24_7_verified": True,
                    "trading_unlocked": False,
                    "publishing_enabled": False,
                },
                "channel_report": {
                    "contracts_valid": True,
                    "state": "READY",
                    "preparation_state": "PREPARED_FOR_PLATFORM_SETUP",
                    "activation_state": "CHECKS_PASS_NOT_LIVE",
                    "operationally_ready_channels": list(audit.EXPECTED_NON_CH1_CHANNELS),
                    "channels": channels,
                },
            }

        self.assertTrue(audit._readiness_achieved(**ready_evidence()))
        mutations = (
            ("repository gap", lambda report: report.update(implementation_gaps=["missing workflow"])),
            ("canon conflict", lambda report: report.update(canon_conflicts=[{"pillar": "TRADING"}])),
            ("runtime not live", lambda report: report.update(runtime_live=False)),
            ("security not ready", lambda report: report["pillar_security_report"].update(readiness_achieved=False)),
            ("security unlocks trading", lambda report: report["pillar_security_report"].update(trading_unlocked=True)),
            ("security claims publishing", lambda report: report["pillar_security_report"].update(publishing_performed=True)),
            ("panel not verified", lambda report: report["master_panel_report"].update(live_24_7_verified=False)),
            ("panel enables trading", lambda report: report["master_panel_report"].update(trading_unlocked=True)),
            ("panel enables publishing", lambda report: report["master_panel_report"].update(publishing_enabled=True)),
            ("duplicate ready channel", lambda report: report["channel_report"].update(
                operationally_ready_channels=["CH2", "CH2", "CH3", "Instagram"]
            )),
            ("channel row has hold", lambda report: report["channel_report"]["channels"][0].update(
                operational_blockers=["not cleared"]
            )),
        )
        for label, mutate in mutations:
            with self.subTest(evidence=label):
                report = ready_evidence()
                mutate(report)
                self.assertFalse(audit._readiness_achieved(**report))

    def test_successful_audit_does_not_mean_channels_are_ready(self):
        report = audit.evaluate(ROOT, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertTrue(report["ok"])
        self.assertFalse(report["readiness_achieved"])
        self.assertEqual(report["state"], "TARGET_NOT_OPERATIONAL")

    def test_wrong_layer_count_is_a_contract_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["security_layers"].pop()
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("L01-L26" in item for item in report["failures"]))

    def test_ch1_cannot_be_activated_by_a_map_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._copy_inputs(root)
            path = root / audit.MAP_REL
            document = json.loads(path.read_text(encoding="utf-8"))
            document["pillars"][0]["repository_scope"] = "WRITABLE"
            document["pillars"][0]["publisher_enabled_by_this_map"] = True
            document["safety_boundary"]["ch1_write_scope"] = "ALLOW"
            path.write_text(json.dumps(document), encoding="utf-8")
            report = audit.evaluate(root, non_ch1_evaluator=self._blocked_non_ch1)
        self.assertFalse(report["ok"])
        self.assertTrue(any("CH1" in item for item in report["failures"]))


if __name__ == "__main__":
    unittest.main()
