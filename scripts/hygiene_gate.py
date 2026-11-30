#!/usr/bin/env python3
"""Fail-closed repository retention gate.

This gate never deletes or uploads anything. It rejects retired workspaces, unknown
ZIP packages, weakened retention rules, package hash drift, and any claim that
Toonbaazi source retirement is safe before production evidence is complete.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports" / "hygiene-gate.json"

RETIRED_PATHS = {
    "babloo-auto", "JARVIS-PATCH", ".github/workflows/jarvis-offline.yml",
    ".github/workflows/bootstrap.yml", ".github/workflows/full.yml",
    ".github/workflows/publish.yml", ".github/workflows/run.yml",
    ".github/workflows/watchdog.yml", "scripts/cloud_autopilot.py",
    "scripts/ecosystem_lock.py", "scripts/panel_vault.py", "scripts/yt_upload.py",
    "scripts/auto_publish.py", "scripts/dark_channel_control.py",
    "scripts/render_queue.py", "scripts/short_from_long.py", "scripts/doctor.py",
    "scripts/tool_scout.py", "dark7.py", "autopilot/dark_channel.py",
    "config/dark-psychology.json", "state/content-drafts.json", "channel1-dark-v3/scripts-bank.json",
    "channel1-dark-v3/recovery-batch-v1.json", "state/dark-cloud-evidence.json",
    "state/dark-rights-manifest.json", "state/dark-analytics.json",
}
ALLOWED_ZIPS = {
    "bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip",
    "bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip",
    "bridge/ch1-policy-diagnostic/UnfortunatelyHuman-Policy-Diagnostic-v1.zip",
    "owner-control-center/Owner-Secure-Control-Center-v1.9.zip",
    "owner-safe-archive/Owner-Safe-Archive-v1.zip",
    "owner-guardian/Owner-Guardian-v4.zip",
    "personal-vault/Owner-Secure-Vault-v2.zip",
    "channel1-dark-v3/branding/unfortunately-human-branding-pack.zip",
}
HASH_MANIFESTS = {
    "bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip": "bridge/ch1-verifier/PACKAGE-SHA256.txt",
    "bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip": "bridge/ch1-verifier-v10/PACKAGE-SHA256.txt",
    "bridge/ch1-policy-diagnostic/UnfortunatelyHuman-Policy-Diagnostic-v1.zip": "bridge/ch1-policy-diagnostic/PACKAGE-SHA256.txt",
    "owner-control-center/Owner-Secure-Control-Center-v1.9.zip": "owner-control-center/PACKAGE-SHA256.txt",
    "owner-safe-archive/Owner-Safe-Archive-v1.zip": "owner-safe-archive/PACKAGE-SHA256.txt",
    "owner-guardian/Owner-Guardian-v4.zip": "owner-guardian/PACKAGE-SHA256.txt",
    "personal-vault/Owner-Secure-Vault-v2.zip": "personal-vault/PACKAGE-SHA256.txt",
}


def load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def main() -> int:
    failures: list[str] = []
    evidence: dict[str, object] = {}

    returned = sorted(path for path in RETIRED_PATHS if (ROOT / path).exists())
    evidence["retired_paths_present"] = returned
    if returned:
        failures.append("retired repository paths returned")

    # Track repository package policy, not unrelated preserved local artifacts.
    tracked = subprocess.run(["git", "ls-files", "-z", "--", "*.zip"], cwd=ROOT,
                             check=True, stdout=subprocess.PIPE).stdout
    found_zips = {name.decode("utf-8") for name in tracked.split(b"\0") if name}
    found_zips = {name for name in found_zips if (ROOT / name).is_file()}
    unknown_zips = sorted(found_zips - ALLOWED_ZIPS)
    missing_zips = sorted(ALLOWED_ZIPS - found_zips)
    evidence["unknown_zip_packages"] = unknown_zips
    evidence["missing_current_zip_packages"] = missing_zips
    if unknown_zips or missing_zips:
        failures.append("tracked ZIP allowlist drift")

    for package_name, manifest_name in HASH_MANIFESTS.items():
        package, manifest = ROOT / package_name, ROOT / manifest_name
        actual = hashlib.sha256(package.read_bytes()).hexdigest() if package.is_file() else None
        expected = manifest.read_text(encoding="utf-8").split()[0] if manifest.is_file() else None
        if not actual or actual != expected:
            failures.append(f"package hash drift: {package_name}")

    policy = load("config/retention-policy.json")
    policy_safe = (
        policy.get("mode") == "fail-closed"
        and policy["cloud"].get("deletion") == "recoverable-trash-only"
        and policy["cloud"].get("permanent_purge") is False
        and policy["repository"].get("active_channels") == ["toonbaazi"]
        and policy["repository"].get("external_publish") is False
        and policy["laptop"].get("automatic_move_or_delete") is False
        and policy["laptop"].get("roles") == "unclassified-until-owner-device-evidence"
    )
    evidence["retention_policy_safe"] = policy_safe
    if not policy_safe:
        failures.append("retention policy weakened")

    incidents=load("state/cloud-security-incidents.json")
    bridge_incident=next((row for row in incidents.get("incidents",[]) if row.get("id")=="drive-bridge-laptop-2026-11-12"),{})
    containment=bridge_incident.get("containment",{})
    bridge_incident_safe=(
        bridge_incident.get("classification")=="unsafe retired bridge and secret-material recurrence"
        and containment.get("state")=="RECOVERABLE_TRASH_VERIFIED"
        and containment.get("folder_active_search_count_after")==0
        and containment.get("recent_active_files_after")==0
        and containment.get("permanent_deletion") is False
        and containment.get("finance_or_trading_touched") is False
        and bridge_incident.get("credential_activation")=="UNVERIFIED"
    )
    evidence["drive_bridge_containment_verified"] = bridge_incident_safe
    if not bridge_incident_safe:
        failures.append("unsafe Drive bridge incident is missing or containment evidence drifted")

    drive_time=load("state/drive-time-verification.json")
    bridge_window=drive_time.get("bridge_laptop_window",{})
    drive_time_safe=(
        bridge_window.get("classification")=="same-current-session-window"
        and bridge_window.get("all_observed_items_trashed_at_follow_up") is True
        and bridge_window.get("active_items_created_after_2026_11_12_18_00_count")==0
    )
    evidence["drive_incident_time_verified"] = drive_time_safe
    if not drive_time_safe:
        failures.append("Drive bridge timestamp verification is missing or drifted")

    disposition=load("state/legacy-data-disposition.json")
    legacy_truth_safe=(
        disposition.get("all_old_agent_data_permanently_deleted") is False
        and disposition.get("repository",{}).get("active_retired_agent_hits")==0
        and disposition.get("google_drive",{}).get("unsafe_bridge_active_count")==0
        and disposition.get("google_drive",{}).get("protected_toonbaazi_backups_remain") is True
        and disposition.get("google_drive",{}).get("permanent_purge_authorized") is False
        and disposition.get("finance_trading")=="not touched"
    )
    evidence["legacy_data_disposition_honest"] = legacy_truth_safe
    if not legacy_truth_safe:
        failures.append("legacy data disposition is missing, destructive or dishonest")

    security_center=load("state/security-control-center.json")
    security_services=security_center.get("services",{})
    security_boundaries=security_center.get("boundaries",{})
    security_center_safe=(
        security_center.get("version")==1
        and set(security_services)=={"laptop","google_drive","dropbox"}
        and security_services.get("laptop",{}).get("remote_control_available") is False
        and security_services.get("laptop",{}).get("installation_authorized") is False
        and security_services.get("google_drive",{}).get("credential_validation")=="PASS"
        and security_services.get("google_drive",{}).get("active_bridge_laptop_matches")==0
        and security_services.get("google_drive",{}).get("cleanup_mode")=="OWNER_AUTHORIZED_EXACT_DUPLICATE_PURGE_PLUS_RECOVERABLE_TRASH"
        and security_services.get("google_drive",{}).get("active_owner_items_reviewed")==231
        and security_services.get("google_drive",{}).get("trashed_owner_items_reviewed_before_cleanup")==357
        and security_services.get("google_drive",{}).get("trash_inventory_pagination_complete") is True
        and security_services.get("google_drive",{}).get("permanent_duplicate_deletions")==16
        and security_services.get("google_drive",{}).get("permanent_duplicate_deletions_this_round")==12
        and security_services.get("google_drive",{}).get("confirmed_reclaimed_bytes_this_round")==89869
        and security_services.get("google_drive",{}).get("permanent_deletion_performed") is True
        and security_services.get("google_drive",{}).get("permanent_deletion_owner_authorized") is True
        and security_services.get("google_drive",{}).get("permanent_deletion_scope")=="VERIFIED_BYTE_IDENTICAL_DUPLICATES_ONLY"
        and security_services.get("google_drive",{}).get("unique_or_ambiguous_items_permanently_deleted") is False
        and security_services.get("google_drive",{}).get("recurring_legacy_items_retrashed")==6
        and security_services.get("google_drive",{}).get("new_multipart_toonbaazi_backup_parts_protected")==6
        and security_services.get("google_drive",{}).get("sharing_or_permissions_changed") is False
        and security_services.get("google_drive",{}).get("protected_mixed_recovery_hold_found") is True
        and security_services.get("google_drive",{}).get("mutation_performed_in_refresh") is True
        and security_services.get("dropbox",{}).get("credential_validation")=="PASS"
        and security_services.get("dropbox",{}).get("used_bytes")==0
        and security_services.get("dropbox",{}).get("active_recursive_items")==0
        and security_services.get("dropbox",{}).get("active_inventory_complete") is True
        and security_services.get("dropbox",{}).get("deleted_inventory_complete") is True
        and security_services.get("dropbox",{}).get("deleted_detail_count_available") is False
        and security_services.get("dropbox",{}).get("toonbaazi_backup_found") is False
        and security_services.get("dropbox",{}).get("deleted_toonbaazi_material_observed") is True
        and security_services.get("dropbox",{}).get("toonbaazi_backup_active_shared_links")==0
        and security_services.get("dropbox",{}).get("mutation_performed_in_refresh") is False
        and bool(security_boundaries) and all(value is False for value in security_boundaries.values())
    )
    evidence["security_control_center_safe"] = security_center_safe
    if not security_center_safe:
        failures.append("consolidated laptop/Drive/Dropbox security evidence is missing or unsafe")

    legacy_material=load("state/legacy-agent-material-classification.json")
    drive_cleanup=load("state/google-drive-cleanup-evidence-2026-11-12.json")
    drive_recheck=load("state/google-drive-recheck-2026-11-12.json")
    deep_scan=load("state/cross-storage-deep-scan-2026-11-12.json")
    legacy_material_safe=(
        legacy_material.get("repository",{}).get("unknown_agents")==0
        and legacy_material.get("repository",{}).get("retired_family_hits")==0
        and legacy_material.get("google_drive",{}).get("active_agent_or_handoff_matches_reviewed")==9
        and legacy_material.get("dropbox",{}).get("active_agent_name_matches_reviewed")==1
        and legacy_material.get("mutation_performed") is True
        and legacy_material.get("mutation_type")=="recoverable_trash_and_quarantine_labeling_only"
        and legacy_material.get("permanent_deletion_performed") is False
        and legacy_material.get("permanent_deletion_authorized") is False
        and legacy_material.get("sharing_or_permissions_changed") is False
        and legacy_material.get("finance_or_trading_touched") is False
        and drive_cleanup.get("trashed",{}).get("count")==15
        and drive_cleanup.get("trashed",{}).get("recoverable_only") is True
        and drive_cleanup.get("safety",{}).get("permanent_deletion_performed") is False
        and drive_cleanup.get("safety",{}).get("sharing_changed") is False
        and drive_cleanup.get("safety",{}).get("toonbaazi_production_assets_trashed") is False
        and drive_cleanup.get("verification",{}).get("active_bridge_laptop_matches")==0
        and drive_cleanup.get("verification",{}).get("active_jarvis_persist_installer_or_deadman_matches")==0
        and drive_cleanup.get("verification",{}).get("protected_mixed_recovery_hold_found") is True
        and drive_recheck.get("inventory",{}).get("active_owner_items_reviewed")==241
        and drive_recheck.get("inventory",{}).get("pagination_complete") is True
        and drive_recheck.get("inventory",{}).get("new_items_since_2026_11_12_18_52_13z")==9
        and drive_recheck.get("inventory",{}).get("new_items_classified")==9
        and drive_recheck.get("owner_authorization",{}).get("received") is True
        and drive_recheck.get("permanent_duplicate_deletions",{}).get("count")==4
        and drive_recheck.get("recurrence_containment",{}).get("recoverably_trashed_again_count")==6
        and drive_recheck.get("recurrence_containment",{}).get("post_action_active_matches")==0
        and drive_recheck.get("new_important_material",{}).get("retained_count")==6
        and drive_recheck.get("new_important_material",{}).get("archive_integrity_verified") is False
        and drive_recheck.get("new_important_material",{}).get("full_restore_verified") is False
        and drive_recheck.get("safety",{}).get("unique_or_ambiguous_items_permanently_deleted") is False
        and drive_recheck.get("safety",{}).get("toonbaazi_production_assets_deleted") is False
        and drive_recheck.get("safety",{}).get("sharing_changed") is False
        and deep_scan.get("google_drive",{}).get("active_owned_inventory",{}).get("items")==231
        and deep_scan.get("google_drive",{}).get("active_owned_inventory",{}).get("pagination_complete") is True
        and deep_scan.get("google_drive",{}).get("trashed_owned_inventory_before_cleanup",{}).get("items")==357
        and deep_scan.get("google_drive",{}).get("trashed_owned_inventory_before_cleanup",{}).get("pagination_complete") is True
        and deep_scan.get("google_drive",{}).get("permanent_duplicate_deletions",{}).get("count")==12
        and deep_scan.get("google_drive",{}).get("permanent_duplicate_deletions",{}).get("reclaimed_bytes")==89869
        and len(deep_scan.get("google_drive",{}).get("permanent_duplicate_deletions",{}).get("items",[]))==12
        and all(row.get("md5") and row.get("retained_id") for row in deep_scan.get("google_drive",{}).get("permanent_duplicate_deletions",{}).get("items",[]))
        and deep_scan.get("dropbox",{}).get("used_bytes")==0
        and deep_scan.get("dropbox",{}).get("active_recursive_items")==0
        and deep_scan.get("dropbox",{}).get("active_inventory_complete") is True
        and deep_scan.get("dropbox",{}).get("deleted_recursive_listing_complete") is True
        and deep_scan.get("dropbox",{}).get("mutation_performed") is False
        and deep_scan.get("safety",{}).get("unique_or_ambiguous_items_permanently_deleted") is False
        and deep_scan.get("safety",{}).get("toonbaazi_production_assets_deleted") is False
        and deep_scan.get("safety",{}).get("sharing_changed") is False
        and all(row.get("active_authority") is False for scope in ("google_drive","dropbox") for row in legacy_material.get(scope,{}).get("items",[]))
    )
    evidence["legacy_agent_material_classified"] = legacy_material_safe
    if not legacy_material_safe:
        failures.append("previous-agent material classification is missing, unsafe or over-authorized")

    continuity = load("config/continuity-contract.json")
    continuity_boundaries=continuity.get("boundaries",{})
    continuity_files=continuity.get("authoritative_files",[])
    continuity_preferences=continuity.get("operating_preferences",{})
    communication_preferences=continuity.get("communication_preferences",{})
    continuity_safe=(
        continuity.get("version") == 1
        and bool(continuity.get("continuation_prompt"))
        and all(communication_preferences.get(key) is True for key in (
            "concise_by_default","short_sentences","main_points_only","use_helpful_emojis","long_detail_only_when_requested",
        ))
        and continuity_preferences.get("evidence_first") is True
        and continuity_preferences.get("avoid_redundant_full_rechecks") is True
        and continuity_preferences.get("reuse_fresh_passing_automatic_evidence") is True
        and len(continuity_preferences.get("full_recheck_triggers",[])) >= 5
        and all((ROOT/path).is_file() for path in continuity_files)
        and all(continuity_boundaries.get(key) is False for key in (
            "contains_secrets","contains_personal_filenames","authorizes_cloud_or_laptop_mutation",
            "authorizes_money_or_trading_action","authorizes_permanent_deletion",
            "claims_complete_laptop_evidence","claims_toonbaazi_release_ready",
        ))
        and set(continuity.get("current_packages",{}).values()).issubset({Path(name).name for name in found_zips})
    )
    evidence["continuity_contract_safe"] = continuity_safe
    if not continuity_safe:
        failures.append("durable continuity contract is missing, stale or unsafe")

    owner_operator=load("config/owner-operator-charter.json")
    truth_contract=owner_operator.get("truth_contract",{})
    operator_boundaries=owner_operator.get("boundaries",{})
    inbox_policy=owner_operator.get("approval_inbox_policy",{})
    owner_operator_safe=(
        owner_operator.get("version")==1
        and owner_operator.get("name")=="TOONBAAZI ULTIMATE EXTREME GOD TIER owner-operator charter"
        and len(owner_operator.get("owner_reserved_decisions",[]))>=6
        and len(owner_operator.get("operator_delegated_work",[]))>=6
        and all(truth_contract.get(key) is True for key in (
            "never_hide_failures","never_manufacture_owner_approval","never_convert_missing_evidence_into_success",
            "respectfully_surface_risk_or_contradiction","scores_require_exact_evidence",
        ))
        and all(operator_boundaries.get(key) is False for key in (
            "operator_can_publish_externally","operator_can_accept_oauth_consent","operator_can_move_money_or_trade",
            "operator_can_permanently_delete","operator_can_bypass_law_security_or_platform_policy",
            "owner_approval_replaces_rights_or_safety_evidence",
        ))
        and all(inbox_policy.get(key) is True for key in (
            "show_only_decisions_requiring_owner_authority","do_not_interrupt_owner_for_delegated_work",
            "blocked_items_are_not_actionable","missing_prerequisites_remain_visible",
        ))
    )
    evidence["owner_operator_charter_safe"] = owner_operator_safe
    if not owner_operator_safe:
        failures.append("owner/operator charter is missing, dishonest or over-authorized")

    ultimate=load("config/ultimate-extreme-god-tier.json")
    score_policy=ultimate.get("score_policy",{})
    ultimate_safe=(
        ultimate.get("version") == 1
        and ultimate.get("name") == "ULTIMATE EXTREME GOD-TIER"
        and set(ultimate.get("owner_commands",{})) == {"Status","Recap"}
        and ultimate.get("response_contract",{}).get("include_backend_improvement_footer") is True
        and score_policy.get("never_claim_overall_100_until_all_external_evidence_passes") is True
        and score_policy.get("version") == 2 and score_policy.get("granular_evidence_progress") is True
        and score_policy.get("weights") == {"backend":10,"ch1":30,"toonbaazi":50,"recovery":10}
        and sum(score_policy.get("weights",{}).values()) == 100
        and ultimate.get("automation",{}).get("self_modify_or_auto_merge") is False
        and ultimate.get("protected_boundaries",{}).get("finance_or_trading") is True
    )
    evidence["ultimate_contract_safe"] = ultimate_safe
    if not ultimate_safe:
        failures.append("ULTIMATE EXTREME GOD-TIER control contract is missing or unsafe")

    pipeline=load("config/pipeline-registry.json")
    actual_workflows={path.name for path in (ROOT/".github/workflows").glob("*.yml")}
    expected_workflows=set(pipeline.get("current_workflows",{}))
    configured_pins=pipeline.get("action_pins",{})
    action_pattern=re.compile(r"uses:\s*([^\s@]+)@([a-f0-9]{40})")
    actual_pins: dict[str,set[str]]={}
    for workflow in (ROOT/".github/workflows").glob("*.yml"):
        for action,commit in action_pattern.findall(workflow.read_text(encoding="utf-8")):
            actual_pins.setdefault(action,set()).add(commit)
    action_pins_safe=(
        set(configured_pins)==set(actual_pins)
        and all(
            spec.get("runtime")=="node24"
            and re.fullmatch(r"v\d+\.\d+\.\d+",str(spec.get("release",""))) is not None
            and re.fullmatch(r"[a-f0-9]{40}",str(spec.get("commit",""))) is not None
            and actual_pins.get(action)=={spec.get("commit")}
            for action,spec in configured_pins.items()
        )
    )
    pipeline_safe=(
        pipeline.get("version") == 1
        and pipeline.get("mode") == "fail-closed"
        and actual_workflows == expected_workflows
        and action_pins_safe
        and all(item.get("external_publish") is False and item.get("destructive_actions") is False for item in pipeline.get("current_workflows",{}).values())
        and pipeline.get("current_workflows",{}).get("upload.yml",{}).get("dry_run_only") is True
        and all(pipeline.get("rules",{}).get(key) is expected for key,expected in (
            ("unknown_workflow_blocks",True),("retired_workflow_blocks",True),("retired_agent_blocks",True),
            ("actions_commit_pinned",True),("auto_merge",False),("self_modification",False),
        ))
    )
    evidence["pipeline_registry_safe"] = pipeline_safe
    evidence["github_action_pins"]={action:{"commit":next(iter(commits)),"runtime":configured_pins.get(action,{}).get("runtime"),"match":commits=={configured_pins.get(action,{}).get("commit")}} for action,commits in sorted(actual_pins.items())}
    evidence["current_workflows"] = sorted(actual_workflows)
    if not pipeline_safe:
        failures.append("current/retired pipeline registry drift")

    agent_registry=load("config/agent-registry.json")
    agent_rules=agent_registry.get("rules",{})
    agent_registry_safe=(
        agent_registry.get("version") == 2
        and agent_registry.get("mode") == "exact-allowlist-fail-closed"
        and len(agent_registry.get("runtime_agents",[])) == len(set(agent_registry.get("runtime_agents",[])))
        and len(agent_registry.get("creative_agents",[])) == len(set(agent_registry.get("creative_agents",[])))
        and all(agent_rules.get(key) is True for key in (
            "unknown_runtime_agent_blocks","missing_runtime_agent_blocks","unknown_creative_agent_blocks","retired_family_return_blocks",
        ))
        and all(agent_rules.get(key) is False for key in (
            "agent_self_approval","agent_publish_permission","agent_destructive_permission",
            "agent_money_or_trading_permission","agent_self_modify_or_auto_merge",
        ))
    )
    evidence["agent_registry_safe"] = agent_registry_safe
    if not agent_registry_safe:
        failures.append("agent registry missing, duplicated or unsafe")

    receipts=load("toonbaazi/production/receipt-contract.json")
    receipt_privacy=receipts.get("privacy",{})
    receipt_contract_safe=(
        receipts.get("version") == 1 and receipts.get("episode") == "tb-s01e01"
        and receipts.get("release_requires_all") is True and len(receipts.get("receipts",{})) == 7
        and all(spec.get("required_true") for spec in receipts.get("receipts",{}).values())
        and all(receipt_privacy.get(key) is False for key in ("tokens","credentials","passphrases","private_conversations","personal_filenames"))
    )
    evidence["production_receipt_contract_safe"] = receipt_contract_safe
    if not receipt_contract_safe:
        failures.append("EP01 production receipt contract missing or unsafe")

    ch1=load("config/ch1-control-contract.json");ch1_safety=ch1.get("safety",{})
    ch1_contract_safe=(
        ch1.get("version") == 1 and ch1.get("expected_handle") == "@unfortunatelyhuman_"
        and len(ch1.get("receipt_required_true",[])) >= 5
        and all(ch1_safety.get(key) is False for key in (
            "administrator_mode","endpoint_security_weakening","unchanged_package_retry_after_policy_block",
            "youtube_write_authorized","credential_or_token_reporting","automatic_branding_change",
        ))
    )
    evidence["ch1_control_contract_safe"] = ch1_contract_safe
    if not ch1_contract_safe:
        failures.append("CH1 owner-control contract missing or unsafe")

    engineering=load("config/autonomy-engineering.json")
    adopted=engineering.get("adopted",{});rejected=engineering.get("rejected_claims",{})
    engineering_safe=(
        engineering.get("version") == 1
        and {"multi_writer_audit_dag_v2","kill_switch","github_scheduled_audit"}.issubset(adopted)
        and all(value is False for value in rejected.values())
        and "level_9_self_healing" in engineering.get("deferred_until_measured_need",{})
    )
    evidence["autonomy_engineering_safe"] = engineering_safe
    if not engineering_safe:
        failures.append("autonomy engineering contract missing or overclaims capability")

    control = load("config/control-plane.json")
    channel_ids = [item.get("id") for item in control.get("channels", [])]
    evidence["active_channels"] = channel_ids
    if channel_ids != ["toonbaazi"] or control.get("autonomy", {}).get("external_publish") is not False:
        failures.append("control plane is not Toonbaazi-only and fail-closed")

    branding_root = ROOT / "channel1-dark-v3"
    non_branding = sorted(
        p.relative_to(branding_root).as_posix()
        for p in branding_root.rglob("*")
        if p.is_file() and "branding" not in p.relative_to(branding_root).parts
    )
    evidence["unfortunately_human_non_branding_files"] = non_branding
    if non_branding:
        failures.append("obsolete Unfortunately Human implementation returned")

    matrix = load("toonbaazi/production/completeness-matrix.json")
    states: dict[str, int] = {}
    for item in matrix.get("capabilities", []):
        state = item.get("state", "missing")
        states[state] = states.get(state, 0) + 1
    reviews = list((ROOT / "toonbaazi/production/episodes").glob("*/review-status.json"))
    release_ready = bool(reviews) and all(load(str(p.relative_to(ROOT))).get("release_ready") is True for p in reviews)
    rights = load("state/rights-manifest.json").get("items", {})
    rights_ready = bool(rights) and all(item.get("approved") is True for item in rights.values())
    retirement_safe = (
        release_ready and rights_ready and not states.get("blocked", 0)
        and not states.get("waiting-evidence", 0) and not states.get("specified", 0)
    )
    evidence["toonbaazi_capability_states"] = states
    evidence["toonbaazi_release_ready"] = release_ready
    evidence["toonbaazi_rights_ready"] = rights_ready
    evidence["toonbaazi_source_retirement_safe"] = retirement_safe

    # KHATTRI SUPREME V1 naming: one public name, alias-safe technical line.
    naming = load("config/supreme-v1-naming.json")
    builder_text = (ROOT / "tools/build_laptop_kit.py").read_text(encoding="utf-8")
    updater_text = (ROOT / "kit-source-v11.23/app/scripts/auto_updater.py").read_text(encoding="utf-8")
    mirror_text = (ROOT / "kit-source-v11.23/app/scripts/laptop_runtime_mirror.py").read_text(encoding="utf-8")
    naming_safe = (
        naming.get("canonical_display_name") == "KHATTRI SUPREME V1"
        and len({row["name"] for row in naming["drive"]["layout"]}) == len(naming["drive"]["layout"])
        and naming["boundaries"]["permanent_deletion"] is False
        and naming["boundaries"]["real_money_access"] is False
        and naming["boundaries"]["ch2_unlock"] is False
        and 'ZIP_WRAPPER = "KHATTRI-SUPREME-V1"' in builder_text
        and 'CANONICAL_FOLDER_NAME = "KHATTRI SUPREME V1"' in updater_text
        and 'CANONICAL_KIT_SYNC_FOLDER_NAME = "KHATTRI SUPREME V1"' in mirror_text
        and "Khattri-Sovereign-Core-v11" in updater_text  # installed-kit alias, not a second root
    )
    evidence["supreme_v1_naming_safe"] = naming_safe
    if not naming_safe:
        failures.append("KHATTRI SUPREME V1 naming contract or alias pins drifted")

    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ok": not failures,
        "mode": "read-only-fail-closed",
        "failures": failures,
        "evidence": evidence,
        "boundaries": {
            "cloud_mutation": False,
            "laptop_mutation": False,
            "toonbaazi_source_retirement_authorized": retirement_safe,
        },
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
