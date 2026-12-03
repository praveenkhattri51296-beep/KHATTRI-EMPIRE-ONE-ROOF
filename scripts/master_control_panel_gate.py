#!/usr/bin/env python3
"""Read-only integrity gate for the KHATTRI SUPREME V1 One Roof panel.

This validates the six-unit map and its Vault, visual-signature, extension,
and cloud-role references. It reads repository contracts only: no credentials,
CH1 workflow contents, platform accounts, cloud folders, or network endpoints.
A passing result confirms structure, not deployment or live readiness.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PANEL_REL = Path("config/master-control-panel.json")
SIGNATURE_REL = Path("config/pillar-brand-signature-contract.json")
EXTENSION_REL = Path("config/one-roof-extension-hooks.json")
ARCHITECTURE_REL = Path("config/supreme-v1-architecture-map.json")
KIT_REGISTRY_REL = Path("config/channel-kit-registry.json")
SECURITY_REL = Path("config/pillar-security-contract.json")

EXPECTED_IDS = ("CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING")
EXPECTED_KIT_PATHS = {
    "CH2": "channel-kits/ch2/kit.json",
    "FACEBOOK": "channel-kits/facebook/kit.json",
    "INSTAGRAM": "channel-kits/instagram/kit.json",
    "CH3": "channel-kits/ch3/kit.json",
}
EXPECTED_DISPLAY_NAMES = {
    "CH1": "Unfortunately Human",
    "CH2": "Toonbaazi",
    "FACEBOOK": "Facebook",
    "INSTAGRAM": "Instagram",
    "CH3": "CH3 Research Desk",
    "TRADING": None,
}
EXPECTED_LANES = {
    "CH1": "OWNER_PROTECTED_EXISTING_LANE_STATUS_ONLY_NO_WRITE",
    "CH2": "ISOLATED_PRODUCTION_HOUSE_PREPARATION_ONLY",
    "FACEBOOK": "FACEBOOK_OWNED_PRODUCTION_TEAM_CH2_RELEASE_GATED_PREPARATION_ONLY",
    "INSTAGRAM": "ISOLATED_INDEPENDENT_PRODUCTION_HOUSE_PREPARATION_ONLY",
    "CH3": "ISOLATED_INDEPENDENT_RESEARCH_HOUSE_PREPARATION_ONLY",
    "TRADING": "LOCKED_NO_AGENT_ACCESS_NO_EXECUTION",
}
EXPECTED_SOURCE_ALLOWLISTS = {
    "CH1": ["CH1"],
    "CH2": ["CH2"],
    "FACEBOOK": ["CH2"],
    "INSTAGRAM": [],
    "CH3": ["CH3"],
    "TRADING": [],
}
EXPECTED_STATUS_SOURCES = {
    "CH1": "scripts/ch1_workflow_status.py",
    "CH2": "scripts/channel_kit_operations_gate.py",
    "FACEBOOK": "scripts/channel_kit_operations_gate.py",
    "INSTAGRAM": "scripts/channel_kit_operations_gate.py",
    "CH3": "scripts/channel_kit_operations_gate.py",
    "TRADING": "config/canon-continuity-registry.json",
}
EXPECTED_SIGNATURE_IDENTITY = {
    "CH1": "config/ch1-control-contract.json",
    "CH2": "config/toonbaazi-channel-lock.json",
    "FACEBOOK": "config/facebook-content-strategy.json",
    "INSTAGRAM": "config/instagram-persona-strategy.json",
    "CH3": "config/ch3-content-direction.json",
    "TRADING": "config/canon-continuity-registry.json",
}
EXPECTED_SIGNATURE_STATE = {
    "CH1": "OWNER_EXISTING_PROTECTED",
    "CH2": "IDENTITY_LOCKED_TOONBAAZI",
    "FACEBOOK": "LOCAL_POLICY_ONLY",
    "INSTAGRAM": "DRAFT_PENDING_CANON_RESOLUTION",
    "CH3": "DRAFT_ONLY_NOT_CANON",
    "TRADING": "LOCKED_NO_PUBLIC_OUTPUT",
}
EXPECTED_SIGNATURE_LABEL = {
    "CH1": "Unfortunately Human",
    "CH2": "Toonbaazi",
    "FACEBOOK": "Facebook",
    "INSTAGRAM": None,
    "CH3": "CH3 Research Desk",
    "TRADING": None,
}
EXPECTED_WATERMARK_RULE = {
    "CH1": "REUSE_ONLY_EXISTING_OWNER_APPROVED_ASSETS_NO_CHANGE",
    "CH2": "USE_ONLY_AN_EXISTING_APPROVED_TOONBAAZI_ASSET",
    "FACEBOOK": "FACEBOOK_NATIVE_BRANDING_OVERLAY_REQUIRED_ASSET_NOT_SELECTED",
    "INSTAGRAM": "OWNER_CANON_AND_INSTAGRAM_ASSET_REQUIRED_BEFORE_FINAL_MARK",
    "CH3": "CH3_OWN_APPROVED_ASSET_ONLY_ASSET_NOT_SELECTED",
    "TRADING": "NO_PUBLIC_CONTENT_OR_BRANDING_WHILE_LOCKED",
}
EXPECTED_DISCLOSURE_RULE = {
    "CH1": "INHERIT_EXISTING_OWNER_POLICY_NO_NEW_CLAIM",
    "CH2": "INHERIT_EXISTING_CH2_AND_PLATFORM_RULES",
    "FACEBOOK": "REQUIRE_HASH_BOUND_CH2_SOURCE_RELEASE_NO_UNVERIFIED_ORIGIN_OR_RIGHTS_CLAIM",
    "INSTAGRAM": "VISIBLE_AI_DISCLOSURE_REQUIRED",
    "CH3": "VISIBLE_AI_DISCLOSURE_REQUIRED",
    "TRADING": "INTERNAL_STATUS_ONLY_NO_FINANCIAL_OUTPUT",
}
EXPECTED_HOOK_IDS = (
    "channel_manifest", "source_provider", "content_pipeline", "render_adapter",
    "rights_gate", "quality_gate", "publisher_adapter", "storage_adapter", "status_notifier",
)
EXPECTED_EXTENSION_REQUIREMENTS = [
    "Explicit registry entry and reviewed versioned manifest",
    "Pillar-specific source allowlist, identity contract, queue, and secret namespace",
    "Contract tests and least-privilege workflow permissions",
    "No secrets or raw media in status reports or artifacts",
    "Publisher adapters remain disabled until the pillar's real account binding, rights, and authority checks exist",
    "No hook may read or mutate CH1 through the shared roof",
    "No Trading hook may access financial data, credentials, accounts, or execution",
]
SECRET_REF_RE = re.compile(r"[A-Z][A-Z0-9_]{2,79}_REF\Z")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _safe_repo_path(value: Any) -> Path | None:
    if not isinstance(value, str) or not value.strip() or "\x00" in value or "\\" in value:
        return None
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts:
        return None
    return Path(*pure.parts)


def _read_json(root: Path, relative: Path) -> dict[str, Any] | None:
    try:
        if root.is_symlink() or not root.is_dir():
            return None
        root_real = root.resolve(strict=True)
        cursor = root
        for part in relative.parts:
            if part in ("", ".", ".."):
                return None
            cursor = cursor / part
            if cursor.is_symlink():
                return None
        if not cursor.is_file() or not cursor.resolve(strict=True).is_relative_to(root_real):
            return None
        document = json.loads(cursor.read_text(encoding="utf-8"), object_pairs_hook=_unique_object)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, RuntimeError, RecursionError):
        return None
    return document if isinstance(document, dict) else None


def _regular_repo_file(root: Path, value: Any) -> bool:
    relative = _safe_repo_path(value)
    if relative is None:
        return False
    try:
        if root.is_symlink() or not root.is_dir():
            return False
        root_real = root.resolve(strict=True)
        cursor = root
        for part in relative.parts:
            cursor = cursor / part
            if cursor.is_symlink():
                return False
        return cursor.is_file() and cursor.resolve(strict=True).is_relative_to(root_real)
    except (OSError, RuntimeError, ValueError):
        return False


def _expected_object(value: Any, expected: dict[str, Any], label: str, failures: list[str]) -> None:
    if value != expected:
        failures.append(f"{label} contract does not match the reviewed read-only One Roof policy")


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    failures: list[str] = []
    paths = {
        "panel": PANEL_REL,
        "signature": SIGNATURE_REL,
        "extensions": EXTENSION_REL,
        "architecture": ARCHITECTURE_REL,
        "kit_registry": KIT_REGISTRY_REL,
        "security": SECURITY_REL,
    }
    docs = {key: _read_json(root, path) for key, path in paths.items()}
    for key, document in docs.items():
        if document is None:
            failures.append(f"{key} contract is missing, unsafe, or invalid JSON")
    if failures:
        return _report(failures)

    panel = docs["panel"]
    signature = docs["signature"]
    extensions = docs["extensions"]
    architecture = docs["architecture"]
    kit_registry = docs["kit_registry"]
    security = docs["security"]
    assert isinstance(panel, dict) and isinstance(signature, dict) and isinstance(extensions, dict)
    assert isinstance(architecture, dict) and isinstance(kit_registry, dict) and isinstance(security, dict)

    if set(panel) != {"schema", "version", "panel", "units", "modules", "cloud_roles", "operational_truth"}:
        failures.append("master control panel fields are invalid")
    if panel.get("schema") != "KHATTRI_SUPREME_V1_MASTER_CONTROL_PANEL_V1" or type(panel.get("version")) is not int or panel.get("version") != 1:
        failures.append("master control panel schema or version is invalid")

    panel_header = panel.get("panel")
    expected_header = {
        "name": "KHATTRI SUPREME V1 — One Roof Master Control Panel",
        "mode": "READ_ONLY_STATUS_AND_ISOLATED_LOCAL_PREPARATION",
        "workflow": ".github/workflows/non-ch1-channel-kit-operations.yml",
        "reporter": "scripts/pillar_control_plane_report.py",
        "architecture_map": ARCHITECTURE_REL.as_posix(),
        "channel_kit_registry": KIT_REGISTRY_REL.as_posix(),
        "status_view": "GITHUB_STEP_SUMMARY_AND_SANITIZED_14_DAY_ARTIFACT",
        "live_status_is_provider_health": False,
        "account_creation_blocks_local_preparation": False,
    }
    _expected_object(panel_header, expected_header, "panel header", failures)
    if isinstance(panel_header, dict):
        for key in ("workflow", "reporter", "architecture_map", "channel_kit_registry"):
            if not _regular_repo_file(root, panel_header.get(key)):
                failures.append(f"panel {key} path is missing or unsafe")

    if kit_registry.get("schema") != "CHANNEL_KIT_REGISTRY_V1":
        failures.append("channel-kit registry schema is invalid")
    registry_kits = kit_registry.get("kits")
    expected_registry_kits = {
        "CH2": EXPECTED_KIT_PATHS["CH2"],
        "Facebook": EXPECTED_KIT_PATHS["FACEBOOK"],
        "CH3": EXPECTED_KIT_PATHS["CH3"],
        "Instagram": EXPECTED_KIT_PATHS["INSTAGRAM"],
    }
    if kit_registry.get("managed_channels") != ["CH2", "Facebook", "CH3", "Instagram"] or registry_kits != expected_registry_kits:
        failures.append("master panel must reuse the four existing isolated non-CH1 kit manifests")
    roof_ch1 = kit_registry.get("roof_status_only_channels", {}).get("CH1") if isinstance(kit_registry.get("roof_status_only_channels"), dict) else None
    if not isinstance(roof_ch1, dict) or (
        roof_ch1.get("mode") != "OWNER_PROTECTED_READ_ONLY_GITHUB_ACTIONS_RUN_METADATA"
        or roof_ch1.get("write_scope") != "DENY"
        or roof_ch1.get("workflow_execution_or_dispatch") is not False
        or roof_ch1.get("readiness_attested") is not False
    ):
        failures.append("CH1 must remain a protected status-only entry in the roof registry")

    architecture_pillars = architecture.get("pillars")
    architecture_ids = [row.get("id") for row in architecture_pillars if isinstance(row, dict)] if isinstance(architecture_pillars, list) else []
    if tuple(architecture_ids) != EXPECTED_IDS:
        failures.append("architecture map must roster the same six One Roof units")
    topology = architecture.get("workflow_orchestration")
    pipeline_rows = topology.get("pillar_pipelines") if isinstance(topology, dict) else None
    pipeline_by_id = {
        row["id"]: row for row in pipeline_rows
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    } if isinstance(pipeline_rows, list) else {}
    if tuple(pipeline_by_id) != EXPECTED_IDS:
        failures.append("architecture map must define six isolated pillar pipeline rows")

    units = panel.get("units")
    unit_ids = [row.get("id") for row in units if isinstance(row, dict)] if isinstance(units, list) else []
    if tuple(unit_ids) != EXPECTED_IDS:
        failures.append("master panel must list CH1, CH2, Facebook, Instagram, CH3, and Trading exactly once")
    seen_queues: dict[str, str] = {}
    unit_fields = {
        "id", "display_name", "lane", "kit_manifest", "source_allowlist", "status_source",
        "work_queue", "local_preparation_requires_account", "external_publish_enabled",
        "financial_execution_enabled",
    }
    for row in units if isinstance(units, list) else []:
        if not isinstance(row, dict):
            failures.append("master panel unit entries must be objects")
            continue
        pillar = row.get("id")
        if not isinstance(pillar, str) or pillar not in EXPECTED_IDS:
            failures.append("master panel contains an unknown unit")
            continue
        if set(row) != unit_fields:
            failures.append(f"{pillar} unit fields are invalid")
        if row.get("display_name") != EXPECTED_DISPLAY_NAMES[pillar] or row.get("lane") != EXPECTED_LANES[pillar]:
            failures.append(f"{pillar} unit identity or isolation mode is invalid")
        expected_kit = EXPECTED_KIT_PATHS.get(pillar)
        if row.get("kit_manifest") != expected_kit:
            failures.append(f"{pillar} kit reference must reuse its existing isolated manifest")
        if row.get("source_allowlist") != EXPECTED_SOURCE_ALLOWLISTS[pillar]:
            failures.append(f"{pillar} source allowlist is invalid")
        pipeline = pipeline_by_id.get(pillar)
        expected_queue = pipeline.get("work_queue", {}).get("path") if isinstance(pipeline, dict) and isinstance(pipeline.get("work_queue"), dict) else None
        if row.get("work_queue") != expected_queue:
            failures.append(f"{pillar} queue reference does not match the isolated architecture map")
        expected_status = EXPECTED_STATUS_SOURCES[pillar]
        if row.get("status_source") != expected_status or not _regular_repo_file(root, expected_status):
            failures.append(f"{pillar} status source is missing, unsafe, or unexpected")
        expected_account_flag = False if pillar in EXPECTED_KIT_PATHS else None
        if row.get("local_preparation_requires_account") is not expected_account_flag:
            failures.append(f"{pillar} account binding must not block local kit preparation")
        if row.get("external_publish_enabled") is not False:
            failures.append(f"{pillar} publishing must remain disabled in the Master Control Panel")
        if row.get("financial_execution_enabled") is not False:
            failures.append(f"{pillar} financial execution must remain disabled")
        if row.get("source_allowlist") != EXPECTED_SOURCE_ALLOWLISTS[pillar] or (
            isinstance(pipeline, dict) and pipeline.get("source_channels") != row.get("source_allowlist")
        ):
            failures.append(f"{pillar} source boundary differs from the architecture map")
        if expected_queue is not None:
            if expected_queue in seen_queues:
                failures.append(f"{pillar} queue is shared with {seen_queues[expected_queue]}")
            else:
                seen_queues[expected_queue] = pillar
        if expected_kit is not None:
            kit = _read_json(root, Path(expected_kit))
            if not isinstance(kit, dict):
                failures.append(f"{pillar} kit manifest is missing, unsafe, or invalid JSON")
            else:
                source_policy = kit.get("source_policy")
                if not isinstance(source_policy, dict) or source_policy.get("allowed_channels") != row.get("source_allowlist"):
                    failures.append(f"{pillar} kit source policy does not match the Master Control Panel")
                publishing = kit.get("publishing")
                if not isinstance(publishing, dict) or publishing.get("default_enabled") is not False:
                    failures.append(f"{pillar} kit must keep external publishing disabled by default")

    modules = panel.get("modules")
    expected_modules = {
        "vault": {
            "contract": SECURITY_REL.as_posix(),
            "reference_names_only": True,
            "managed_vaults_provisioned": False,
            "storage_connector_reference_names": [
                "ONEROOF_GOOGLE_DRIVE_BACKUP_IDENTITY_REF",
                "ONEROOF_DROPBOX_BACKUP_IDENTITY_REF",
            ],
            "storage_connector_references_are_values": False,
            "drive_or_dropbox_are_secret_storage": False,
        },
        "visual_signature": {
            "contract": SIGNATURE_REL.as_posix(),
            "scope": "UNIT_SCOPED_IDENTITY_WATERMARK_BRANDING_AND_DISCLOSURE",
            "cryptographic_approval_contract": "scripts/pillar_owner_approval.py",
            "visual_mark_grants_rights_or_publishing_authority": False,
        },
        "extensions": {
            "contract": EXTENSION_REL.as_posix(),
            "dynamic_loading_enabled": False,
            "plugins_enabled_by_default": False,
            "cross_pillar_inputs_default": False,
        },
        "owner_text_review": {
            "contract": "config/owner-text-review-contract.json",
            "script": "scripts/owner_text_review.py",
            "reply_words": {"accept": "yes", "decline": "no", "reject": "no (same as decline)"},
            "scope": "PER_CHANNEL_ONE_TIME_TEXT_DECISION",
            "channels_enabled_for_text_review": ["CH2", "CH3", "INSTAGRAM", "FACEBOOK", "TRADING"],
            "ch1_text_review_wired": False,
            "decline_action": "DELETE_THAT_DRAFT_THEN_GENERATE_NEW_DRAFT",
            "lifetime_grant_after_accept": True,
            "lifetime_grant_state": {c: "NOT_GRANTED" for c in ["CH2", "CH3", "INSTAGRAM", "FACEBOOK", "TRADING"]},
            "publish_authorized_by_grant": False,
            "trading_live_orders_enabled": False,
            "draft_producers_ready": False,
            "text_poller_wired": False,
        },
    }
    _expected_object(modules, expected_modules, "module registry", failures)
    if isinstance(modules, dict):
        for section in modules.values():
            if isinstance(section, dict) and not _regular_repo_file(root, section.get("contract")):
                failures.append("module contract reference is missing or unsafe")
        visual = modules.get("visual_signature")
        if isinstance(visual, dict) and not _regular_repo_file(root, visual.get("cryptographic_approval_contract")):
            failures.append("cryptographic approval contract reference is missing or unsafe")

    vault = security.get("pillar_vaults")
    if not isinstance(vault, dict) or vault.get("secret_reference_names_only") is not True:
        failures.append("vault catalog must contain placeholder names only")
    else:
        vault_units = vault.get("pillars")
        security_pillars = security.get("scope", {}).get("managed_pillars") if isinstance(security.get("scope"), dict) else None
        if security_pillars != ["CH2", "FACEBOOK", "INSTAGRAM", "CH3"] or not isinstance(vault_units, dict) or set(vault_units) != set(security_pillars):
            failures.append("vault references must be separate for the four managed non-CH1 units only")
        else:
            all_refs: set[str] = set()
            for pillar, row in vault_units.items():
                refs = row.get("secret_reference_names") if isinstance(row, dict) else None
                if not isinstance(refs, list) or not refs or any(not isinstance(name, str) or not SECRET_REF_RE.fullmatch(name) for name in refs):
                    failures.append(f"{pillar} vault must contain explicit reference-name placeholders only")
                    continue
                if any(not name.startswith(f"{pillar}_") for name in refs):
                    failures.append(f"{pillar} vault references must stay in its own namespace")
                if all_refs.intersection(refs):
                    failures.append("managed units must not share credential references")
                all_refs.update(refs)
                if row.get("managed_vault") != "NOT_PROVISIONED" or row.get("platform_credentials") != "NOT_PROVISIONED":
                    failures.append(f"{pillar} vault placeholders must not claim provisioning")

    cloud = panel.get("cloud_roles")
    expected_cloud_flags = {
        "source_contract": ARCHITECTURE_REL.as_posix(),
        "storage_is_runtime_compute": False,
        "drive_or_dropbox_are_secret_storage": False,
        "github": {
            "role": "CODE_WORKFLOW_AND_BEST_EFFORT_SCHEDULED_STATUS",
            "durable_runtime": False,
            "external_publish_enabled": False,
        },
        "google_drive": {
            "role": "VERSIONED_RELEASE_RECORDS_AND_BACKUP",
            "integration_state": "ROLE_DEFINED_NOT_OPERATIONALLY_CONNECTED",
            "automatic_writes_enabled": False,
            "runtime_compute": False,
        },
        "dropbox": {
            "role": "OPTIONAL_HASH_MATCHED_BACKUP_MIRROR",
            "integration_state": "ROLE_DEFINED_MIRROR_NOT_CONFIGURED",
            "automatic_writes_enabled": False,
            "runtime_compute": False,
        },
    }
    _expected_object(cloud, expected_cloud_flags, "cloud-role", failures)
    if isinstance(cloud, dict) and not _regular_repo_file(root, cloud.get("source_contract")):
        failures.append("cloud-role source contract reference is missing or unsafe")

    truth = panel.get("operational_truth")
    expected_truth = {
        "runtime_target": "24/7",
        "activation_state": "NOT_LIVE",
        "github_schedule_best_effort": True,
        "live_host_heartbeat_attested": False,
        "durable_publisher_runtime_deployed": False,
        "external_publish_enabled": False,
        "trading_execution_enabled": False,
        "account_absence_blocks_local_preparation": False,
        "owner_credentials_or_ch1_workflow_contents_read_by_panel": False,
        "cloud_writes_performed_by_panel": False,
        "readiness_claim": "PREPARATION_AND_STATUS_ONLY_NOT_DEPLOYMENT_OR_LIVE_OPERATION",
    }
    _expected_object(truth, expected_truth, "operational truth", failures)

    if set(signature) != {"schema", "version", "scope", "release_authority_contract", "global_rules", "profiles", "truth"}:
        failures.append("visual-signature contract fields are invalid")
    if signature.get("schema") != "KHATTRI_SUPREME_V1_PILLAR_BRAND_SIGNATURE_CONTRACT_V1" or type(signature.get("version")) is not int or signature.get("version") != 1:
        failures.append("visual-signature contract schema or version is invalid")
    signature_rules = {
        "brand_assets_shared_between_units": False,
        "missing_brand_asset_means_invent_one": False,
        "missing_brand_asset_blocks_local_preparation": False,
        "missing_brand_asset_blocks_live_publishing": True,
        "visual_signature_grants_owner_authorization": False,
        "identity_must_match_its_channel_contract": True,
        "preview_or_watermark_is_rights_clearance": False,
    }
    if signature.get("scope") != "UNIT_SCOPED_VISUAL_IDENTITY_WATERMARK_BRANDING_AND_DISCLOSURE" or signature.get("release_authority_contract") != SECURITY_REL.as_posix() or signature.get("global_rules") != signature_rules:
        failures.append("visual-signature isolation and authorization rules are invalid")
    profiles = signature.get("profiles")
    profile_ids = [row.get("id") for row in profiles if isinstance(row, dict)] if isinstance(profiles, list) else []
    if tuple(profile_ids) != EXPECTED_IDS:
        failures.append("visual-signature registry must contain the six isolated One Roof units")
    profile_fields = {"id", "identity_contract", "identity_state", "display_label", "watermark_rule", "watermark_asset_ref", "disclosure_rule", "public_output_allowed_by_this_panel"}
    for row in profiles if isinstance(profiles, list) else []:
        if not isinstance(row, dict):
            failures.append("visual-signature profiles must be objects")
            continue
        pillar = row.get("id")
        if not isinstance(pillar, str) or pillar not in EXPECTED_IDS:
            failures.append("visual-signature registry contains an unknown unit")
            continue
        if set(row) != profile_fields:
            failures.append(f"{pillar} visual-signature profile fields are invalid")
        expected_profile = {
            "id": pillar,
            "identity_contract": EXPECTED_SIGNATURE_IDENTITY[pillar],
            "identity_state": EXPECTED_SIGNATURE_STATE[pillar],
            "display_label": EXPECTED_SIGNATURE_LABEL[pillar],
            "watermark_rule": EXPECTED_WATERMARK_RULE[pillar],
            "watermark_asset_ref": None,
            "disclosure_rule": EXPECTED_DISCLOSURE_RULE[pillar],
            "public_output_allowed_by_this_panel": False,
        }
        _expected_object(row, expected_profile, f"{pillar} visual-signature profile", failures)
        if not _regular_repo_file(root, expected_profile["identity_contract"]):
            failures.append(f"{pillar} identity-contract reference is missing or unsafe")

    if set(extensions) != {"schema", "version", "registration", "hook_points", "enablement_requirements", "truth"}:
        failures.append("extension-hook contract fields are invalid")
    if extensions.get("schema") != "KHATTRI_SUPREME_V1_EXTENSION_HOOKS_V1" or type(extensions.get("version")) is not int or extensions.get("version") != 1:
        failures.append("extension-hook schema or version is invalid")
    expected_registration = {
        "manifest_path_pattern": "extensions/<PILLAR>/<MODULE>/manifest.json",
        "active_extensions": [],
        "enabled_by_default": False,
        "dynamic_imports_enabled": False,
        "remote_code_loading_enabled": False,
        "cross_pillar_inputs_default": False,
        "protected_ch1_extension_allowed": False,
        "trading_execution_extension_allowed": False,
    }
    _expected_object(extensions.get("registration"), expected_registration, "extension registration", failures)
    hooks = extensions.get("hook_points")
    hook_ids = [row.get("id") for row in hooks if isinstance(row, dict)] if isinstance(hooks, list) else []
    if not isinstance(hooks, list) or tuple(hook_ids) != EXPECTED_HOOK_IDS or any(
        not isinstance(row, dict)
        or set(row) != {"id", "scope", "default_enabled"}
        or row.get("default_enabled") is not False
        for row in hooks
    ):
        failures.append("extension hook points must be explicit, pillar-scoped, and disabled by default")
    requirements = extensions.get("enablement_requirements")
    if requirements != EXPECTED_EXTENSION_REQUIREMENTS:
        failures.append("extension enablement requirements are incomplete or weakened")
    if not isinstance(extensions.get("truth"), str) or "no plugin loader" not in extensions.get("truth", ""):
        failures.append("extension contract must say there is no active plugin loader")

    return _report(failures)


def _report(failures: list[str]) -> dict[str, Any]:
    ok = not failures
    return {
        "schema": "KHATTRI_SUPREME_V1_MASTER_CONTROL_PANEL_GATE_V1",
        "ok": ok,
        "state": "CONTRACTS_VALID_NOT_DEPLOYED" if ok else "MASTER_CONTROL_PANEL_INVALID",
        "unit_ids": list(EXPECTED_IDS),
        "local_account_independent_prep": True,
        "vault_state": "REFERENCE_NAMES_ONLY_MANAGED_VAULTS_NOT_PROVISIONED" if ok else "UNKNOWN",
        "signature_state": "PER_UNIT_RULES_PRESENT_ASSETS_NOT_SELECTED" if ok else "UNKNOWN",
        "extension_state": "DECLARATIVE_HOOKS_ONLY_NO_PLUGINS_ENABLED" if ok else "UNKNOWN",
        "cloud_state": "ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED" if ok else "UNKNOWN",
        "publishing_enabled": False,
        "trading_unlocked": False,
        "live_24_7_verified": False,
        "secrets_read_or_written": False,
        "external_network_calls": 0,
        "failures": failures,
        "truth": "A passing contract gate confirms local structure only; it does not provision credentials, connect storage, publish, trade, or prove a persistent runtime.",
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
