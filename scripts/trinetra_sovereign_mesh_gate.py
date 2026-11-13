#!/usr/bin/env python3
"""Verify the future TRINETRA architecture remains non-deployed and fail-closed."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/trinetra-sovereign-mesh-contract.json"
PROGRESSION = ROOT / "config/strict-line-progression.json"
WIPE = ROOT / "config/laptop-wipe-readiness-contract.json"


def main():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    progression = json.loads(PROGRESSION.read_text(encoding="utf-8"))
    wipe = json.loads(WIPE.read_text(encoding="utf-8"))
    failures = []
    if contract.get("state") != "DESIGNED_NOT_DEPLOYED":
        failures.append("TRINETRA deployment state was inflated")
    prerequisites = contract.get("activation_prerequisites", {})
    if not prerequisites or any(value is not False for value in prerequisites.values()):
        failures.append("activation prerequisite was self-attested")
    boundaries = contract.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("TRINETRA live capability enabled")
    roots = contract.get("trust_roots", {})
    if set(roots) != {"eye_1_phone", "eye_2_laptop", "eye_3_recovery"}:
        failures.append("three independent trust roots drift")
    if roots.get("eye_1_phone", {}).get("exports_private_key") is not False or roots.get("eye_2_laptop", {}).get("exports_private_key") is not False:
        failures.append("device private-key export enabled")
    envelope = contract.get("command_envelope", {})
    required_true = {"exact_action", "exact_target", "one_time_nonce", "short_expiry", "device_binding", "scope_binding", "rollback_or_hold_state", "replay_rejected"}
    if any(envelope.get(key) is not True for key in required_true) or envelope.get("dangerous_offline_queueing") is not False:
        failures.append("signed command envelope drift")
    forbidden = " ".join(contract.get("forbidden", [])).casefold()
    for phrase in ("password or passphrase in chat", "drive command mailbox", "arbitrary remote shell", "remote windows unlock", "remote-only wipe", "trading or finance access"):
        if phrase not in forbidden:
            failures.append("forbidden capability coverage shrank: " + phrase)
    backup = contract.get("backup_standard", {})
    if backup.get("formula") != "3-2-1-1-0" or any(value is not True for key, value in backup.items() if key != "formula"):
        failures.append("3-2-1-1-0 backup standard drift")
    if progression.get("active_line") != 1 or progression.get("downstream_execution_paused") is not True:
        failures.append("future architecture skipped strict CH1 progression")
    if wipe.get("boundaries", {}).get("wipe_authorized_now") is not False or wipe.get("boundaries", {}).get("contains_wipe_command") is not False:
        failures.append("future architecture gained wipe authority")

    report = {
        "ok": not failures,
        "project": "ULTIMATE EXTREME GOD-TIER",
        "system": "TRINETRA SOVEREIGN MESH · VAJRA MODE",
        "state": contract.get("state"),
        "trust_roots": len(roots),
        "backup_standard": backup.get("formula"),
        "active_project_line": progression.get("active_line"),
        "remote_access_live": boundaries.get("remote_access_live"),
        "wipe_capability": boundaries.get("wipe_capability"),
        "failures": failures,
        "truth": contract.get("truth")
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
