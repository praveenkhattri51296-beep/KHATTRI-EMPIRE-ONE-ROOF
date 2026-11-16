#!/usr/bin/env python3
"""Evaluate wipe prerequisites without implementing any wipe operation."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/laptop-wipe-readiness-contract.json"
EVIDENCE_PATH = "state/laptop-wipe-readiness-evidence.json"
REQUIRED_EVIDENCE = [
    "exact_physical_disk_map", "metadata_only_inventory", "trading_finance_exclusion",
    "important_data_classification", "encrypted_backup_a", "encrypted_backup_b",
    "source_to_backup_hash_manifest", "archive_integrity_test", "isolated_restore_test",
    "restored_hash_comparison", "windows_reinstall_media", "driver_and_network_recovery",
    "license_and_recovery_readiness", "post_restore_plan", "exact_owner_wipe_approval",
]
REQUIRED_BOUNDARIES = {"wipe_authorized_now", "contains_wipe_command", "automatic_delete", "automatic_format", "automatic_partition_change", "raw_personal_data_to_arena", "plaintext_secret_to_drive", "touches_trading_finance", "claims_backup_complete", "claims_restore_passed"}
RESTORE_KEYS = {"must_use_isolated_destination", "must_not_overwrite_source", "critical_files_restore_required", "restored_hash_match_required", "archive_open_test_required", "failed_or_partial_restore_blocks_wipe"}
APPROVAL_KEYS = {"must_name_exact_physical_disk", "must_follow_passing_backup_and_restore_evidence", "blanket_all_disk_approval_rejected", "approval_expires_on_disk_map_or_backup_change", "separate_approval_required_per_additional_disk"}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def main():
    try:
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
        if not isinstance(contract, dict):
            raise ValueError("contract must be an object")
    except (OSError, ValueError):
        print(json.dumps({"ok": False, "state": "BLOCKED_EVIDENCE_INCOMPLETE", "wipe_capability_present": False, "wipe_authorized": False, "failures": ["wipe contract unreadable, malformed or ambiguous"]}, indent=2))
        return 1
    evidence_path = ROOT / EVIDENCE_PATH
    failures = []
    if contract.get("evidence_path") != EVIDENCE_PATH or contract.get("required_evidence") != REQUIRED_EVIDENCE:
        failures.append("wipe evidence path or required proof set drift")
    boundaries = contract.get("boundaries")
    if not isinstance(boundaries, dict) or set(boundaries) != REQUIRED_BOUNDARIES or any(value is not False for value in boundaries.values()):
        failures.append("wipe boundary enabled or incomplete")
    if contract.get("mode") != "READINESS_ONLY_NO_WIPE_CAPABILITY":
        failures.append("gate mode drift")
    if contract.get("required_drives") != ["C:", "D:", "E:", "F:", "G:"]:
        failures.append("required drive coverage drift")
    backup = contract.get("backup_policy")
    backup = backup if isinstance(backup, dict) else {}
    if type(backup.get("minimum_independent_copies")) is not int or backup.get("minimum_independent_copies") != 2 or backup.get("same_physical_disk_does_not_count_as_independent") is not True:
        failures.append("independent backup policy drift")
    if backup.get("plaintext_cloud_backup_allowed") is not False or backup.get("passphrase_in_receipt_allowed") is not False or backup.get("hash_algorithm") != "sha256":
        failures.append("secret-safe backup boundary drift")
    exclusions = contract.get("permanent_exclusions")
    if not isinstance(exclusions, list) or "trading and finance content" not in exclusions:
        failures.append("trading/finance exclusion contract drift")
    restore = contract.get("restore_policy")
    if not isinstance(restore, dict) or set(restore) != RESTORE_KEYS or any(value is not True for value in restore.values()):
        failures.append("restore policy is not fully fail-closed")
    approval = contract.get("owner_approval_policy")
    if not isinstance(approval, dict) or set(approval) != APPROVAL_KEYS or any(value is not True for value in approval.values()):
        failures.append("exact owner approval policy drift")

    evidence = None
    asserted = 0
    if evidence_path.parent.is_symlink():
        failures.append("wipe evidence parent is a symlink")
    elif evidence_path.exists() or evidence_path.is_symlink():
        try:
            if evidence_path.is_symlink() or not evidence_path.is_file():
                raise ValueError("unsafe evidence file")
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
            if not isinstance(evidence, dict):
                raise ValueError("invalid evidence object")
        except (OSError, ValueError):
            failures.append("wipe evidence unreadable, malformed or ambiguous")
        if isinstance(evidence, dict):
            items = evidence.get("evidence")
            if not isinstance(items, dict) or any(not isinstance(item, dict) for item in items.values()):
                failures.append("wipe evidence map is invalid")
            else:
                asserted = sum(items.get(name, {}).get("verified") is True for name in REQUIRED_EVIDENCE)
            if evidence.get("trading_finance_touched") is not False:
                failures.append("trading/finance exclusion is not asserted")
            if evidence.get("raw_personal_data_uploaded_to_arena") is not False:
                failures.append("raw personal data boundary is not asserted")
            if evidence.get("disk_map_unchanged") is not True:
                failures.append("exact physical disk map is not asserted unchanged")

    # Boolean assertions are not independent proof. No validators yet establish the
    # actual backup/restore, impact, rollback, physical-device and approval evidence.
    # Never promote readiness based on a synthetic complete set of flags.
    missing = list(REQUIRED_EVIDENCE)
    report = {
        "ok": not failures,
        "project": "ULTIMATE EXTREME GOD-TIER",
        "state": "BLOCKED_EVIDENCE_INCOMPLETE",
        "wipe_capability_present": False,
        "wipe_authorized": False,
        "evidence_present": evidence is not None,
        "requirements_verified": 0,
        "requirements_asserted_unverified": asserted,
        "requirements_total": len(REQUIRED_EVIDENCE),
        "missing": missing,
        "trading_finance_excluded": None,
        "additional_required_unverified": ["impact_preview", "rollback_recovery_evidence", "physical_device_availability"],
        "failures": failures,
        "truth": "Readiness remains blocked: boolean claims are not independently validated proof. No wipe capability or authorization exists."
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
