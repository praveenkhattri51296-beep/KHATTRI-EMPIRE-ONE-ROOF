#!/usr/bin/env python3
"""Meta-audit the scheduled workflow and bounded verifier queue."""
import hashlib
import json
import re
import sys
from pathlib import Path
try:
    from scripts.safe_improvement_runner import QUEUE_CONFIG_SHA256, unique_object
    from scripts.owner_doctor import status_attestation_safely_gated
except ModuleNotFoundError:
    from safe_improvement_runner import QUEUE_CONFIG_SHA256, unique_object
    from owner_doctor import status_attestation_safely_gated

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "config/control-plane-coverage-contract.json"


def workflow_timeouts_valid(workflow: str, maximum_minutes: int) -> bool:
    """Each independent job needs exactly one explicit bounded timeout."""
    parts = re.split(r'(?m)^  (audit|scoped_pr|scoped_final|target_guard|scoped_main):[ \t]*$', workflow)
    names = ['audit', 'scoped_pr', 'scoped_final', 'target_guard', 'scoped_main']
    if (len(parts) != 11 or parts[1::2] != names
            or type(maximum_minutes) is not int or maximum_minutes <= 0):
        return False
    expected = str(maximum_minutes)
    all_timeouts = re.findall(r'(?m)^[ \t]*timeout-minutes:[ \t]*(\d+)[ \t]*$', workflow)
    return (all_timeouts == [expected] * len(names)
            and all(re.findall(r'(?m)^    timeout-minutes:[ \t]*(\d+)[ \t]*$', job) == [expected]
                    for job in parts[2::2]))


def main():
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    workflow_path = ROOT / contract["workflow"]["path"]
    queue_path = ROOT / contract["queue"]["path"]
    workflow = workflow_path.read_text(encoding="utf-8")
    try:
        if queue_path.is_symlink() or not queue_path.is_file():
            raise ValueError("unsafe queue contract")
        queue_bytes = queue_path.read_bytes()
        queue = json.loads(queue_bytes, object_pairs_hook=unique_object)
        if hashlib.sha256(queue_bytes).hexdigest() != QUEUE_CONFIG_SHA256 or not isinstance(queue, dict):
            raise ValueError("queue contract differs from reviewed pin")
    except (OSError, ValueError):
        print(json.dumps({"ok": False, "failures": ["queue contract is missing, invalid, ambiguous, unsafe or differs from reviewed pin"]}, indent=2))
        return 1
    failures = []

    workflow_rules = contract["workflow"]
    if f'- cron: "{workflow_rules["required_schedule"]}"' not in workflow:
        failures.append("scheduled cadence drift")
    if "permissions:\n  contents: read" not in workflow:
        failures.append("workflow contents permission is not read-only")
    if not workflow_timeouts_valid(workflow, workflow_rules["maximum_timeout_minutes"]):
        failures.append("workflow timeout drift")
    if 'PYTHONDONTWRITEBYTECODE: "1"' not in workflow:
        failures.append("Python bytecode prevention missing")
    if "CONTROL_PLANE_STOP" not in workflow or "test ! -f STOP" not in workflow:
        failures.append("kill switch wiring missing")
    for step in workflow_rules["required_direct_steps"]:
        if f"- name: {step}" not in workflow:
            failures.append("required direct workflow step missing: " + step)
    attestation_wiring = status_attestation_safely_gated(workflow)
    if (workflow_rules.get("status_artifact_upload_allowed") is not False
            or workflow_rules.get("same_step_summary_readback_required") is not True
            or not attestation_wiring):
        failures.append("no-upload same-step attestation wiring drift")
    uses = re.findall(r"\buses:\s*([^\s]+)", workflow)
    if not uses or any(re.fullmatch(r"[^@]+@[0-9a-f]{40}", item) is None for item in uses):
        failures.append("GitHub Action is not pinned to an exact 40-character SHA")

    queue_rules = contract["queue"]
    tasks = queue.get("tasks", [])
    if len(tasks) < queue_rules["minimum_tasks"]:
        failures.append("bounded queue task coverage shrank")
    if queue.get("limits", {}).get("maximum_tasks_per_run") != len(tasks):
        failures.append("maximum task limit does not equal configured coverage")
    if queue.get("limits", {}).get("retries_per_task") != queue_rules["retries"]:
        failures.append("queue retry policy drift")
    if [row.get("order") for row in tasks] != list(range(1, len(tasks) + 1)):
        failures.append("queue order is not contiguous")
    ids = [row.get("id") for row in tasks]
    if len(ids) != len(set(ids)):
        failures.append("duplicate queue task ID")
    for required in queue_rules["required_task_ids"]:
        if required not in ids:
            failures.append("required queue task missing: " + required)

    forbidden = tuple(value.casefold() for value in contract["forbidden_command_fragments"])
    allowed = set(queue_rules["allowed_interpreters"])
    for task in tasks:
        command = task.get("command")
        task_id = str(task.get("id"))
        if not isinstance(command, list) or len(command) < 2 or command[0] not in allowed:
            failures.append("task command is outside interpreter allowlist: " + task_id)
            continue
        target = ROOT / command[1]
        if target.suffix != ".py" or not target.is_file() or ROOT not in target.resolve().parents:
            failures.append("task target is missing or outside repository: " + task_id)
        rendered = " ".join(str(value) for value in command).casefold()
        if any(fragment in rendered for fragment in forbidden):
            failures.append("forbidden command capability in task: " + task_id)

    boundaries = contract.get("boundaries", {})
    if not boundaries or any(value is not False for value in boundaries.values()):
        failures.append("meta-gate boundary drift")

    report = {
        "ok": not failures,
        "workflow_schedule": workflow_rules["required_schedule"],
        "workflow_action_pins": len(uses),
        "status_attestation_wiring_verified": attestation_wiring,
        "queue_tasks_verified": len(tasks),
        "queue_retries": queue.get("limits", {}).get("retries_per_task"),
        "required_task_coverage": len(queue_rules["required_task_ids"]),
        "failures": failures,
        "truth": contract.get("truth"),
    }
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
