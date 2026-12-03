#!/usr/bin/env python3
"""Read-only validation of non-CH1 security provisioning boundaries.

The gate confirms contract structure and fails closed if trust roots, live
secrets, or managed vaults are accidentally claimed as provisioned in this
repository contract. It never opens secret material, accesses Drive, contacts a
provider, or changes runtime state. A passing contract is not deployment proof.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CONTRACT_REL = Path("config/pillar-security-contract.json")
PILLARS = ("CH2", "FACEBOOK", "INSTAGRAM", "CH3")
EXPECTED_BOUNDARIES = {
    "CH1": "OWNER_PROTECTED_STATUS_ONLY_NO_WRITE_NO_OWNER_KEY_ENROLLMENT",
    "CH2": "TOONBAAZI_ONLY",
    "FACEBOOK": "CH2_SOURCE_RECEIPT_REQUIRED_AND_OWN_CREDENTIALS",
    "INSTAGRAM": "INDEPENDENT_NO_CROSS_PILLAR_INPUTS_BY_DEFAULT",
    "CH3": "INDEPENDENT_RESEARCH_AND_SOURCE_SCOPE",
    "TRADING": "LOCKED_NO_AGENT_ACCESS_NO_EXECUTION",
}
EXPECTED_SECRET_REFERENCE_NAMES = {
    "CH2": [
        "CH2_YOUTUBE_OAUTH_CLIENT_ID_REF",
        "CH2_YOUTUBE_OAUTH_CLIENT_SECRET_REF",
        "CH2_YOUTUBE_REFRESH_TOKEN_REF",
        "CH2_YOUTUBE_CHANNEL_ID_REF",
    ],
    "FACEBOOK": [
        "FACEBOOK_META_APP_SECRET_REF",
        "FACEBOOK_PAGE_ACCESS_TOKEN_REF",
        "FACEBOOK_PAGE_ID_REF",
    ],
    "INSTAGRAM": [
        "INSTAGRAM_META_APP_SECRET_REF",
        "INSTAGRAM_ACCOUNT_ACCESS_TOKEN_REF",
        "INSTAGRAM_IG_USER_ID_REF",
    ],
    "CH3": [
        "CH3_YOUTUBE_OAUTH_CLIENT_ID_REF",
        "CH3_YOUTUBE_OAUTH_CLIENT_SECRET_REF",
        "CH3_YOUTUBE_REFRESH_TOKEN_REF",
        "CH3_YOUTUBE_CHANNEL_ID_REF",
    ],
}


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _read_contract(root: Path) -> dict[str, Any] | None:
    try:
        root_real = root.resolve(strict=True)
        path = root / CONTRACT_REL
        cursor = root
        for part in CONTRACT_REL.parts:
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
    return document if type(document) is dict else None


def evaluate(root: Path = ROOT) -> dict[str, Any]:
    failures: list[str] = []
    contract = _read_contract(root)
    if contract is None:
        failures.append("pillar security contract is missing, unsafe, or invalid")
        contract = {}
    if set(contract) != {
        "schema", "version", "contract_state", "scope", "owner_approval",
        "pillar_vaults", "external_credentials", "truth",
    }:
        failures.append("pillar security contract fields are invalid or may contain unreviewed material")
    if contract.get("schema") != "KHATTRI_SUPREME_V1_PILLAR_SECURITY_CONTRACT_V1":
        failures.append("pillar security contract schema is invalid")
    if type(contract.get("version")) is not int or contract.get("version") != 1:
        failures.append("pillar security contract version is invalid")
    if contract.get("contract_state") != "LOCAL_IMPLEMENTATION_PRESENT_OWNER_TRUST_AND_MANAGED_VAULTS_NOT_PROVISIONED":
        failures.append("pillar security contract must not claim provisioning or deployment")

    scope = contract.get("scope")
    if not isinstance(scope, dict):
        failures.append("pillar security scope is missing")
        scope = {}
    if set(scope) != {
        "managed_pillars", "preserved_pillar_boundaries", "shared_platform_credentials",
        "shared_owner_signing_keys", "shared_nonce_namespaces",
    }:
        failures.append("pillar security scope fields are invalid")
    if scope.get("managed_pillars") != list(PILLARS):
        failures.append("managed approval/vault scope must be exactly CH2, Facebook, Instagram, and CH3")
    if scope.get("preserved_pillar_boundaries") != EXPECTED_BOUNDARIES:
        failures.append("pillar security contract changed a protected/source boundary")
    for flag in ("shared_platform_credentials", "shared_owner_signing_keys", "shared_nonce_namespaces"):
        if scope.get(flag) is not False:
            failures.append(f"pillar security isolation rule {flag} must remain false")

    approval = contract.get("owner_approval")
    if not isinstance(approval, dict):
        failures.append("owner-approval contract is missing")
        approval = {}
    if set(approval) != {
        "implementation", "cli", "algorithm", "public_key_encoding", "fingerprint",
        "payload_schema", "envelope_schema", "canonicalization", "action", "scope",
        "maximum_lifetime_seconds", "one_time_256_bit_nonce_required",
        "exact_pillar_target_artifact_and_contract_hash_binding",
        "public_key_in_approval_is_authority", "signature_grants_platform_rights_or_publishing_authority",
        "private_key_loaded_by_verifier", "verifier_trust_roots", "nonce_store", "operational_integration",
    }:
        failures.append("owner-approval contract fields are invalid")
    if approval.get("implementation") != "scripts/pillar_owner_approval.py" or approval.get("cli") != "scripts/pillar_owner_approval_cli.py":
        failures.append("owner-approval implementation binding is invalid")
    expected_approval_literals = {
        "algorithm": "Ed25519",
        "public_key_encoding": "DER SubjectPublicKeyInfo",
        "fingerprint": "SHA-256 of the exact DER public-key bytes",
        "payload_schema": "PILLAR_OWNER_APPROVAL_PAYLOAD_V1",
        "envelope_schema": "PILLAR_OWNER_APPROVAL_V1",
        "canonicalization": "Sorted-key, compact UTF-8 JSON over an ASCII-only string payload",
        "action": "APPROVE_RELEASE",
        "scope": "SINGLE_ARTIFACT_RELEASE_APPROVAL",
    }
    for field, expected in expected_approval_literals.items():
        if approval.get(field) != expected:
            failures.append(f"owner-approval field {field} is invalid")
    if type(approval.get("maximum_lifetime_seconds")) is not int or approval.get("maximum_lifetime_seconds") != 300:
        failures.append("owner-approval cryptographic profile is invalid")
    for flag in (
        "one_time_256_bit_nonce_required",
        "exact_pillar_target_artifact_and_contract_hash_binding",
        "public_key_in_approval_is_authority",
        "signature_grants_platform_rights_or_publishing_authority",
        "private_key_loaded_by_verifier",
    ):
        expected = flag not in {
            "public_key_in_approval_is_authority",
            "signature_grants_platform_rights_or_publishing_authority",
            "private_key_loaded_by_verifier",
        }
        if approval.get(flag) is not expected:
            failures.append(f"owner-approval rule {flag} must remain {expected}")
    if approval.get("operational_integration") != {
        "publisher_gates_changed": False,
        "external_action_performed_by_verifier": False,
        "authorization_complete": False,
    }:
        failures.append("owner-approval primitive must remain non-publishing and non-authorizing")

    trust = approval.get("verifier_trust_roots")
    if not isinstance(trust, dict):
        failures.append("owner trust-root contract is missing")
        trust = {}
    trust_pillars = trust.get("trust_root_per_pillar")
    if set(trust) != {"state", "owner_confirmation_source", "trust_root_per_pillar"}:
        failures.append("trust-root fields are invalid or may contain unreviewed material")
    if trust.get("state") != "NOT_PROVISIONED":
        failures.append("owner trust roots must remain unprovisioned in repository configuration")
    if trust.get("owner_confirmation_source") != "INDEPENDENT_OWNER_CONTROLLED_OUT_OF_BAND_RECORD":
        failures.append("owner trust-root confirmation must remain independent and out-of-band")
    if not isinstance(trust_pillars, dict) or set(trust_pillars) != set(PILLARS):
        failures.append("trust-root inventory must contain only the four managed pillars")
        trust_pillars = {}
    for pillar in PILLARS:
        row = trust_pillars.get(pillar)
        if (
            not isinstance(row, dict)
            or set(row) != {"state", "fingerprint_sha256"}
            or row.get("state") != "NOT_PROVISIONED"
            or row.get("fingerprint_sha256") is not None
        ):
            failures.append(f"{pillar} trust root must not be provisioned in repository configuration")

    nonce_store = approval.get("nonce_store")
    if not isinstance(nonce_store, dict):
        failures.append("owner-approval nonce-store contract is missing")
        nonce_store = {}
    if set(nonce_store) != {
        "implementation", "state", "atomic_first_claim", "auto_delete_claims", "production_multi_host_store",
    }:
        failures.append("nonce-store contract fields are invalid")
    if nonce_store.get("implementation") != "scripts/pillar_approval_nonce_store.py":
        failures.append("nonce-store implementation binding is invalid")
    if nonce_store.get("state") != "LOCAL_SINGLE_HOST_PROTOTYPE_NOT_PROVISIONED_FOR_OPERATIONS" or nonce_store.get("atomic_first_claim") != "O_EXCL plus file and directory fsync":
        failures.append("nonce-store capability declaration is invalid")
    if nonce_store.get("production_multi_host_store") is not False:
        failures.append("local nonce-store prototype must not be described as production multi-host storage")
    if nonce_store.get("auto_delete_claims") is not False:
        failures.append("nonce claims must not be automatically deleted")

    vaults = contract.get("pillar_vaults")
    if not isinstance(vaults, dict):
        failures.append("per-pillar vault contract is missing")
        vaults = {}
    if set(vaults) != {
        "implementation", "backing_local_vault", "state", "local_backend_is_production_managed_vault",
        "live_secrets_migrated", "platform_credentials_provisioned", "drive_or_dropbox_is_secret_storage",
        "separate_managed_identity_required_per_pillar", "separate_managed_vault_required_per_pillar",
        "secret_names_must_be_pillar_scoped", "secret_reference_names_only",
        "unique_local_passphrases_enforced", "pillars",
    }:
        failures.append("per-pillar vault contract fields are invalid")
    if vaults.get("implementation") != "autopilot/pillar_secret_vault.py" or vaults.get("backing_local_vault") != "autopilot/secret_vault.py":
        failures.append("per-pillar vault implementation binding is invalid")
    if not isinstance(contract.get("truth"), str) or contract.get("truth") != (
        "This contract records implemented and tested local primitives only. No owner trust roots, live credentials, "
        "managed per-pillar vaults, persistent production nonce service, or publisher integration have been provisioned. "
        "Signature acceptance is not release, account, rights, or publishing authority."
    ):
        failures.append("pillar security contract truth statement is invalid")
    if vaults.get("state") != "PER_PILLAR_LOCAL_FACADE_IMPLEMENTED_TESTED_MANAGED_PROVIDER_NOT_PROVISIONED":
        failures.append("per-pillar vault contract must keep the managed provider unprovisioned")
    for flag in (
        "local_backend_is_production_managed_vault",
        "live_secrets_migrated",
        "platform_credentials_provisioned",
        "drive_or_dropbox_is_secret_storage",
    ):
        if vaults.get(flag) is not False:
            failures.append(f"vault safety rule {flag} must remain false")
    if vaults.get("separate_managed_identity_required_per_pillar") is not True:
        failures.append("each pillar must require its own managed service identity")
    if vaults.get("separate_managed_vault_required_per_pillar") is not True:
        failures.append("each pillar must require its own managed vault")
    if vaults.get("secret_names_must_be_pillar_scoped") is not True:
        failures.append("secret names must remain pillar-scoped")
    if vaults.get("secret_reference_names_only") is not True:
        failures.append("repository vault catalog must contain reference names only, never credential values")
    if vaults.get("unique_local_passphrases_enforced") is not False:
        failures.append("the local facade must not claim to enforce passphrase uniqueness")
    vault_pillars = vaults.get("pillars")
    if not isinstance(vault_pillars, dict) or set(vault_pillars) != set(PILLARS):
        failures.append("vault inventory must contain only the four managed pillars")
        vault_pillars = {}
    for pillar in PILLARS:
        row = vault_pillars.get(pillar)
        if (
            not isinstance(row, dict)
            or set(row) != {
                "facade_scope", "managed_vault", "platform_credentials", "secret_reference_names",
            }
            or row.get("facade_scope") != f"{pillar.lower()}.*"
            or row.get("managed_vault") != "NOT_PROVISIONED"
            or row.get("platform_credentials") != "NOT_PROVISIONED"
            or row.get("secret_reference_names") != EXPECTED_SECRET_REFERENCE_NAMES[pillar]
        ):
            failures.append(f"{pillar} managed vault placeholders must be namespaced reference names only and remain unprovisioned")

    external = contract.get("external_credentials")
    if not isinstance(external, dict):
        failures.append("external credential boundary is missing")
        external = {}
    if set(external) != {
        "drive_authorization_is_owner_signing_authority", "drive_authorization_is_platform_oauth",
        "credential_material_in_chat_reports_repository_or_drive", "human_platform_consent_required",
        "publisher_scopes_must_be_minimal_and_pillar_bound",
    }:
        failures.append("external credential boundary fields are invalid")
    for flag in (
        "drive_authorization_is_owner_signing_authority",
        "drive_authorization_is_platform_oauth",
        "credential_material_in_chat_reports_repository_or_drive",
    ):
        if external.get(flag) is not False:
            failures.append(f"external credential rule {flag} must remain false")
    if external.get("human_platform_consent_required") is not True:
        failures.append("human platform consent must remain required")
    if external.get("publisher_scopes_must_be_minimal_and_pillar_bound") is not True:
        failures.append("publisher credentials must remain minimally scoped and pillar-bound")

    ok = not failures
    return {
        "schema": "KHATTRI_SUPREME_V1_PILLAR_SECURITY_GATE_V1",
        "ok": ok,
        "state": "LOCAL_SECURITY_PRIMITIVES_TESTED_SETUP_REQUIRED" if ok else "SECURITY_CONTRACT_INVALID",
        "failures": failures,
        "managed_pillars": list(PILLARS),
        "trust_roots_provisioned": False,
        "managed_vaults_provisioned": False,
        "platform_credentials_provisioned": False,
        "readiness_achieved": False,
        "ch1_scope_changed": False,
        "trading_unlocked": False,
        "external_network_calls": 0,
        "secrets_read_or_written": False,
        "publishing_performed": False,
        "truth": "This read-only gate validates repository policy only; it does not attest owner setup, deployment, credentials, or channel operations.",
    }


def main() -> int:
    report = evaluate(ROOT)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
