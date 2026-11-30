#!/usr/bin/env python3
"""Fail closed on laptop-bridge backdoor, secret, persistence, and deletion drift."""
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
PATH = ROOT / "config/laptop-owner-approval-bridge-contract.json"


MAX_CONTRACT_BYTES = 256 * 1024


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous contract")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite contract number")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite contract number")
    return number


def _load_contract():
    # Fixed local source only. Reuse descriptor/ancestor/identity checks;
    # an aliased contract must not supply readiness evidence.
    from scripts.v1_release_evidence import _read
    raw, _ = _read(PATH.absolute(), MAX_CONTRACT_BYTES)
    contract = json.loads(raw, object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant, parse_float=_finite_float)
    if not isinstance(contract, dict):
        raise ValueError("contract object required")
    for key in ("readiness", "connection_model", "default_capability",
                "owner_signature_policy", "mutation_gate", "superseded_paths",
                "current_evidence", "ch2_laptop_sync"):
        if not isinstance(contract.get(key), dict):
            raise ValueError("contract section required")
    if not isinstance(contract["current_evidence"].get("google_drive_vault_metadata_observation"), dict):
        raise ValueError("observation object required")
    for value in (contract.get("always_excluded"),
                  contract["owner_signature_policy"].get("signed_fields")):
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValueError("contract string list required")
    return contract


def main():
    try:
        contract = _load_contract()
    except (OSError, ValueError, UnicodeError, RecursionError):
        print(json.dumps({"ok": False, "state": "HOLD",
                          "remote_laptop_access_available": False,
                          "failures": ["contract unavailable, unsafe, ambiguous or malformed"]}))
        return 1
    failures = []
    readiness = contract.get("readiness", {})
    connection = contract.get("connection_model", {})
    default = contract.get("default_capability", {})
    signature = contract.get("owner_signature_policy", {})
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
    # Legacy Drive inbox polling is not a V1 device-session transport. Optional
    # migration flags may document refusal, never silently introduce that route.
    for key in ("cloud_command_mailbox", "legacy_credential_reuse"):
        if connection.get(key, False) is not False:
            failures.append("unsafe legacy migration capability: " + key)
    if (signature.get("state") != "DESIGNED_NOT_PROVISIONED"
            or signature.get("algorithm") != "Ed25519"
            or signature.get("payload_encoding") != "RFC8785_JSON_CANONICALIZATION"
            or signature.get("trust_anchor_fingerprint_required") is not True
            or signature.get("trust_anchor_fingerprint_source") != "owner-local-out-of-band-confirmation"
            or signature.get("trust_anchor_fingerprint_provisioned") is not False
            or signature.get("public_key_supplied_with_request_is_authority") is not False
            or signature.get("private_key_location") != "owner-local-hardware-backed-vault"
            or signature.get("private_key_exported") is not False
            or signature.get("maximum_signature_age_seconds") != 300
            or signature.get("one_time_nonce_required") is not True
            or signature.get("replay_rejected") is not True
            or signature.get("cloud_attestation_authorizes_laptop") is not False
            or signature.get("verifier_deployed") is not False):
        failures.append("owner signature trust policy missing, unsafe or overstated")
    required_signed_fields = {"action", "target", "nonce", "issued_at", "expires_at", "device_id", "scope", "contract_sha256"}
    if set(signature.get("signed_fields", [])) != required_signed_fields:
        failures.append("owner signature payload must bind every exact action and device field")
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
    vault_observation = evidence.get("google_drive_vault_metadata_observation", {})
    if (evidence.get("google_drive_personal_encrypted_vault_folder_has_active_vault_files") is not True
            or vault_observation.get("folder_owner_only") is not True
            or type(vault_observation.get("my_vault_01_direct_items")) is not int
            or vault_observation.get("my_vault_01_direct_items") < 1
            or type(vault_observation.get("nested_c9r_named_files")) is not int
            or vault_observation.get("nested_c9r_named_files") < 1):
        failures.append("Drive vault metadata observation missing or inconsistent")
    if (vault_observation.get("content_opened") is not False
            or vault_observation.get("laptop_sync_verified") is not False
            or vault_observation.get("account_quota_bytes") is not None):
        failures.append("Drive vault metadata overstated content, sync or quota proof")

    ch2 = contract.get("ch2_laptop_sync", {})
    ch2_required_keys = (
        "sync_enabled", "sync_mode", "target_pillar", "target_episode",
        "exact_take_state", "voice_cast_locked", "laptop_24_7_capable",
        "sync_status", "owner_approval_required", "always_excluded",
    )
    for key in ch2_required_keys:
        if key not in ch2:
            failures.append("ch2 laptop sync missing key: " + key)
    if ch2.get("sync_enabled") is not False:
        failures.append("ch2 laptop sync must remain disabled without owner session")
    if ch2.get("sync_mode") != "READ_ONLY_INVENTORY":
        failures.append("ch2 sync mode must be READ_ONLY_INVENTORY")
    if ch2.get("target_pillar") != "CH2":
        failures.append("ch2 sync target pillar must be CH2")
    if ch2.get("target_episode") != "tb-s01e01":
        failures.append("ch2 sync target episode must be tb-s01e01")
    if ch2.get("exact_take_state") != "PENDING":
        failures.append("ch2 exact take state must remain PENDING")
    if ch2.get("voice_cast_locked") is not True:
        failures.append("ch2 voice cast must be locked")
    if ch2.get("laptop_24_7_capable") is not False:
        failures.append("ch2 laptop 24/7 must remain false without device agent")
    if ch2.get("sync_status") != "NO_DEVICE_AGENT_NO_REMOTE_ACCESS":
        failures.append("ch2 sync status must reflect no device agent")
    if ch2.get("owner_approval_required") is not True:
        failures.append("ch2 sync owner approval required must be true")

    report = {
        "ok": not failures,
        "state": contract.get("state"),
        "contract_process_completion": readiness.get("contract_process_completion"),
        "live_bridge_readiness": readiness.get("live_bridge_readiness"),
        "remote_laptop_access_available": readiness.get("remote_laptop_access_available"),
        "ch2_sync_status": ch2.get("sync_status"),
        "ch2_exact_take_state": ch2.get("exact_take_state"),
        "owner_signature": {
            "algorithm": signature.get("algorithm"),
            "state": signature.get("state"),
            "trust_anchor_fingerprint_provisioned": signature.get("trust_anchor_fingerprint_provisioned"),
            "verifier_deployed": signature.get("verifier_deployed"),
        },
        "drive_vault_metadata_observation": {
            "observed_on": vault_observation.get("observed_on"),
            "folder_owner_only": vault_observation.get("folder_owner_only"),
            "active_files_observed": evidence.get("google_drive_personal_encrypted_vault_folder_has_active_vault_files"),
            "laptop_sync_verified": vault_observation.get("laptop_sync_verified"),
            "account_quota_bytes": vault_observation.get("account_quota_bytes"),
        },
        "failures": failures,
        "truth": contract.get("truth"),
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
