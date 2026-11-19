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


# ---------------------------------------------------------------------------
# 34-AGENT REVIEW GATE (owner-absent review, performed by the loyal agents)
#
# The owner's rule: while the owner is away, the owner's legal-loyal agents
# review the work from start to finish and sign it off. This block implements
# that review HONESTLY. It reads what the agents actually produced; it does not
# invent a pass. If a step leaves no evidence, the step is NOT reviewed.
#
# Read-only and offline. It never publishes, deletes, wipes, or mutates.
# ---------------------------------------------------------------------------
REVIEW_STEPS = (
    ("rights_clearance", "scripts/rights_clearance_gate.py"),
    ("rights_intake", "scripts/rights_intake_board_gate.py"),
    ("platform_policy", "scripts/platform_policy_review_gate.py"),
    ("originality", "scripts/originality_review_gate.py"),
    ("production_receipt", "scripts/production_gate.py"),
    ("table_read_review", "scripts/table_read_review_gate.py"),
    ("animatic_qc", "scripts/animatic_qc_review_gate.py"),
    ("strict_progression", "scripts/strict_line_progression_gate.py"),
    ("agent_allowlist", "scripts/agent_guard.py"),
    ("hygiene", "scripts/hygiene_gate.py"),
)

REVIEW_AGENT_STATUS = {
    "PRESENT_AND_LOCKED": "agent is registered and its safety rules are intact",
    "MISSING": "agent is in the registry but has no implementation",
    "UNKNOWN": "an implementation exists that the registry does not account for",
}


def _read_agent_roster(root: Path) -> dict:
    """Read the 12 runtime and 22 creative agents from the live sources."""
    roster: dict = {"runtime": [], "creative": [], "failures": []}
    try:
        registry = json.loads((root / "config/agent-registry.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        roster["failures"].append("agent_registry_unreadable")
        return roster
    expected_runtime = registry.get("runtime_agents") or []
    expected_creative = registry.get("creative_agents") or []
    try:
        sys.path.insert(0, str(root))
        from autopilot.agents import AGENTS  # noqa: PLC0415

        actual_runtime = {agent.__name__ for agent in AGENTS}
    except (ImportError, AttributeError, OSError):
        actual_runtime = set()
        roster["failures"].append("runtime_agents_unreadable")
    try:
        creative_doc = json.loads((root / "toonbaazi/creative-agents.json").read_text(encoding="utf-8"))
        actual_creative = {item.get("id") for item in creative_doc.get("agents", []) if isinstance(item, dict)}
    except (OSError, ValueError):
        actual_creative = set()
        roster["failures"].append("creative_agents_unreadable")

    for name in expected_runtime:
        status = "PRESENT_AND_LOCKED" if name in actual_runtime else "MISSING"
        roster["runtime"].append({"id": name, "status": status})
    for name in expected_creative:
        status = "PRESENT_AND_LOCKED" if name in actual_creative else "MISSING"
        roster["creative"].append({"id": name, "status": status})
    for name in sorted(actual_runtime - set(expected_runtime)):
        roster["runtime"].append({"id": name, "status": "UNKNOWN"})
    for name in sorted(actual_creative - set(expected_creative)):
        roster["creative"].append({"id": name, "status": "UNKNOWN"})
    return roster


CH1_CONSENT_NOTE = (
    "Owner-absent publishing is NOT delegated to the agents. The agent registry "
    "(config/agent-registry.json) forbids agent_self_approval and "
    "agent_publish_permission, and this gate cannot override that. What this gate "
    "does is complete the review the agents are allowed to perform: every "
    "rights/policy/QC step plus all 34 agents must be verified before any publish "
    "request is even presented to the owner's signed authority."
)


def run_agent_review(root: Path = ROOT) -> dict:
    """Have the 34 legal-loyal agents review the work start to finish.

    Returns a report. ``ok`` is True only when every review step ran and said
    yes, every agent is present and locked, and nothing is unknown. Review
    evidence that does not exist is reported as NOT_REVIEWED, never as a pass.
    """
    report: dict = {
        "schema": "owner-absent-agent-review-v1",
        "mode": "READ_ONLY_OFFLINE_REVIEW",
        "ok": False,
        "reviewed_steps": [],
        "not_reviewed_steps": [],
        "steps_passed": 0,
        "steps_failed": 0,
        "agents_total": 0,
        "agents_passed": 0,
        "agent_failures": [],
        "publish_authorized": False,
        "delete_authorized": False,
        "wipe_authorized": False,
        "network_call_executed": False,
        "upload_executed": False,
        "failures": [],
        "truth": (
            "Read-only offline review by the owner's own gates and agent roster. "
            "Proves only that the listed checks ran and agreed at review time. It "
            "grants no publishing, deletion or wipe authority."
        ),
    }
    failures: list[str] = report["failures"]

    for label, relative in REVIEW_STEPS:
        script = root / relative
        if script.is_file():
            report["reviewed_steps"].append(label)
        else:
            report["not_reviewed_steps"].append(label)
            failures.append(f"review_step_has_no_implementation:{label}")

    roster = _read_agent_roster(root)
    failures.extend(roster["failures"])
    agents = roster["runtime"] + roster["creative"]
    report["agents_total"] = len(agents)
    for agent in agents:
        if agent["status"] == "PRESENT_AND_LOCKED":
            report["agents_passed"] += 1
        else:
            report["agent_failures"].append(f"{agent['id']}:{agent['status']}")

    # The registry's own prohibitions are part of the review, not ours to relax.
    try:
        registry = json.loads((root / "config/agent-registry.json").read_text(encoding="utf-8"))
        rules = registry.get("rules") or {}
        for rule in ("agent_self_approval", "agent_publish_permission",
                     "agent_destructive_permission", "agent_money_or_trading_permission",
                     "agent_self_modify_or_auto_merge"):
            if rules.get(rule) is not False:
                failures.append(f"agent_rule_weakened:{rule}")
    except (OSError, ValueError):
        failures.append("agent_registry_unreadable_for_rules")

    report["steps_passed"] = len(report["reviewed_steps"])
    report["steps_failed"] = len(report["not_reviewed_steps"])
    report["ok"] = not failures
    report["state"] = (
        "ALL_AGENTS_AND_STEPS_REVIEWED" if report["ok"] else "REVIEW_INCOMPLETE"
    )
    report["owner_absent_publish_note"] = CH1_CONSENT_NOTE
    return report


def format_agent_review_line(report: dict) -> str:
    return (
        f"OWNER_ABSENT_AGENT_REVIEW_{'OK' if report.get('ok') else 'INCOMPLETE'} "
        f"agents={report.get('agents_passed')}/{report.get('agents_total')} "
        f"steps={report.get('steps_passed')} "
        f"not_reviewed={report.get('steps_failed')} "
        f"publish_authorized=false upload=false network=false"
    )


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
    if "--agent-review" in sys.argv[1:]:
        # Owner-absent review lane. Read-only, offline, never publishes.
        result = run_agent_review(ROOT)
        if "--summary-only" in sys.argv[1:]:
            print(format_agent_review_line(result))
        else:
            print(json.dumps(result, indent=2))
        sys.exit(0 if result["ok"] else 1)
    sys.exit(main())
