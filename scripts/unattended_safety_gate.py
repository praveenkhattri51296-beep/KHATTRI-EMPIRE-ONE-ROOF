#!/usr/bin/env python3
"""Fail closed if scheduled automation gains unattended mutation capability."""
import json
import re
import sys
from pathlib import Path
try:
    from scripts import ci_artifact_secret_gate, owner_doctor
except ModuleNotFoundError:
    import ci_artifact_secret_gate
    import owner_doctor

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "config/unattended-safety-contract.json"


def main():
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    workflow = (ROOT / contract["workflow"]).read_text(encoding="utf-8")
    required = contract["required"]
    failures = []
    folded = workflow.casefold()

    exact_requirements = [
        ("permissions:\n  " + required["repository_permission"], "repository permission is not read-only"),
        ("persist-credentials: false", "checkout credentials persist"),
        ("cancel-in-progress: false", "overlapping run policy drift"),
        ("runs-on: " + required["hosted_runner"], "hosted runner drift"),
        ("timeout-minutes: " + str(required["maximum_timeout_minutes"]), "timeout boundary drift"),
    ]
    for fragment, message in exact_requirements:
        if fragment not in workflow:
            failures.append(message)

    try:
        ci_artifact_secret_gate.validate_artifact_policy(ROOT)
    except (OSError, ValueError, TypeError):
        failures.append("no-upload and future retention/size policy drift")
    attestation_wiring = owner_doctor.status_attestation_safely_gated(workflow)
    if not attestation_wiring:
        failures.append("no-upload attestation wiring drift")
    for fragment in contract["forbidden_workflow_fragments"]:
        if fragment.casefold() in folded:
            failures.append("forbidden workflow capability: " + fragment)
    if required["deployment_environment_allowed"] is False and re.search(r"^\s*environment\s*:", workflow, re.MULTILINE):
        failures.append("deployment environment configured")
    if required["secret_expressions_allowed"] is False and "${{ secrets." in folded:
        failures.append("secret expression configured")

    boundaries = contract.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("unattended boundary drift")
    uses = re.findall(r"\buses:\s*([^\s]+)", workflow)
    if any(re.fullmatch(r"[^@]+@[0-9a-f]{40}", item) is None for item in uses):
        failures.append("unattended action is not exact-SHA pinned")

    report = {
        "ok": not failures,
        "project": "ULTIMATE EXTREME GOD-TIER",
        "mode": "UNATTENDED_READ_ONLY_VERIFICATION",
        "repository_write_authority": False,
        "secrets_available": False,
        "laptop_access": False,
        "external_publish_or_delete": False,
        "action_pins_verified": len(uses),
        "status_attestation_wiring_verified": attestation_wiring,
        "artifact_upload_enabled": required.get("artifact_upload_enabled"),
        "artifact_status": required.get("artifact_status"),
        "quota_resolution": "NOT_VERIFIED",
        "artifact_retention_days": None,
        "future_maximum_artifact_retention_days": required.get("future_maximum_artifact_retention_days"),
        "future_maximum_artifact_total_bytes": required.get("future_maximum_artifact_total_bytes"),
        "failures": failures,
        "truth": contract["truth"]
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
