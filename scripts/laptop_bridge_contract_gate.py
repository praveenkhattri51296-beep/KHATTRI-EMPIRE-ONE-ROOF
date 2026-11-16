#!/usr/bin/env python3
"""Fail closed on laptop-bridge backdoor, secret, persistence, and deletion drift."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "config/laptop-owner-approval-bridge-contract.json"


def main():
    contract = json.loads(PATH.read_text(encoding="utf-8"))
    failures = []
    readiness = contract.get("readiness", {})
    connection = contract.get("connection_model", {})
    default = contract.get("default_capability", {})
    mutation = contract.get("mutation_gate", {})
    superseded = contract.get("superseded_paths", {})
    evidence = contract.get("current_evidence", {})

    if readiness.get("contract_process_completion") != 100:
        failures.append("contract process completion drift")
    for key in (
        "device_agent_installed",
        "device_identity_verified",
        "outbound_session_verified",
        "remote_laptop_access_available",
    ):
        if readiness.get(key) is not False:
            failures.append("unproved live readiness: " + key)
    if readiness.get("live_bridge_readiness") != 0:
        failures.append("live bridge readiness must remain zero without evidence")
    required_true = (
        "device_initiated_outbound_only",
        "short_lived_session_credentials",
        "device_generated_identity_required",
        "command_allowlist_required",
        "owner_visible_kill_switch_required",
    )
    if any(connection.get(key) is not True for key in required_true):
        failures.append("safe connection control missing")
    forbidden_connection = (
        "inbound_listener",
        "open_router_port",
        "arbitrary_remote_shell",
        "unattended_permanent_session",
        "owner_passphrase_used_as_bridge_credential",
        "owner_passphrase_collected_by_chat_or_cloud",
    )
    if any(connection.get(key) is not False for key in forbidden_connection):
        failures.append("backdoor or secret-collection capability enabled")
    if (default.get("mode") != "READ_ONLY_METADATA"
            or default.get("candidate_drives") != ["C:", "D:", "E:", "F:", "G:"]
            or default.get("drive_presence_must_be_observed") is not True):
        failures.append("read-only drive scope or presence requirement drift")
    for key in ("reads_file_contents", "opens_encrypted_vaults", "requests_vault_passphrase", "moves_files", "deletes_files", "changes_permissions", "installs_software", "requires_administrator"):
        if default.get(key) is not False:
            failures.append("unsafe default capability: " + key)
    exclusions = " ".join(contract.get("always_excluded", [])).lower()
    if "trading" not in exclusions or "finance" not in exclusions or "khattri" not in exclusions:
        failures.append("protected exclusions missing")
    for key in ("fresh_exact_owner_approval", "exact_source_and_destination_manifest", "selected_file_sha256", "independent_backup_required", "backup_verification_required", "temporary_restore_test_required", "rollback_plan_required", "recoverable_trash_before_permanent_deletion"):
        if mutation.get(key) is not True:
            failures.append("mutation evidence gate missing: " + key)
    for key in ("enabled_by_default", "automatic_permanent_deletion", "ambiguous_or_unique_file_deletion"):
        if mutation.get(key) is not False:
            failures.append("unsafe mutation default: " + key)
    if any(value is not False for value in superseded.values()):
        failures.append("blocked V4/bypass path re-enabled")
    if (evidence.get("laptop_c_e_f_g_inventory_observed") is not False
            or evidence.get("laptop_c_d_e_f_g_inventory_observed") is not False
            or evidence.get("trading_material_touched") is not False):
        failures.append("unobserved laptop evidence overstated")

    report = {
        "ok": not failures,
        "state": contract.get("state"),
        "contract_process_completion": readiness.get("contract_process_completion"),
        "live_bridge_readiness": readiness.get("live_bridge_readiness"),
        "remote_laptop_access_available": readiness.get("remote_laptop_access_available"),
        "failures": failures,
        "truth": contract.get("truth"),
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
