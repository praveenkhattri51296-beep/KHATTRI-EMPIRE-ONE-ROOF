#!/usr/bin/env python3
"""Build one privacy-minimal, read-only owner status report.

The report combines repository hygiene, Toonbaazi release evidence and an optional
aggregate Guardian V4 status exported by the owner laptop. It never trades,
moves money, uploads, deletes, or reads personal file names.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_JSON = ROOT / "reports" / "owner-status.json"
REPORT_TEXT = ROOT / "reports" / "owner-status.txt"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def guardian_summary(path: Path | None, previous_path: Path | None = None) -> tuple[dict, list[str]]:
    if path is None or not path.is_file():
        installation_path=ROOT/"state/laptop-installation-status.json"
        if installation_path.is_file():
            installation=load(installation_path)
            boundaries=installation.get("safety_boundary",{})
            safe=(
                installation.get("schema") == 1
                and installation.get("overall") == "BLOCKED_BY_WINDOWS_POLICY"
                and boundaries.get("retry_unchanged_packages") is False
                and boundaries.get("administrator_mode") is False
                and boundaries.get("disable_or_weaken_endpoint_security") is False
                and boundaries.get("relocate_code_to_bypass_policy") is False
            )
            if safe:
                return ({
                    "state":"BLOCKED_BY_WINDOWS_POLICY",
                    "reported_at":installation.get("observed_at"),
                    "reason":"Historical V9 and Guardian V4 attempts stopped safely; V10 package readiness is historical and current receipt status is evaluated separately.",
                    "verifier_installed":False,"portable_v10_package_ready":installation.get("verifier_v10",{}).get("package_ready") is True,
                    "portable_v10_owner_run_verified":None,
                    "guardian_installed":False,"mutation_authorized":False,
                },[])
        return ({
            "state": "UNVERIFIED",
            "reason": "No current owner-laptop Guardian V4 aggregate report is available in this runtime.",
            "mutation_authorized": False,
        }, [])
    raw = load(path)
    failures: list[str] = []
    privacy = raw.get("privacy", {})
    forbidden = ("tokensIncluded", "secretsIncluded", "personalFilenamesIncluded", "browsingHistoryIncluded", "fileContentsIncluded")
    if any(privacy.get(key) is not False for key in forbidden):
        failures.append("Guardian report privacy contract is missing or unsafe")
    if raw.get("guardianVersion") != 4:
        failures.append("Guardian aggregate report is not version 4")
    reported_at=parse_time(raw.get("at"));now=datetime.now(timezone.utc)
    age_hours=(now-reported_at).total_seconds()/3600 if reported_at else None
    if reported_at is None:
        failures.append("Guardian report timestamp is missing or invalid")
    elif reported_at > now+timedelta(minutes=10):
        failures.append("Guardian report timestamp is implausibly in the future")
    elif age_hours is not None and age_hours > 14:
        failures.append("Guardian report is stale beyond the fourteen-hour fail-closed window")
    if previous_path is not None and previous_path.is_file():
        previous=parse_time(load(previous_path).get("at"))
        if previous is None:
            failures.append("Previous Guardian timestamp is invalid")
        elif reported_at is not None and reported_at <= previous:
            failures.append("Guardian report replay or non-advancing timestamp detected")
    storage = raw.get("storageInventory", {})
    if storage.get("mutationAuthorized") is not False:
        failures.append("Guardian storage report did not remain fail-closed")
    safe = not failures
    return ({
        "state": raw.get("overall", "UNKNOWN") if safe else "BLOCKED",
        "reported_at": raw.get("at"),
        "age_hours": round(age_hours,2) if age_hours is not None else None,
        "freshness_verified": reported_at is not None and not any("stale" in item or "future" in item or "timestamp" in item or "replay" in item for item in failures),
        "guardian_version": raw.get("guardianVersion"),
        "security": {
            "antivirus_healthy": raw.get("antivirus", {}).get("healthy"),
            "firewall_enabled": raw.get("firewall", {}).get("allEnabled"),
            "smart_screen_enabled": raw.get("smartScreen", {}).get("enabled"),
            "uac_enabled": raw.get("uac", {}).get("enabled"),
            "patches_healthy": raw.get("patches", {}).get("healthy"),
        },
        "storage": {
            "inventory_checked": storage.get("checked"),
            "drives_seen": storage.get("drives"),
            "protected_holds": storage.get("protectedMatches"),
            "retired_name_candidates": storage.get("retiredNameCandidates"),
            "mutation_authorized": False,
        },
        "privacy_contract_verified": safe,
    }, failures)


def ch1_readonly_receipt_summary() -> tuple[dict, list[str]]:
    """Use only the existing gate's aggregate state, never its private inputs or identifiers."""
    try:
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/ch1_owner_receipt_gate.py')], cwd=ROOT,
                                capture_output=True, text=True, timeout=15)
        if len(result.stdout) > 20_000:
            raise ValueError('oversized receipt gate output')
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or result.returncode != 0 or data.get('ok') is not True:
            raise ValueError('receipt gate failed')
        state = data.get('state')
        if state == 'VERIFIED_READ_ONLY_OWNER_CONTROL' and data.get('present') is True and data.get('channel_id_pinned') is True and data.get('readonly_scope_only') is True:
            state = 'VERIFIED_LOCAL_OWNER_ASSERTIONS'
        elif state == 'PENDING_OWNER_RECEIPT' and data.get('present') is False:
            state = 'PENDING_EXTERNAL_EVIDENCE'
        elif state == 'PENDING_INDEPENDENT_CHANNEL_ID_PIN' and data.get('present') is True:
            state = 'PENDING_INDEPENDENT_CHANNEL_ID_PIN'
        else:
            raise ValueError('receipt state inconsistent')
        return ({'state': state, 'scope': 'Read-only owner-provided assertions; not independent authentication, laptop access or publishing authorization.',
                 'private_evidence_in_report': False, 'authorizes_publish': False}, [])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ({'state': 'BLOCKED', 'private_evidence_in_report': False, 'authorizes_publish': False}, ['CH1 read-only receipt gate failed or returned inconsistent state'])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--guardian-status", type=Path, help="Optional local/private aggregate OWNER-GUARDIAN-LATEST.json")
    parser.add_argument("--previous-guardian-status", type=Path, help="Optional previous aggregate used for replay detection")
    args = parser.parse_args()

    gate = subprocess.run([sys.executable, str(ROOT / "scripts/hygiene_gate.py")], cwd=ROOT, capture_output=True, text=True)
    hygiene_path = ROOT / "reports/hygiene-gate.json"
    hygiene = load(hygiene_path) if hygiene_path.is_file() else {"ok": False, "failures": ["hygiene report missing"], "evidence": {}}
    failures = list(hygiene.get("failures", []))
    if gate.returncode != 0 and not failures:
        failures.append("hygiene gate execution failed")

    guardian, guardian_failures = guardian_summary(args.guardian_status,args.previous_guardian_status)
    failures.extend(guardian_failures)
    receipt, receipt_failures = ch1_readonly_receipt_summary()
    failures.extend(receipt_failures)
    if guardian.get('state') == 'BLOCKED_BY_WINDOWS_POLICY':
        guardian['portable_v10_owner_run_verified'] = receipt['state'] == 'VERIFIED_LOCAL_OWNER_ASSERTIONS'
        guardian['portable_v10_evidence_scope'] = 'Owner-asserted read-only receipt gate only; not an independently observed device run.'
    evidence = hygiene.get("evidence", {})
    states = evidence.get("toonbaazi_capability_states", {})
    toonbaazi_ready = bool(evidence.get("toonbaazi_release_ready") and evidence.get("toonbaazi_rights_ready") and evidence.get("toonbaazi_source_retirement_safe"))

    attention: list[str] = []
    if guardian.get("state") == "UNVERIFIED":
        attention.append("owner-laptop Guardian V4 has not supplied current aggregate evidence")
    elif guardian.get("state") == "BLOCKED_BY_WINDOWS_POLICY":
        attention.append("Historical V9 and Guardian attempts remain blocked; do not retry or bypass policy. Check the separate V10 read-only receipt state; do not repeat OAuth solely because private evidence is absent.")
    elif guardian.get("state") not in ("HEALTHY",):
        attention.append("owner-laptop Guardian reports attention or action required")
    if not toonbaazi_ready:
        attention.append("Toonbaazi replacement is not release-ready; originals remain protected")
    if failures:
        overall = "BLOCKED"
    elif attention:
        overall = "ATTENTION"
    else:
        overall = "HEALTHY"

    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall": overall,
        "failures": failures,
        "attention": attention,
        "repository": {
            "hygiene_gate_ok": hygiene.get("ok") is True,
            "continuity_contract_safe": evidence.get("continuity_contract_safe") is True,
            "active_channels": evidence.get("active_channels", []),
            "retired_paths_present": len(evidence.get("retired_paths_present", [])),
            "unknown_packages": len(evidence.get("unknown_zip_packages", [])),
        },
        "laptop": guardian,
        "ch1_readonly_owner_receipt": receipt,
        "toonbaazi": {
            "capability_states": states,
            "release_ready": evidence.get("toonbaazi_release_ready") is True,
            "rights_ready": evidence.get("toonbaazi_rights_ready") is True,
            "source_retirement_authorized": evidence.get("toonbaazi_source_retirement_safe") is True,
        },
        "cloud": {
            "expected_current_packages": load(ROOT / "config/retention-policy.json")["cloud"]["current_packages"],
            "live_connector_verification_in_ci": False,
            "permanent_purge_authorized": False,
        },
        "finance_and_trading": {
            "protected_from_cleanup": True,
            "automatic_trading_configured": False,
            "money_movement_authorized": False,
            "profit_or_loss_prevention_guaranteed": False,
        },
        "privacy": {
            "personal_filenames_in_report": False,
            "credentials_in_report": False,
            "tokens_in_report": False,
            "file_contents_in_report": False,
        },
        "automation_boundaries": {
            "repository_audit_every_six_hours": True,
            "offline_laptop_control_from_ci": False,
            "cloud_or_laptop_mutation_from_this_report": False,
            "human_rights_and_release_approval_bypassed": False,
        },
    }
    REPORT_JSON.parent.mkdir(parents=True, exist_ok=True)
    REPORT_JSON.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    lines = [
        "OWNER CENTRAL STATUS",
        f"Overall: {overall}",
        f"Repository hygiene: {'PASS' if report['repository']['hygiene_gate_ok'] else 'BLOCKED'}",
        f"Laptop Guardian: {guardian.get('state')}",
        f"Toonbaazi release ready: {report['toonbaazi']['release_ready']}",
        "Automatic trading or money movement: DISABLED",
        "Permanent cloud purge: DISABLED",
        "Private filenames, credentials, tokens or file contents included: NO",
    ]
    if attention:
        lines.append("Attention: " + " | ".join(attention))
    if failures:
        lines.append("Failures: " + " | ".join(failures))
    REPORT_TEXT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
