#!/usr/bin/env python3
"""Read-only inventory of the KHATTRI SUPREME V1 target and repo evidence.

This audit never reads CH1 account/configuration files, credentials, private
vaults or trading data. It aggregates only the existing non-CH1 channel-kit
readiness gate and public repository contracts. A design map or passing
contract audit is not deployment, publishing authorization, or 24/7 proof.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path, PurePosixPath
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.channel_kit_operations_gate import evaluate as evaluate_non_ch1  # noqa: E402
from scripts.ch1_workflow_status import CH1_WORKFLOW_FILES  # noqa: E402
from scripts.master_control_panel_gate import evaluate as evaluate_master_control_panel  # noqa: E402
from scripts.pillar_security_contract_gate import evaluate as evaluate_pillar_security  # noqa: E402

MAP_REL = Path("config/supreme-v1-architecture-map.json")
AGENTS_REL = Path("config/agent-registry.json")
CANON_REL = Path("config/canon-continuity-registry.json")
CHANNEL_KIT_REGISTRY_REL = Path("config/channel-kit-registry.json")
EXPECTED_PILLARS = ("CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING")
EXPECTED_NON_CH1_CHANNELS = ("CH2", "Facebook", "CH3", "Instagram")
EXPECTED_PILLAR_KIT_BINDINGS = {
    "CH2": ("CH2", "channel-kits/ch2/kit.json"),
    "FACEBOOK": ("Facebook", "channel-kits/facebook/kit.json"),
    "INSTAGRAM": ("Instagram", "channel-kits/instagram/kit.json"),
    "CH3": ("CH3", "channel-kits/ch3/kit.json"),
}
EXPECTED_FACEBOOK_PRODUCTION_TEAM_BOUNDARY = (
    "OWNER_CONFIRMED_FACEBOOK_TEAM_AND_TOOLCHAIN_SEPARATE_FROM_CH2; "
    "CH2_HASH_BOUND_RELEASE_IS_INPUT_ONLY"
)
EXPECTED_PILLAR_WORK_QUEUES = {
    "CH1": (None, "none", "STATUS_ONLY_NO_QUEUE"),
    "CH2": ("runtime/ch2-autopilot/inbox", "pre_rendered_video_inbox", "EXPECTED_INPUT_NOT_PRESENT_NO_EPISODE_AUTHORING_OR_RENDERING"),
    "FACEBOOK": ("facebook/production/post-queue", "local_post_queue", "LOCAL_ONLY_NOT_POSTED"),
    "INSTAGRAM": ("instagram/production/post-queue", "local_post_queue", "LOCAL_ONLY_NOT_POSTED"),
    "CH3": (None, "none", "NOT_IMPLEMENTED"),
    "TRADING": (None, "none", "LOCKED_NO_QUEUE"),
}
EXPECTED_PILLAR_PUBLISHERS = {
    "CH2": None,
    "FACEBOOK": "scripts/facebook_graph_publish.py",
    "INSTAGRAM": "scripts/instagram_graph_publish.py",
    "CH3": "scripts/ch3_youtube_publish.py",
}
EXPECTED_PIPELINE_PUBLISHER_CODE_PATHS = {
    "CH2": "scripts/ch2_youtube_publish.py",
    "FACEBOOK": "scripts/facebook_graph_publish.py",
    "INSTAGRAM": "scripts/instagram_graph_publish.py",
    "CH3": "scripts/ch3_youtube_publish.py",
}
EXPECTED_PUBLISHER_PIPELINE_MODES = {
    "FACEBOOK": "LOCAL_PIPELINE_AND_QUEUE_WITH_FAIL_CLOSED_GRAPH_API_PUBLISHER_CODE_UNBOUND",
    "INSTAGRAM": "LOCAL_PIPELINE_AND_QUEUE_WITH_FAIL_CLOSED_GRAPH_API_PUBLISHER_CODE_UNBOUND",
    "CH3": "LOCAL_HASH_BOUND_SIGNAL_VALIDATOR_AND_TEXT_PREVIEW_WITH_FAIL_CLOSED_YOUTUBE_PUBLISHER_CODE_UNBOUND_NO_LIVE_FEED",
}
EXPECTED_SUPPORT_COMPONENT_PATHS = {
    "single_channel_control_config": ("config/control-plane.json",),
    "control_plane_coverage_contract": ("config/control-plane-coverage-contract.json",),
    "pipeline_registry": ("config/pipeline-registry.json",),
    "safe_improvement_queue": ("config/safe-improvement-queue.json",),
    "synthetic_retry_planner": ("autopilot/guardian_retry_policy.py",),
    "legacy_heartbeat_probe": ("scripts/heartbeat_watchdog.py",),
    "integration_health_snapshot": ("state/integration-health.json",),
    "local_secret_vault_safety_hold": ("autopilot/secret_vault.py", "autopilot/pillar_secret_vault.py", "tests/test_pillar_secret_vault.py", "docs/SECRET-VAULT.md"),
    "trinetra_owner_security_design": ("config/trinetra-sovereign-mesh-contract.json",),
    "non_ch1_owner_approval_crypto": ("scripts/pillar_owner_approval.py", "scripts/pillar_approval_nonce_store.py", "scripts/pillar_owner_approval_cli.py", "tests/test_pillar_owner_approval.py", "config/pillar-security-contract.json"),
    "pillar_security_contract_gate": ("scripts/pillar_security_contract_gate.py", "config/pillar-security-contract.json", "tests/test_pillar_security_contract_gate.py"),
    "ch1_workflow_metadata_bridge": ("scripts/ch1_workflow_status.py", "scripts/pillar_control_plane_report.py", "tests/test_ch1_workflow_status.py"),
    "one_roof_master_control_panel": (
        "config/master-control-panel.json",
        "config/pillar-brand-signature-contract.json",
        "config/one-roof-extension-hooks.json",
        "scripts/master_control_panel_gate.py",
        "scripts/one_roof_lane_status.py",
        "scripts/one_roof_safe_paths.py",
        "scripts/one_roof_publish_outbox.py",
        "scripts/pillar_control_plane_report.py",
        "scripts/one_roof_github_summary.py",
        ".github/workflows/non-ch1-channel-kit-operations.yml",
        "tests/test_master_control_panel_gate.py",
        "tests/test_one_roof_lane_status.py",
        "tests/test_one_roof_safe_paths.py",
        "tests/test_one_roof_publish_outbox.py",
        "tests/test_one_roof_ch1_isolation.py",
        "tests/test_pillar_control_plane_report.py",
        "tests/test_one_roof_github_summary.py",
        "tests/test_one_roof_workflow_contract.py",
        "docs/MASTER-CONTROL-PANEL.md",
    ),
}
EXPECTED_SUPPORT_COMPONENT_STATES = {
    "single_channel_control_config": "CONFIG_ONLY_SINGLE_CHANNEL_LOOPBACK",
    "control_plane_coverage_contract": "REPORT_ONLY_VERIFIER_COVERAGE",
    "pipeline_registry": "FAIL_CLOSED_REPOSITORY_ALLOWLIST",
    "safe_improvement_queue": "SAFE_VERIFY_REPORT_ONLY",
    "synthetic_retry_planner": "SYNTHETIC_ONLY",
    "legacy_heartbeat_probe": "READ_ONLY_CONTENT_TIMESTAMP",
    "integration_health_snapshot": "STALE_NOT_LIVE_HEALTH",
    "local_secret_vault_safety_hold": "LOCAL_ONLY_SAFETY_HOLD",
    "trinetra_owner_security_design": "DESIGNED_NOT_DEPLOYED",
    "non_ch1_owner_approval_crypto": "LOCAL_CRYPTO_IMPLEMENTED_TESTED_NOT_PROVISIONED",
    "pillar_security_contract_gate": "READ_ONLY_CONTRACT_GATE_TESTED_NOT_DEPLOYMENT",
    "ch1_workflow_metadata_bridge": "LOCAL_READ_ONLY_METADATA_IMPLEMENTED_NOT_LIVE",
    "one_roof_master_control_panel": "READ_ONLY_CONTROL_PANEL_CONTRACTS_VALID_NOT_DEPLOYED",
}
EXPECTED_LAYER_IDS = tuple(f"L{number:02d}" for number in range(1, 27))
EXPECTED_SHARED_WORKFLOW_PATHS = {
    "control_plane_guard": ".github/workflows/control-plane.yml",
    "non_ch1_readiness": ".github/workflows/non-ch1-channel-kit-operations.yml",
    "telegram_status": ".github/workflows/channel-readiness-notify.yml",
    "ch2_inbox_processor": ".github/workflows/ch2-daily-produce.yml",
}
EXPECTED_SHARED_WORKFLOW_IDS = tuple(EXPECTED_SHARED_WORKFLOW_PATHS)
CH1_STANDALONE_WORKFLOW_PREFIX = "ch1-"
EXPECTED_CONTROL_PLANE_STATE = "GITHUB_ACTIONS_READ_ONLY_CONTROL_PLANE_PRESENT_NOT_LIVE_PRODUCTION_SERVICE"
EXPECTED_CONTROL_PLANE_MODEL = "ONE_SHARED_READ_ONLY_CONTROL_PLANE_WITH_SIX_ISOLATED_STATUS_JOBS_AND_SEPARATE_PILLAR_PRODUCTION_LANES"
EXPECTED_CONTROL_PLANE_JOBS = (
    "roof_audit", "ch1_status", "ch2_preflight", "facebook_preflight",
    "instagram_preflight", "ch3_preflight", "trading_lock", "report",
)
EXPECTED_CONTROL_PLANE_CHANNELS = ("CH1", "CH2", "Facebook", "Instagram", "CH3", "Trading")
ALLOWED_LAYER_STATES = {
    "PARTIAL_REPO_ONLY",
    "POLICY_ONLY",
    "LOCKED_BY_CANON",
    "NOT_DEPLOYED",
    "DESIGN_NOT_DEPLOYED",
    "PARTIAL_CH1_ONLY",
    "PARTIAL_NON_CH1_TESTED_NOT_PROVISIONED",
    "PARTIAL_NON_CH1_TESTED_NOT_INTEGRATED",
    "LOCAL_SINGLE_HOST_REPLAY_TESTED_NOT_PRODUCTION",
    "PARTIAL_CHANNEL_SPECIFIC",
    "PARTIAL_NOT_SYSTEM_WIDE",
    "MISSING_CH3_ROLE",
    "NOT_DEPLOYED_NON_CH1",
    "NOT_PROVISIONED",
    "PARTIAL_LOCAL_ONLY",
    "PARTIAL_NOT_PRODUCTION_VERIFIED",
}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read_json(root: Path, relative: Path) -> dict[str, Any] | None:
    """Read only a regular, non-symlink repository file."""
    try:
        root_real = root.resolve(strict=True)
        path = root / relative
        cursor = root
        for part in relative.parts:
            if part in ("", ".", ".."):
                return None
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        if not cursor.is_file() or not cursor.resolve(strict=True).is_relative_to(root_real):
            return None
        value = json.loads(cursor.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _repository_file_state(root: Path, value: Any) -> str:
    """Classify a repository-relative file path without following symlinks.

    ``MISSING`` is an honest implementation gap; malformed paths, symlinks,
    and paths that escape the checkout are unsafe contract failures.
    """
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        return "UNSAFE"
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or "\\" in value or not pure.parts:
        return "UNSAFE"
    relative = Path(*pure.parts)
    try:
        root_real = root.resolve(strict=True)
        cursor = root
        for part in relative.parts:
            if part in ("", ".", ".."):
                return "UNSAFE"
            cursor = cursor / part
            if cursor.is_symlink():
                return "UNSAFE"
        if not cursor.resolve(strict=False).is_relative_to(root_real):
            return "UNSAFE"
        if not cursor.exists():
            return "MISSING"
        return "PRESENT" if cursor.is_file() else "UNSAFE"
    except (OSError, RuntimeError, ValueError):
        return "UNSAFE"


def _safe_repo_file_exists(root: Path, value: Any) -> bool:
    """Require an existing regular repository file without symlink traversal."""
    return _repository_file_state(root, value) == "PRESENT"


def _canon_by_id(document: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    entries = document.get("entries") if isinstance(document, dict) else None
    if not isinstance(entries, list):
        return {}
    return {
        row["id"]: row
        for row in entries
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }


def _readiness_achieved(
    *,
    failures: Any,
    implementation_gaps: Any,
    canon_conflicts: Any,
    runtime_live: Any,
    pillar_security_report: Any,
    master_panel_report: Any,
    channel_report: Any,
) -> bool:
    """Require every repository, policy, channel, and runtime signal to agree."""
    if (
        not isinstance(failures, list) or failures
        or not isinstance(implementation_gaps, list) or implementation_gaps
        or not isinstance(canon_conflicts, list) or canon_conflicts
        or runtime_live is not True
        or not isinstance(pillar_security_report, dict)
        or pillar_security_report.get("ok") is not True
        or pillar_security_report.get("readiness_achieved") is not True
        or pillar_security_report.get("trading_unlocked") is not False
        or pillar_security_report.get("publishing_performed") is not False
        or not isinstance(master_panel_report, dict)
        or master_panel_report.get("ok") is not True
        or master_panel_report.get("live_24_7_verified") is not True
        or master_panel_report.get("trading_unlocked") is not False
        or master_panel_report.get("publishing_enabled") is not False
        or not isinstance(channel_report, dict)
        or channel_report.get("contracts_valid") is not True
        or channel_report.get("state") != "READY"
        or channel_report.get("preparation_state") != "PREPARED_FOR_PLATFORM_SETUP"
        or channel_report.get("activation_state") != "CHECKS_PASS_NOT_LIVE"
    ):
        return False

    ready_channels = channel_report.get("operationally_ready_channels")
    expected = set(EXPECTED_NON_CH1_CHANNELS)
    if (
        not isinstance(ready_channels, list)
        or len(ready_channels) != len(expected)
        or any(not isinstance(name, str) for name in ready_channels)
        or set(ready_channels) != expected
    ):
        return False

    rows = channel_report.get("channels")
    if not isinstance(rows, list) or len(rows) != len(expected):
        return False
    rows_by_name: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            return False
        name = row.get("channel")
        if not isinstance(name, str) or name not in expected or name in rows_by_name:
            return False
        if (
            row.get("state") != "READY"
            or row.get("preparation_state") != "PREPARED_FOR_PLATFORM_SETUP"
            or row.get("activation_state") != "CHECKS_PASS_NOT_LIVE"
        ):
            return False
        for field in ("kit_issues", "implementation_gaps", "operational_blockers"):
            items = row.get(field)
            if not isinstance(items, list) or items:
                return False
        rows_by_name[name] = row
    return set(rows_by_name) == expected


def _pillar_team_inventory(
    root: Path,
    registry: dict[str, Any] | None,
    pipeline_rows: list[Any],
    failures: list[str],
    implementation_gaps: list[str],
) -> list[dict[str, Any]]:
    expected_registry = {key for key, _path in EXPECTED_PILLAR_KIT_BINDINGS.values()}
    if not isinstance(registry, dict):
        failures.append("channel-kit registry is missing or invalid")
        registry = {}
    if registry.get("schema") != "CHANNEL_KIT_REGISTRY_V1":
        failures.append("channel-kit registry schema is invalid")
    if registry.get("managed_channels") != ["CH2", "Facebook", "CH3", "Instagram"]:
        failures.append("channel-kit registry must keep the four existing non-CH1 kits only")
    excluded = registry.get("excluded_channels")
    if not isinstance(excluded, dict) or set(excluded) != {"CH1"}:
        failures.append("channel-kit registry must keep CH1 excluded from non-CH1 production kits")
    ch1_roof_status = registry.get("roof_status_only_channels")
    expected_ch1_roof_status = {
        "CH1": {
            "mode": "OWNER_PROTECTED_READ_ONLY_GITHUB_ACTIONS_RUN_METADATA",
            "workflow_files": list(CH1_WORKFLOW_FILES),
            "workflow_source_read": False,
            "workflow_logs_or_artifacts_read": False,
            "workflow_execution_or_dispatch": False,
            "write_scope": "DENY",
            "readiness_attested": False,
        }
    }
    if ch1_roof_status != expected_ch1_roof_status:
        failures.append("CH1 must be included in the roof only as a fixed, read-only workflow-metadata lane")
    registered_kits = registry.get("kits")
    if not isinstance(registered_kits, dict):
        failures.append("channel-kit registry kit mapping is missing")
        registered_kits = {}
    if set(registered_kits) != expected_registry:
        failures.append("channel-kit registry must contain exactly the four existing non-CH1 kits")

    pipelines_by_id = {
        row["id"]: row
        for row in pipeline_rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    inventory: list[dict[str, Any]] = []
    for pillar_id, (registry_key, expected_path) in EXPECTED_PILLAR_KIT_BINDINGS.items():
        pipeline = pipelines_by_id.get(pillar_id)
        if not isinstance(pipeline, dict):
            continue
        if pipeline.get("kit_registry_key") != registry_key:
            failures.append(f"{pillar_id} must resolve its team/tools from the existing kit registry")
        if registered_kits.get(registry_key) != expected_path:
            failures.append(f"{pillar_id} kit registry path must stay on its existing kit")
        kit = _read_json(root, Path(expected_path))
        if kit is None:
            failures.append(f"{pillar_id} production-team kit is missing, unsafe, or invalid")
            continue
        if kit.get("schema") != "CHANNEL_PRODUCTION_KIT_V1" or kit.get("channel_id") != registry_key:
            failures.append(f"{pillar_id} production-team kit identity is invalid")

        source_policy = kit.get("source_policy")
        allowed_sources = source_policy.get("allowed_channels") if isinstance(source_policy, dict) else None
        if not isinstance(allowed_sources, list) or pipeline.get("source_channels") != allowed_sources:
            failures.append(f"{pillar_id} roof source boundary must match its existing kit policy")

        team = kit.get("production_team")
        team_roles: list[dict[str, Any]] = []
        missing_roles: list[str] = []
        unimplemented_roles: list[str] = []
        implemented_entrypoint_count = 0
        seen_roles: set[str] = set()
        if not isinstance(team, list) or not team:
            failures.append(f"{pillar_id} production team is missing or empty")
            team = []
        for member in team:
            if not isinstance(member, dict):
                failures.append(f"{pillar_id} production team contains a non-object role")
                continue
            role = member.get("role")
            entrypoint = member.get("entrypoint")
            if not isinstance(role, str) or not role.strip() or role in seen_roles:
                failures.append(f"{pillar_id} production team has a missing or duplicate role")
                continue
            seen_roles.add(role)
            if entrypoint is None:
                missing_roles.append(role)
                unimplemented_roles.append(role)
                team_roles.append({"role": role, "entrypoint": None, "implementation_state": "NOT_CONFIGURED"})
                continue

            file_state = _repository_file_state(root, entrypoint)
            if file_state == "UNSAFE":
                failures.append(f"{pillar_id} production team entrypoint is unsafe")
                missing_roles.append(role)
                unimplemented_roles.append(role)
                team_roles.append({"role": role, "entrypoint": None, "implementation_state": "UNSAFE"})
            elif file_state == "MISSING":
                safe_path = PurePosixPath(entrypoint).as_posix()
                unimplemented_roles.append(role)
                implementation_gaps.append(f"{pillar_id} production role {role} entrypoint is not implemented: {safe_path}")
                team_roles.append({"role": role, "entrypoint": safe_path, "implementation_state": "NOT_IMPLEMENTED"})
            else:
                safe_path = PurePosixPath(entrypoint).as_posix()
                implemented_entrypoint_count += 1
                team_roles.append({"role": role, "entrypoint": safe_path, "implementation_state": "IMPLEMENTED"})

        gates = kit.get("security_gates")
        if not isinstance(gates, list) or any(not isinstance(item, str) or not item for item in gates):
            failures.append(f"{pillar_id} security-gate inventory is invalid")
            gates = []
        else:
            safe_gates: list[str] = []
            for gate in gates:
                file_state = _repository_file_state(root, gate)
                if file_state == "UNSAFE":
                    failures.append(f"{pillar_id} security-gate path is unsafe")
                else:
                    safe_gate = PurePosixPath(gate).as_posix()
                    safe_gates.append(safe_gate)
                    if file_state == "MISSING":
                        implementation_gaps.append(f"{pillar_id} security gate is not implemented: {safe_gate}")
            gates = safe_gates

        publishing = kit.get("publishing")
        if not isinstance(publishing, dict) or publishing.get("default_enabled") is not False:
            failures.append(f"{pillar_id} publisher must remain disabled by default")
            publishing = publishing if isinstance(publishing, dict) else {}
        publisher = publishing.get("publisher")
        publisher_implemented = False
        expected_publisher = EXPECTED_PILLAR_PUBLISHERS[pillar_id]
        if publisher != expected_publisher:
            failures.append(f"{pillar_id} publisher binding must match its existing kit contract")
            publisher = None
        elif publisher is not None:
            publisher_state = _repository_file_state(root, publisher)
            if publisher_state == "UNSAFE":
                failures.append(f"{pillar_id} publisher implementation path is unsafe")
                publisher = None
            elif publisher_state == "MISSING":
                safe_publisher = PurePosixPath(publisher).as_posix()
                implementation_gaps.append(f"{pillar_id} publisher implementation is not present: {safe_publisher}")
                publisher = safe_publisher
            else:
                publisher = PurePosixPath(publisher).as_posix()
                publisher_implemented = True

        scheduler = kit.get("scheduler")
        scheduler_workflow = scheduler.get("workflow") if isinstance(scheduler, dict) else None
        if not isinstance(scheduler, dict):
            failures.append(f"{pillar_id} scheduler contract is missing")
        else:
            scheduler_state = _repository_file_state(root, scheduler_workflow)
            if scheduler_state == "UNSAFE":
                failures.append(f"{pillar_id} scheduled workflow path is unsafe")
                scheduler_workflow = None
            elif scheduler_state == "MISSING":
                safe_workflow = PurePosixPath(scheduler_workflow).as_posix()
                implementation_gaps.append(f"{pillar_id} scheduled workflow is not implemented: {safe_workflow}")
                scheduler_workflow = safe_workflow
            else:
                scheduler_workflow = PurePosixPath(scheduler_workflow).as_posix()

        identity = kit.get("identity")
        identity_scope = identity.get("identity_scope") if isinstance(identity, dict) else None

        inventory.append({
            "pillar": pillar_id,
            "registry_key": registry_key,
            "kit_path": expected_path,
            "identity_scope": identity_scope if isinstance(identity_scope, str) else "UNKNOWN",
            "source_channels": allowed_sources if isinstance(allowed_sources, list) else [],
            "team_roles": team_roles,
            "team_role_count": len(team_roles),
            "configured_tool_entrypoint_count": len(team_roles) - len(missing_roles),
            "implemented_tool_entrypoint_count": implemented_entrypoint_count,
            "missing_tool_roles": missing_roles,
            "unimplemented_tool_roles": unimplemented_roles,
            "security_gates": gates,
            "publisher": publisher,
            "publisher_implemented": publisher_implemented,
            "publisher_disabled_by_default": publishing.get("default_enabled") is False,
            "readiness_workflow": scheduler_workflow if isinstance(scheduler_workflow, str) else None,
        })

    inventory_by_id = {row["pillar"]: row for row in inventory}
    ch2_team = inventory_by_id.get("CH2", {})
    facebook_team = inventory_by_id.get("FACEBOOK", {})
    ch2_roles = {row["role"] for row in ch2_team.get("team_roles", []) if isinstance(row, dict)}
    facebook_roles = {row["role"] for row in facebook_team.get("team_roles", []) if isinstance(row, dict)}
    ch2_tools = {
        row["entrypoint"] for row in ch2_team.get("team_roles", [])
        if isinstance(row, dict) and isinstance(row.get("entrypoint"), str)
    }
    facebook_tools = {
        row["entrypoint"] for row in facebook_team.get("team_roles", [])
        if isinstance(row, dict) and isinstance(row.get("entrypoint"), str)
    }
    if ch2_roles & facebook_roles:
        failures.append("Facebook production roles must remain separate from CH2")
    if ch2_tools & facebook_tools:
        failures.append("Facebook production tools must remain separate from CH2")
    return inventory


def _ch1_workflow_inventory(
    root: Path,
    failures: list[str],
    implementation_gaps: list[str],
) -> dict[str, Any]:
    """Inventory CH1 filenames only; do not inspect or execute their contents.

    The shared roof may display GitHub Actions run metadata for this fixed
    allowlist, but this offline audit never calls GitHub, reads workflow source,
    logs or artifacts, dispatches a workflow, or implies CH1 readiness.
    """
    workflow_dir = root / ".github" / "workflows"
    try:
        root_real = root.resolve(strict=True)
        if workflow_dir.is_symlink() or not workflow_dir.is_dir():
            raise OSError("workflow directory is missing or linked")
        if not workflow_dir.resolve(strict=True).is_relative_to(root_real):
            raise OSError("workflow directory escapes repository root")
        standalone = sorted(
            path.name
            for path in workflow_dir.iterdir()
            if path.name.casefold().startswith(CH1_STANDALONE_WORKFLOW_PREFIX)
            and path.suffix.casefold() in {".yml", ".yaml"}
        )
    except (OSError, RuntimeError):
        failures.append("CH1 workflow directory cannot be inventoried safely")
        return {
            "inventory_complete": False,
            "state": "INVENTORY_UNAVAILABLE",
            "standalone_workflow_count": None,
            "workflow_filenames": None,
            "metadata_allowlist": list(CH1_WORKFLOW_FILES),
            "metadata_allowlist_matches_inventory": False,
            "workflow_run_metadata_included_in_roof": True,
            "workflow_metadata_scope": "FIXED_ALLOWLIST_GITHUB_ACTIONS_RUN_METADATA_ONLY",
            "workflow_contents_read": False,
            "workflow_logs_or_artifacts_read": False,
            "workflow_execution_attempted": False,
            "workflow_dispatch_attempted": False,
            "readiness_attested": False,
        }
    allowlist_matches = tuple(standalone) == tuple(sorted(CH1_WORKFLOW_FILES))
    if not standalone:
        implementation_gaps.append(
            "No standalone CH1 workflow files are present in this checkout; the fixed metadata allowlist cannot be locally verified."
        )
    elif not allowlist_matches:
        failures.append("CH1 Actions metadata allowlist must match the existing CH1 workflow filenames exactly")
    return {
        "inventory_complete": True,
        "state": "EXISTING_CH1_WORKFLOWS_INCLUDED_STATUS_ONLY" if standalone else "NO_STANDALONE_CH1_WORKFLOWS_FOUND",
        "standalone_workflow_count": len(standalone),
        "workflow_filenames": standalone,
        "metadata_allowlist": list(CH1_WORKFLOW_FILES),
        "metadata_allowlist_matches_inventory": allowlist_matches,
        "workflow_run_metadata_included_in_roof": True,
        "workflow_metadata_scope": "FIXED_ALLOWLIST_GITHUB_ACTIONS_RUN_METADATA_ONLY",
        "workflow_contents_read": False,
        "workflow_logs_or_artifacts_read": False,
        "workflow_execution_attempted": False,
        "workflow_dispatch_attempted": False,
        "readiness_attested": False,
    }


def _repository_directory_state(root: Path, value: str) -> str:
    """Inspect a fixed queue path without following links or reading its contents."""
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or "\\" in value or not pure.parts:
        return "UNSAFE"
    relative = Path(*pure.parts)
    try:
        if root.is_symlink() or not root.is_dir():
            return "UNSAFE"
        root_real = root.resolve(strict=True)
        cursor = root
        for index, part in enumerate(relative.parts):
            if part in ("", ".", ".."):
                return "UNSAFE"
            cursor = cursor / part
            if cursor.is_symlink():
                return "UNSAFE"
            if not cursor.exists():
                return "MISSING"
            if index < len(relative.parts) - 1 and not cursor.is_dir():
                return "UNSAFE"
        resolved = cursor.resolve(strict=True)
        if not resolved.is_relative_to(root_real) or not resolved.is_dir():
            return "UNSAFE"
        return "PRESENT"
    except (OSError, RuntimeError, ValueError):
        return "UNSAFE"


def _queue_inventory(root: Path, failures: list[str]) -> dict[str, Any]:
    """Report only per-pillar queue-directory presence, never queue contents."""
    rows: list[dict[str, Any]] = []
    queue_paths: list[str] = []
    no_queue_states = {
        "CH1": "STATUS_ONLY_NO_QUEUE",
        "CH3": "NO_QUEUE_DESIGNATED_NOT_IMPLEMENTED",
        "TRADING": "LOCKED_NO_QUEUE",
    }
    for pillar_id, (relative, queue_type, _contract_state) in EXPECTED_PILLAR_WORK_QUEUES.items():
        directory_present: bool | None = None
        if relative is None:
            state = no_queue_states[pillar_id]
        else:
            queue_paths.append(relative)
            observed = _repository_directory_state(root, relative)
            if observed == "UNSAFE":
                failures.append(f"{pillar_id} work queue directory is unsafe")
                state = "UNSAFE_PATH"
            elif observed == "MISSING":
                state = {
                    "CH2": "INPUT_DIRECTORY_ABSENT",
                    "FACEBOOK": "LOCAL_QUEUE_DIRECTORY_ABSENT",
                    "INSTAGRAM": "LOCAL_QUEUE_DIRECTORY_ABSENT",
                }[pillar_id]
                directory_present = False
            else:
                state = {
                    "CH2": "EPHEMERAL_INPUT_DIRECTORY_PRESENT_NOT_DURABLE",
                    "FACEBOOK": "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ",
                    "INSTAGRAM": "LOCAL_QUEUE_DIRECTORY_PRESENT_CONTENTS_NOT_READ",
                }[pillar_id]
                directory_present = True
        rows.append({
            "pillar": pillar_id,
            "queue_type": queue_type,
            "path": relative,
            "state": state,
            "directory_present": directory_present,
            "contents_read": False,
            "publishing_performed": False,
        })
    return {
        "schema": "KHATTRI_ONE_ROOF_QUEUE_INVENTORY_V1",
        "state": "ISOLATED_QUEUE_PATHS_INVENTORIED",
        "queues": rows,
        "queue_paths_are_separate": len(queue_paths) == len(set(queue_paths)),
        "queue_contents_read": False,
        "external_network_calls": 0,
        "publishing_performed": False,
    }


def _existing_support_components(
    root: Path,
    topology: dict[str, Any],
    failures: list[str],
) -> list[dict[str, Any]]:
    rows = topology.get("existing_support_components")
    expected_ids = tuple(EXPECTED_SUPPORT_COMPONENT_PATHS)
    actual_ids = [row.get("id") for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    if tuple(actual_ids) != expected_ids:
        failures.append("existing support-component inventory must match the discovered repository components")
    by_id = {
        row["id"]: row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    } if isinstance(rows, list) else {}

    inventory: list[dict[str, Any]] = []
    for component_id, expected_paths in EXPECTED_SUPPORT_COMPONENT_PATHS.items():
        row = by_id.get(component_id)
        if not isinstance(row, dict):
            continue
        if row.get("evidence") != list(expected_paths):
            failures.append(f"{component_id} evidence paths must reuse the existing repository files")
        for path in expected_paths:
            if not _safe_repo_file_exists(root, path):
                failures.append(f"{component_id} evidence file is missing or unsafe")
        expected_state = EXPECTED_SUPPORT_COMPONENT_STATES[component_id]
        if row.get("repository_state") != expected_state:
            failures.append(f"{component_id} must not overstate its repository evidence state")
        boundary = row.get("reuse_boundary")
        if not isinstance(boundary, str) or not boundary.strip():
            failures.append(f"{component_id} reuse boundary is missing")
            boundary = "UNKNOWN"
        inventory.append({
            "id": component_id,
            "evidence": list(expected_paths),
            "repository_state": expected_state,
            "reuse_boundary": boundary,
        })
    return inventory


def evaluate(
    root: Path = ROOT,
    *,
    non_ch1_evaluator: Callable[[Path], dict[str, Any]] = evaluate_non_ch1,
) -> dict[str, Any]:
    failures: list[str] = []
    implementation_gaps: list[str] = []
    ch1_workflow_inventory = _ch1_workflow_inventory(root, failures, implementation_gaps)
    architecture = _read_json(root, MAP_REL)
    agents = _read_json(root, AGENTS_REL)
    canon_document = _read_json(root, CANON_REL)
    kit_registry = _read_json(root, CHANNEL_KIT_REGISTRY_REL)
    canon = _canon_by_id(canon_document)

    if architecture is None:
        return {
            "schema": "KHATTRI_SUPREME_V1_SYSTEM_AUDIT_V1",
            "ok": False,
            "state": "INVALID_ARCHITECTURE_MAP",
            "failures": ["architecture map is missing, unsafe, or invalid JSON"],
            "ch1_channel_files_read": False,
            "ch1_channel_files_written": False,
            "owner_credentials_read": False,
            "external_network_calls": 0,
            "publishing_performed": False,
            "trading_executed": False,
        }

    if architecture.get("schema") != "KHATTRI_SUPREME_V1_ARCHITECTURE_MAP_V1":
        failures.append("architecture map schema is invalid")
    if canon_document is None:
        failures.append("canon registry is missing or invalid; no canon lock may be assumed released")
    elif not {"CANON-INSTAGRAM", "CANON-FINANCE"}.issubset(canon):
        failures.append("Instagram and finance canon entries must both be present")
    vision = architecture.get("vision")
    if not isinstance(vision, dict):
        failures.append("vision target is missing")
        vision = {}

    pillars = architecture.get("pillars")
    pillar_ids = [row.get("id") for row in pillars if isinstance(row, dict)] if isinstance(pillars, list) else []
    if tuple(pillar_ids) != EXPECTED_PILLARS:
        failures.append("pillar inventory must be exactly CH1, CH2, FACEBOOK, INSTAGRAM, CH3, TRADING in canonical order")
    if vision.get("entertainment_pillar_count") != 5 or vision.get("trading_pillar_count") != 1:
        failures.append("target must declare five entertainment pillars and one trading pillar")
    if vision.get("security_layer_target") != 26:
        failures.append("target security-layer count must be 26")
    if vision.get("agent_target") != 36:
        failures.append("target agent count must remain the requested 36")

    topology = architecture.get("workflow_orchestration")
    if not isinstance(topology, dict):
        failures.append("single-roof workflow topology is missing")
        topology = {}
    if topology.get("state") != EXPECTED_CONTROL_PLANE_STATE:
        failures.append("workflow topology must describe the read-only GitHub control plane without claiming production operation")
    if topology.get("model") != EXPECTED_CONTROL_PLANE_MODEL:
        failures.append("workflow topology must keep one shared read-only control plane and isolated pillar production lanes")
    if topology.get("production_team_and_tool_inventory_source") != (
        "config/channel-kit-registry.json resolves the four non-CH1 kits and the CH1 status-only roster entry; "
        "this roof map does not duplicate team definitions"
    ):
        failures.append("roof team/tool inventory must reuse the existing kits and CH1 status-only registry entry")
    shared_workflows = topology.get("shared_workflows")
    shared_workflows = shared_workflows if isinstance(shared_workflows, list) else []
    workflow_ids = [row.get("id") for row in shared_workflows if isinstance(row, dict)]
    if tuple(workflow_ids) != EXPECTED_SHARED_WORKFLOW_IDS:
        failures.append("shared workflow inventory must match the existing control, audit, Telegram, and CH2 workflows")
    for row in shared_workflows:
        if not isinstance(row, dict):
            failures.append("shared workflow entries must be objects")
            continue
        path = row.get("path")
        workflow_id = row.get("id")
        expected_path = EXPECTED_SHARED_WORKFLOW_PATHS.get(workflow_id) if isinstance(workflow_id, str) else None
        if expected_path is None or path != expected_path:
            failures.append(f"{workflow_id or '<unknown>'} workflow path does not match the existing roof component")
            continue
        workflow_file_state = _repository_file_state(root, path)
        if workflow_file_state == "UNSAFE":
            failures.append(f"{workflow_id or '<unknown>'} workflow path is unsafe")
        elif workflow_file_state == "MISSING":
            implementation_gaps.append(f"{workflow_id or '<unknown>'} workflow is not present in this checkout: {path}")
        if workflow_id == "non_ch1_readiness":
            expected_access = (
                "per-job contents:read only where source checkout is required; CH1 marker and Trading receive none; "
                "report job alone has actions:read for allowlisted CH1 run metadata"
            )
            expected_ch1_metadata_scope = (
                "FIXED_ALLOWLIST_GITHUB_ACTIONS_RUN_METADATA_ONLY; "
                "NO_SOURCE_LOG_ARTIFACT_SECRET_READ_OR_DISPATCH"
            )
            if row.get("mode") != "SIX_PILLAR_ISOLATED_READ_ONLY_JOBS_WITH_SANITIZED_REPORT":
                failures.append("shared pillar control-plane mode must remain isolated and read-only")
            channels = row.get("channels")
            jobs = row.get("jobs")
            if not isinstance(channels, list) or tuple(channels) != EXPECTED_CONTROL_PLANE_CHANNELS:
                failures.append("shared pillar control-plane inventory must include exactly the six protected pillars")
            if not isinstance(jobs, list) or tuple(jobs) != EXPECTED_CONTROL_PLANE_JOBS:
                failures.append("shared pillar control-plane jobs must match the isolated workflow")
            if row.get("default_permissions") != "none" or row.get("pillar_jobs_access") != expected_access:
                failures.append("shared pillar control-plane permissions must remain least-privilege")
            if row.get("report_access") != ["actions:read", "contents:read"]:
                failures.append("shared run-report job must use read-only Actions and contents permissions")
            if row.get("ch1_workflow_metadata_read_scope") != expected_ch1_metadata_scope:
                failures.append("CH1 report scope must be fixed workflow-run metadata only, with no source/log/artifact read or dispatch")
            if row.get("publisher_or_financial_actions") is not False:
                failures.append("shared pillar control plane must not publish or perform financial actions")
            if type(row.get("report_artifact_retention_days")) is not int or row.get("report_artifact_retention_days") != 14:
                failures.append("shared control-plane report retention must remain bounded to 14 days")
            if row.get("contains_media_or_secrets") is not False:
                failures.append("shared control-plane artifacts must exclude media and secrets")
        elif workflow_id == "telegram_status":
            if (
                row.get("mode") != "PILLAR_AND_ROOF_FILE_STATUS_PLUS_READ_ONLY_ACTIONS_RUN_HISTORY"
                or row.get("actions_permission") != "actions:read"
                or row.get("consolidated_telegram_stream") is not True
                or row.get("default_branch_only") is not True
                or row.get("scheduled_owner_opt_in_required") is not True
                or row.get("live_heartbeat") is not False
            ):
                failures.append("Telegram status workflow must remain consolidated, owner-opt-in, read-only, and non-heartbeat")
        elif workflow_id == "ch2_inbox_processor":
            if (
                row.get("mode") != "OWNER_GATED_EPHEMERAL_PRE_RENDERED_INBOX_PROCESSOR"
                or row.get("default_branch_only") is not True
                or row.get("workflow_creates_or_renders_episode") is not False
                or row.get("cross_run_queue_persistence") is not False
                or row.get("cross_run_publish_reconciliation") is not False
                or row.get("same_run_rerun_blocked") is not True
                or row.get("telegram_delivery") != "CONSOLIDATED_NOTIFIER_ONLY"
            ):
                failures.append("CH2 inbox workflow must disclose ephemeral input/state and block same-run reruns")
    global_rules = topology.get("global_rules")
    if not isinstance(global_rules, dict):
        failures.append("workflow isolation rules are missing")
        global_rules = {}
    required_global_rules = {
        "credentials_shared_between_pillars": False,
        "queues_shared_between_pillars": False,
        "cross_pillar_inputs_default": False,
        "fail_closed": True,
        "blind_publish_retry": False,
        "master_plane_can_publish": False,
        "master_plane_can_trade": False,
        "telegram_chat_count_target": 1,
    }
    for key, expected in required_global_rules.items():
        if global_rules.get(key) != expected:
            failures.append(f"workflow isolation rule must keep {key}={expected}")
    health_retry = topology.get("health_and_retry")
    expected_health_retry = {
        "run_state_source": "per-job GitHub Actions result and allowlisted status output",
        "heartbeat_source": "latest completed scheduled run metadata for the shared control-plane workflow",
        "heartbeat_state_is_live_host_evidence": False,
        "schedule_best_effort": True,
        "read_only_control_jobs_are_idempotent": True,
        "ambiguous_external_action": "HOLD_FOR_RECONCILIATION",
        "blind_external_publish_retry": False,
        "publisher_reconciliation_implemented_by_shared_control_plane": False,
    }
    if health_retry != expected_health_retry:
        failures.append("workflow health and retry contract must remain read-only, best-effort, and fail-closed")
    storage_roles = topology.get("storage_roles")
    expected_storage_roles = {
        "github": "Code, workflow definitions, policy, and sanitized 14-day GitHub Actions run-report artifacts; never secrets or media",
        "google_drive": "Reserved for verified immutable release and receipt storage only; workflow integration and live authorization are not verified",
        "dropbox": "Reserved optional secondary mirror only after matching a verified release hash; workflow integration is not configured",
        "drive_or_dropbox_is_secret_vault": False,
        "drive_or_dropbox_is_live_runtime": False,
    }
    if storage_roles != expected_storage_roles:
        failures.append("storage roles must keep reports/releases separate from secrets and runtime state")
    pipeline_rows = topology.get("pillar_pipelines")
    pipeline_rows = pipeline_rows if isinstance(pipeline_rows, list) else []
    pipeline_ids = [row.get("id") for row in pipeline_rows if isinstance(row, dict)]
    if tuple(pipeline_ids) != EXPECTED_PILLARS:
        failures.append("workflow topology must map all six isolated pillars in canonical order")
    pipelines_by_id = {
        row["id"]: row
        for row in pipeline_rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    ch1_pipeline = pipelines_by_id.get("CH1", {})
    if (
        ch1_pipeline.get("mode") != "OWNER_PROTECTED_INCLUDED_STATUS_ONLY_NO_WRITE"
        or ch1_pipeline.get("roof_status_scope") != "READ_ONLY_FIXED_ALLOWLISTED_GITHUB_ACTIONS_RUN_METADATA"
    ):
        failures.append("CH1 must be included in the roof status view while remaining outside its write/dispatch path")
    if pipelines_by_id.get("TRADING", {}).get("mode") != "LOCKED_NO_AGENT_ACCESS_NO_EXECUTION":
        failures.append("Trading must stay locked and non-executing")
    if pipelines_by_id.get("FACEBOOK", {}).get("source_channels") != ["CH2"]:
        failures.append("Facebook source flow must remain explicitly CH2-only")
    if pipelines_by_id.get("FACEBOOK", {}).get("production_team_boundary") != EXPECTED_FACEBOOK_PRODUCTION_TEAM_BOUNDARY:
        failures.append("Facebook must keep its own production team/toolchain and use CH2 release only as an input")
    if pipelines_by_id.get("INSTAGRAM", {}).get("source_channels") != []:
        failures.append("Instagram must not receive cross-pillar inputs by default")
    if pipelines_by_id.get("CH3", {}).get("source_channels") != ["CH3"]:
        failures.append("CH3 must remain source-isolated")
    for pillar_id, expected_path in EXPECTED_PIPELINE_PUBLISHER_CODE_PATHS.items():
        pipeline = pipelines_by_id.get(pillar_id, {})
        if pipeline.get("publisher_code_path") != expected_path:
            failures.append(f"{pillar_id} publisher code inventory must match its existing local entrypoint")
        if pipeline.get("publisher_enabled_by_master") is not False:
            failures.append(f"{pillar_id} publisher must remain disabled by the master map")
        path_state = _repository_file_state(root, expected_path)
        if path_state == "UNSAFE":
            failures.append(f"{pillar_id} publisher code path is unsafe")
        elif path_state == "MISSING":
            implementation_gaps.append(f"{pillar_id} publisher code is not present: {expected_path}")
    for pillar_id, expected_mode in EXPECTED_PUBLISHER_PIPELINE_MODES.items():
        if pipelines_by_id.get(pillar_id, {}).get("mode") != expected_mode:
            failures.append(f"{pillar_id} pipeline mode must distinguish publisher code from owner authorization")
    ch2_queue = pipelines_by_id.get("CH2", {}).get("work_queue", {})
    if (
        not isinstance(ch2_queue, dict)
        or ch2_queue.get("persistence") != "RUNNER_LOCAL_EPHEMERAL_NOT_CARRIED_ACROSS_RUNS"
        or pipelines_by_id.get("CH2", {}).get("cross_run_publish_reconciliation") is not False
    ):
        failures.append("CH2 queue must remain explicitly ephemeral until durable state and reconciliation exist")
    observed_queue_paths: dict[str, str] = {}
    for pillar_id, expected_queue in EXPECTED_PILLAR_WORK_QUEUES.items():
        pipeline = pipelines_by_id.get(pillar_id, {})
        queue = pipeline.get("work_queue") if isinstance(pipeline, dict) else None
        if not isinstance(queue, dict) or (
            queue.get("path"), queue.get("type"), queue.get("state")
        ) != expected_queue:
            failures.append(f"{pillar_id} work queue must match its isolated existing input/queue contract")
            continue
        queue_path = queue.get("path")
        if queue_path is not None:
            pure_queue_path = PurePosixPath(queue_path)
            if pure_queue_path.is_absolute() or ".." in pure_queue_path.parts or "\\" in queue_path:
                failures.append(f"{pillar_id} work queue path must be repository-relative and pillar-scoped")
                continue
            if queue_path in observed_queue_paths:
                failures.append(f"{pillar_id} work queue must not be shared with {observed_queue_paths[queue_path]}")
            else:
                observed_queue_paths[queue_path] = pillar_id
    for protected_pillar in ("CH1", "TRADING"):
        if "kit_registry_key" in pipelines_by_id.get(protected_pillar, {}):
            failures.append(f"{protected_pillar} must not be mapped to a non-CH1 channel kit")
    queue_inventory = _queue_inventory(root, failures)
    pillar_team_inventory = _pillar_team_inventory(root, kit_registry, pipeline_rows, failures, implementation_gaps)
    existing_support_components = _existing_support_components(root, topology, failures)

    layers = architecture.get("security_layers")
    layer_ids = [row.get("id") for row in layers if isinstance(row, dict)] if isinstance(layers, list) else []
    if tuple(layer_ids) != EXPECTED_LAYER_IDS:
        failures.append("security inventory must contain unique, ordered layer IDs L01-L26")
    layer_states: dict[str, int] = {}
    if isinstance(layers, list):
        for row in layers:
            if not isinstance(row, dict):
                continue
            state = row.get("repository_state")
            if not isinstance(state, str) or state not in ALLOWED_LAYER_STATES:
                failures.append(f"{row.get('id', '<unknown>')} has an unknown repository evidence state")
                continue
            layer_states[state] = layer_states.get(state, 0) + 1
            evidence = row.get("evidence")
            if not isinstance(evidence, list) or any(not isinstance(path, str) for path in evidence):
                failures.append(f"{row.get('id', '<unknown>')} evidence must be a list of repository paths")

    safety = architecture.get("safety_boundary")
    if not isinstance(safety, dict):
        failures.append("safety boundary is missing")
        safety = {}
    for key in (
        "ch1_runtime_or_account_mutation",
        "secret_values_in_repository_or_chat",
        "agent_self_approval",
        "agent_external_publish_by_default",
        "agent_money_movement_by_default",
        "reporting_a_missing_prerequisite_as_pass",
        "signatures_granting_rights_or_account_authority",
    ):
        if safety.get(key) is not False:
            failures.append(f"safety boundary must keep {key}=false")
    if safety.get("ch1_write_scope") != "DENY":
        failures.append("CH1 write scope must remain DENY")

    pillar_rows = {
        row["id"]: row
        for row in pillars
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    } if isinstance(pillars, list) else {}
    ch1 = pillar_rows.get("CH1", {})
    if ch1.get("repository_scope") != "OWNER_PROTECTED_NO_WRITE" or ch1.get("publisher_enabled_by_this_map") is not False:
        failures.append("CH1 must remain owner-protected and excluded from activation")
    trading = pillar_rows.get("TRADING", {})
    if trading.get("money_movement_enabled_by_this_map") is not False or trading.get("publisher_enabled_by_this_map") is not False:
        failures.append("trading must remain non-executing in this repository map")

    runtime_inventory = architecture.get("current_agent_inventory")
    if not isinstance(runtime_inventory, dict):
        failures.append("current agent inventory is missing")
        runtime_inventory = {}
    actual_runtime = agents.get("runtime_agents") if isinstance(agents, dict) else None
    actual_creative = agents.get("creative_agents") if isinstance(agents, dict) else None
    if not isinstance(actual_runtime, list) or not isinstance(actual_creative, list):
        failures.append("agent registry lists are missing")
        actual_runtime = actual_runtime if isinstance(actual_runtime, list) else []
        actual_creative = actual_creative if isinstance(actual_creative, list) else []
    inventory_counts = {
        "runtime_agent_names_configured": len(actual_runtime),
        "creative_agent_names_configured": len(actual_creative),
        "configured_name_total": len(actual_runtime) + len(actual_creative),
        "target_agent_count": vision.get("agent_target"),
        "counts_are_live_workers": False,
    }
    for key in ("runtime_agent_names_configured", "creative_agent_names_configured", "configured_name_total", "target_agent_count"):
        if runtime_inventory.get(key) != inventory_counts.get(key):
            failures.append(f"agent inventory drift: {key}")
    rules = agents.get("rules") if isinstance(agents, dict) else None
    if not isinstance(rules, dict) or rules.get("agent_money_or_trading_permission") is not False:
        failures.append("agent registry must keep money/trading permission disabled")

    canon_conflicts: list[dict[str, str]] = []
    instagram_canon = canon.get("CANON-INSTAGRAM")
    if instagram_canon and instagram_canon.get("status") == "RESERVED":
        canon_conflicts.append({
            "pillar": "INSTAGRAM",
            "state": "RESERVED_PENDING_OWNER_CONCEPT",
            "effect": "The requested active pillar conflicts with the current repository canon; this audit does not supersede it.",
        })
    finance_canon = canon.get("CANON-FINANCE")
    if finance_canon and finance_canon.get("status") == "LOCKED_CANON":
        canon_conflicts.append({
            "pillar": "TRADING",
            "state": "LOCKED_CANON",
            "effect": "Agent access and financial action remain denied; this audit does not unlock trading.",
        })

    try:
        pillar_security_report = evaluate_pillar_security(root)
    except Exception as exc:  # report only a safe failure category, never contract text
        pillar_security_report = {
            "ok": False,
            "state": "SECURITY_CONTRACT_AUDIT_ERROR",
            "failures": [f"security contract gate failed safely ({type(exc).__name__})"],
            "readiness_achieved": False,
            "secrets_read_or_written": False,
            "publishing_performed": False,
        }
        failures.append(f"pillar security contract audit failed safely ({type(exc).__name__})")
    if pillar_security_report.get("ok") is not True:
        failures.append("pillar security contract is invalid or unavailable")

    try:
        master_panel_report = evaluate_master_control_panel(root)
    except Exception as exc:  # report only a safe failure category, never contract text
        master_panel_report = {
            "ok": False,
            "state": "MASTER_CONTROL_PANEL_AUDIT_ERROR",
            "failures": [f"master control panel gate failed safely ({type(exc).__name__})"],
            "publishing_enabled": False,
            "trading_unlocked": False,
            "live_24_7_verified": False,
            "secrets_read_or_written": False,
        }
        failures.append(f"master control panel audit failed safely ({type(exc).__name__})")
    if master_panel_report.get("ok") is not True:
        failures.append("master control panel contracts are invalid or unavailable")

    try:
        channel_report = non_ch1_evaluator(root)
    except Exception as exc:  # report a safe failure category, never exception text or file contents
        channel_report = {
            "state": "AUDIT_ERROR",
            "contracts_valid": False,
            "channels": [],
            "external_network_calls": 0,
            "owner_credentials_read": False,
            "publishing_performed": False,
        }
        failures.append(f"non-CH1 channel audit failed safely ({type(exc).__name__})")
    if channel_report.get("contracts_valid") is not True:
        failures.append("non-CH1 channel-kit contracts are invalid or unavailable")
    runtime = architecture.get("runtime")
    if not isinstance(runtime, dict):
        failures.append("runtime truth record is missing")
        runtime = {}
    runtime_live = (
        runtime.get("live_host_heartbeat_attested") is True
        and runtime.get("durable_publisher_runtime_deployed") is True
    )
    workflow_topology_report = {
        "state": topology.get("state"),
        "model": topology.get("model"),
        "ch1_workflow_inventory": ch1_workflow_inventory,
        "global_rules": global_rules,
        "shared_workflows": [
            {
                "id": row.get("id"),
                "path": row.get("path"),
                "schedule": row.get("schedule"),
                "mode": row.get("mode"),
                "channels": row.get("channels"),
                "jobs": row.get("jobs"),
                "default_permissions": row.get("default_permissions"),
                "report_access": row.get("report_access"),
                "ch1_workflow_metadata_read_scope": row.get("ch1_workflow_metadata_read_scope"),
                "actions_permission": row.get("actions_permission"),
                "consolidated_telegram_stream": row.get("consolidated_telegram_stream"),
                "default_branch_only": row.get("default_branch_only"),
                "telegram_delivery": row.get("telegram_delivery"),
                "report_artifact_retention_days": row.get("report_artifact_retention_days"),
            }
            for row in shared_workflows if isinstance(row, dict)
        ],
        "health_and_retry": health_retry,
        "storage_roles": storage_roles,
        "queue_inventory": queue_inventory,
        "pillar_pipelines": [
            {
                "id": row.get("id"),
                "mode": row.get("mode"),
                "roof_status_scope": row.get("roof_status_scope"),
                "workflow_path": row.get("workflow_path"),
                "source_channels": row.get("source_channels"),
                "production_team_boundary": row.get("production_team_boundary"),
                "work_queue": row.get("work_queue"),
                "publisher_code_path": row.get("publisher_code_path"),
                "publisher_code_present": (
                    _repository_file_state(root, EXPECTED_PIPELINE_PUBLISHER_CODE_PATHS[row.get("id")]) == "PRESENT"
                    if isinstance(row.get("id"), str) and row.get("id") in EXPECTED_PIPELINE_PUBLISHER_CODE_PATHS
                    else False
                ),
                "publisher_enabled_by_master": row.get("publisher_enabled_by_master"),
                "cross_run_publish_reconciliation": row.get("cross_run_publish_reconciliation"),
            }
            for row in pipeline_rows if isinstance(row, dict)
        ],
        "existing_support_components": existing_support_components,
    }
    channel_preparation = channel_report.get("preparation_state")
    if channel_preparation not in {"PREPARED_FOR_PLATFORM_SETUP", "PREPARATION_IN_PROGRESS", "CONTRACT_REVIEW_REQUIRED"}:
        channel_preparation = "UNKNOWN"
    channel_activation = channel_report.get("activation_state")
    if channel_activation not in {"NOT_LIVE", "CHECKS_PASS_NOT_LIVE"}:
        channel_activation = "UNKNOWN"
    managed_channel_ids = ("CH2", "Facebook", "CH3", "Instagram")
    prepared_for_platform_setup = channel_report.get("prepared_for_platform_setup_channels")
    prepared_for_platform_setup = (
        [name for name in managed_channel_ids if name in prepared_for_platform_setup]
        if isinstance(prepared_for_platform_setup, list) else []
    )
    preparation_in_progress = channel_report.get("preparation_in_progress_channels")
    preparation_in_progress = (
        [name for name in managed_channel_ids if name in preparation_in_progress]
        if isinstance(preparation_in_progress, list) else []
    )
    if channel_preparation == "PREPARATION_IN_PROGRESS":
        implementation_gaps.append("one or more channel kits still need local preparation; missing account setup is not required to build them")
    elif channel_preparation == "CONTRACT_REVIEW_REQUIRED":
        implementation_gaps.append("channel-kit contract needs repair before local preparation can be measured")
    ready = _readiness_achieved(
        failures=failures,
        implementation_gaps=implementation_gaps,
        canon_conflicts=canon_conflicts,
        runtime_live=runtime_live,
        pillar_security_report=pillar_security_report,
        master_panel_report=master_panel_report,
        channel_report=channel_report,
    )
    cloud_preparation = {
        "state": "CLOUD_ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED",
        "github_actions": "BEST_EFFORT_SCHEDULED_CHECK_DESIGN_NOT_A_PERSISTENT_PROCESS",
        "google_drive": "VERIFIED_RELEASE_AND_RECEIPT_ROLE_DEFINED_INTEGRATION_NOT_VERIFIED",
        "dropbox": "OPTIONAL_HASH_MATCHED_MIRROR_ROLE_DEFINED_INTEGRATION_NOT_CONFIGURED",
        "account_creation_blocks_local_preparation": False,
        "drive_or_dropbox_store_secrets": False,
        "drive_or_dropbox_are_live_runtime": False,
        "live_24_7_runtime_attested": runtime_live,
        "cloud_changes_performed_by_audit": False,
    }

    return {
        "schema": "KHATTRI_SUPREME_V1_SYSTEM_AUDIT_V1",
        "ok": not failures,
        "state": "READY" if ready else ("AUDIT_INVALID" if failures else "TARGET_NOT_OPERATIONAL"),
        "channel_preparation": {
            "state": channel_preparation,
            "activation_state": channel_activation,
            "account_creation_blocks_local_build": False,
            "prepared_for_platform_setup_channels": prepared_for_platform_setup,
            "preparation_in_progress_channels": preparation_in_progress,
        },
        "cloud_preparation": cloud_preparation,
        "failures": failures,
        "implementation_gaps": list(dict.fromkeys(implementation_gaps)),
        "vision": {
            "entertainment_pillar_count": vision.get("entertainment_pillar_count"),
            "trading_pillar_count": vision.get("trading_pillar_count"),
            "security_layer_target": vision.get("security_layer_target"),
            "security_layer_inventory_count": len(layers) if isinstance(layers, list) else 0,
            "repository_state_counts": layer_states,
            "agent_inventory": inventory_counts,
            "production_team_role_count": sum(row["team_role_count"] for row in pillar_team_inventory),
            "configured_team_tool_entrypoint_count": sum(row["configured_tool_entrypoint_count"] for row in pillar_team_inventory),
            "implemented_team_tool_entrypoint_count": sum(row["implemented_tool_entrypoint_count"] for row in pillar_team_inventory),
            "unconfigured_production_roles": sum(len(row["missing_tool_roles"]) for row in pillar_team_inventory),
            "unimplemented_production_roles": sum(len(row["unimplemented_tool_roles"]) for row in pillar_team_inventory),
            "team_roles_are_live_workers": False,
            "runtime_target": runtime.get("target"),
        },
        "pillars": [
            {
                "id": row.get("id"),
                "current_state": row.get("current_state"),
                "repository_scope": row.get("repository_scope"),
            }
            for row in pillars if isinstance(row, dict)
        ] if isinstance(pillars, list) else [],
        "canon_conflicts": canon_conflicts,
        "workflow_topology": workflow_topology_report,
        "pillar_team_inventory": pillar_team_inventory,
        "pillar_security": pillar_security_report,
        "master_control_panel": master_panel_report,
        "non_ch1_operations": channel_report,
        "readiness_achieved": ready,
        "ch1_channel_files_read": False,
        "ch1_channel_files_written": False,
        "ch1_write_attempted": False,
        "owner_credentials_read": False,
        "external_network_calls": 0,
        "publishing_performed": False,
        "trading_executed": False,
        "truth": "This read-only audit inventories repository contracts. It does not alter CH1, unlock a canon rule, provision secrets, publish, trade, or prove a live 24/7 host.",
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    # A successful read-only audit is a successful command even when the
    # honest operational result is TARGET_NOT_OPERATIONAL.
    return 0 if report.get("ok") is True else 2


if __name__ == "__main__":
    raise SystemExit(main())
