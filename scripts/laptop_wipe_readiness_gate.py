#!/usr/bin/env python3
"""Evaluate wipe prerequisites without implementing any wipe operation."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/laptop-wipe-readiness-contract.json"


def main():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    evidence_path = ROOT / contract["evidence_path"]
    failures = []
    boundaries = contract.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("wipe boundary enabled")
    if contract.get("mode") != "READINESS_ONLY_NO_WIPE_CAPABILITY":
        failures.append("gate mode drift")
    if contract.get("required_drives") != ["C:", "E:", "F:", "G:"]:
        failures.append("required drive coverage drift")
    backup = contract.get("backup_policy", {})
    if backup.get("minimum_independent_copies") != 2 or backup.get("same_physical_disk_does_not_count_as_independent") is not True:
        failures.append("independent backup policy drift")
    if backup.get("plaintext_cloud_backup_allowed") is not False or backup.get("passphrase_in_receipt_allowed") is not False:
        failures.append("secret-safe backup boundary drift")
    restore = contract.get("restore_policy", {})
    if any(value is not True for value in restore.values()):
        failures.append("restore policy is not fully fail-closed")
    approval = contract.get("owner_approval_policy", {})
    if any(value is not True for value in approval.values()):
        failures.append("exact owner approval policy drift")

    evidence = None
    passed = []
    missing = list(contract.get("required_evidence", []))
    if evidence_path.is_file():
        try:
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            failures.append("wipe evidence is invalid JSON")
        if isinstance(evidence, dict):
            items = evidence.get("evidence", {})
            if not isinstance(items, dict):
                failures.append("wipe evidence map is invalid")
            else:
                passed = [name for name in contract["required_evidence"] if items.get(name, {}).get("verified") is True]
                missing = [name for name in contract["required_evidence"] if name not in passed]
            if evidence.get("trading_finance_touched") is not False:
                failures.append("trading/finance exclusion is not proven")
            if evidence.get("raw_personal_data_uploaded_to_arena") is not False:
                failures.append("raw personal data boundary is not proven")
            if evidence.get("disk_map_unchanged") is not True:
                failures.append("exact physical disk map is missing or changed")

    ready = not failures and not missing and evidence is not None
    report = {
        "ok": not failures,
        "project": "ULTIMATE EXTREME GOD-TIER",
        "state": "READY_FOR_SEPARATE_EXACT_OWNER_APPROVAL" if ready else "BLOCKED_EVIDENCE_INCOMPLETE",
        "wipe_capability_present": False,
        "wipe_authorized": False,
        "evidence_present": evidence is not None,
        "requirements_verified": len(passed),
        "requirements_total": len(contract.get("required_evidence", [])),
        "missing": missing,
        "trading_finance_excluded": True if evidence is None else evidence.get("trading_finance_touched") is False,
        "failures": failures,
        "truth": contract.get("truth")
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
