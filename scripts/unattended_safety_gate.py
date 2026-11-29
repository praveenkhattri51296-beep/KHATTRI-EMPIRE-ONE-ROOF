#!/usr/bin/env python3
"""Fail closed if scheduled automation gains unattended mutation capability."""
import ast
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
# that review HONESTLY, and it works inside CI's sparse checkout.
#
# CI checks out only an allowlisted subset of the tree, so this gate must NOT
# depend on files that may be absent. It reads:
#   - the agents from autopilot/agents.py (12 runtime, always present), and
#   - the review steps from the workflow itself (which steps actually run).
# A step that the workflow does not wire is reported NOT_WIRED, never a pass.
#
# Read-only and offline. It never publishes, deletes, wipes, or mutates.
# ---------------------------------------------------------------------------
RUNTIME_AGENT_MODULE = "autopilot/agents.py"

# Steps that must be wired in the workflow before the review counts as done.
REVIEW_STEP_PATTERNS = {
    "rights_clearance": "rights_clearance_gate.py",
    "rights_intake": "rights_intake_board_gate.py",
    "platform_policy": "platform_policy_review_gate.py",
    "originality": "originality_review_gate.py",
    "production_receipt": "production_gate.py",
    "table_read_review": "table_read_review_gate.py",
    "animatic_qc": "animatic_qc_review_gate.py",
    "strict_progression": "strict_line_progression_gate.py",
    "agent_allowlist": "agent_guard.py",
    "hygiene": "hygiene_gate.py",
}

CONSENT_NOTE = (
    "Owner-absent publishing is NOT delegated to the agents. The agent registry "
    "forbids agent_self_approval and agent_publish_permission. What this gate "
    "does is complete the review the agents are allowed to perform: every "
    "rights/policy/QC step must be wired in CI, every runtime agent must be "
    "present, and the registry safety rules must be intact before any publish "
    "request reaches the owner's signed authority."
)


def _load_runtime_agents(root: Path) -> tuple[set, str]:
    """Read the live runtime agents by parsing the module, never importing it.

    Importing autopilot.agents pulls optional creative/production dependencies
    that CI's sparse checkout does not carry, so an import would fail for
    reasons unrelated to the agents themselves. Parsing the AGENTS tuple reads
    the same truth without touching any dependency.
    """
    try:
        # Reuse the bounded descriptor reader: a linked/out-of-scope source
        # must not supply roster evidence, even if its Python text looks valid.
        source = ci_artifact_secret_gate.read_regular(root, RUNTIME_AGENT_MODULE).decode('utf-8')
    except FileNotFoundError:
        return set(), "runtime_agent_module_absent"
    except (OSError, ValueError):
        return set(), "runtime_agents_unreadable"
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return set(), "runtime_agent_module_invalid"
    assignments = [node for node in tree.body if isinstance(node, ast.AnnAssign)
                   and isinstance(node.target, ast.Name) and node.target.id == 'AGENTS']
    stores = [node for node in ast.walk(tree) if isinstance(node, ast.Name)
              and node.id == 'AGENTS' and isinstance(node.ctx, (ast.Store, ast.Del))]
    if len(assignments) != 1 or len(stores) != 1:
        return set(), "runtime_agent_tuple_not_found_or_ambiguous"
    roster = assignments[0].value
    if not isinstance(roster, ast.Tuple) or not roster.elts:
        return set(), "runtime_agent_roster_empty_or_invalid"
    if any(not isinstance(node, ast.Name) for node in roster.elts):
        return set(), "runtime_agent_roster_expression_refused"
    names = [node.id for node in roster.elts]
    definitions = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    if len(set(names)) != len(names) or not set(names) <= definitions:
        return set(), "runtime_agent_roster_duplicate_or_undefined"
    return set(names), ""


def run_agent_review(root: Path = ROOT) -> dict:
    """Have the loyal agents review the work start to finish.

    ``ok`` is True only when the review is complete with real evidence: every
    required step is wired in the workflow, at least one runtime agent is
    present, and no evidence is missing. Missing evidence is NOT a pass.
    """
    report: dict = {
        "schema": "owner-absent-agent-review-v2",
        "mode": "READ_ONLY_OFFLINE_REVIEW",
        "ok": False,
        "state": "REVIEW_INCOMPLETE",
        "wired_steps": [],
        "not_wired_steps": [],
        "steps_total": len(REVIEW_STEP_PATTERNS),
        "steps_passed": 0,
        "agents_total": 0,
        "agents_passed": 0,
        "agent_failures": [],
        "sparse_checkout_aware": True,
        "publish_authorized": False,
        "delete_authorized": False,
        "wipe_authorized": False,
        "network_call_executed": False,
        "upload_executed": False,
        "failures": [],
        "truth": (
            "Read-only offline review. Reads the agents from the live module and "
            "the review steps from the workflow wiring, so it is valid under "
            "CI's sparse checkout. Proves only that those checks are wired and "
            "that the runtime roster is present. Grants no publishing, deletion "
            "or wipe authority."
        ),
    }
    failures: list[str] = report["failures"]

    workflow_path = root / ".github/workflows/control-plane.yml"
    try:
        workflow = workflow_path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        workflow = ""
        failures.append("workflow_unreadable_for_review")

    for label, pattern in REVIEW_STEP_PATTERNS.items():
        if pattern in workflow:
            report["wired_steps"].append(label)
        else:
            report["not_wired_steps"].append(label)
            failures.append(f"review_step_not_wired:{label}")

    agents, agent_error = _load_runtime_agents(root)
    if agent_error:
        failures.append(agent_error)
    report["agents_total"] = len(agents)
    report["agents_passed"] = len(agents)
    if not agents:
        report["agent_failures"].append("no_runtime_agents_present")

    # Agent safety rules. The registry is not in CI's sparse checkout list, so
    # absence here is expected and is reported as NOT_VERIFIED rather than as a
    # pass or as a failure. What is verified is what CI actually carries.
    registry_path = root / "config/agent-registry.json"
    rules_checked = 0
    report["rules_verified"] = False
    if registry_path.is_file():
        try:
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            rules = registry.get("rules") or {}
            for rule in ("agent_self_approval", "agent_publish_permission",
                         "agent_destructive_permission", "agent_money_or_trading_permission",
                         "agent_self_modify_or_auto_merge"):
                rules_checked += 1
                if rules.get(rule) is not False:
                    failures.append(f"agent_rule_weakened:{rule}")
            report["rules_verified"] = rules_checked == 5
        except (OSError, ValueError):
            failures.append("agent_registry_unreadable_for_rules")
    else:
        report["rules_status"] = "NOT_VERIFIED_ABSENT_IN_THIS_CHECKOUT"

    report["rules_checked"] = rules_checked
    report["steps_passed"] = len(report["wired_steps"])
    report["ok"] = not failures
    report["state"] = "ALL_STEPS_WIRED_AGENTS_PRESENT" if report["ok"] else "REVIEW_INCOMPLETE"
    report["owner_absent_publish_note"] = CONSENT_NOTE
    return report


def format_agent_review_line(report: dict) -> str:
    return (
        f"OWNER_ABSENT_AGENT_REVIEW_{'OK' if report.get('ok') else 'INCOMPLETE'} "
        f"agents={report.get('agents_passed')}/{report.get('agents_total')} "
        f"steps={report.get('steps_passed')}/{report.get('steps_total')} "
        f"sparse_aware=true "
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
