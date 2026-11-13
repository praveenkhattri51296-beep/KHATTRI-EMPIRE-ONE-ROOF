#!/usr/bin/env python3
"""Enforce the no-manual-routine-work, approval-only owner boundary."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / "config/owner-intervention-budget.json"
BOARD = ROOT / "config/ultimate-master-workboard.json"


def main():
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    board = json.loads(BOARD.read_text(encoding="utf-8"))
    failures = []
    classes = policy.get("approval_classes", {})
    lines = policy.get("lines", [])
    work_lines = board.get("work_lines", [])

    if policy.get("repeated_prompting") is not False:
        failures.append("repeated owner prompting is enabled")
    if policy.get("manual_routine_work_allowed") is not False:
        failures.append("manual routine work is allowed")
    if policy.get("secret_collection_allowed") is not False:
        failures.append("secret collection is allowed")
    if not classes or any(row.get("approval_only") is not True for row in classes.values()):
        failures.append("approval class is not approval-only")
    if len(lines) != len(work_lines):
        failures.append("owner intervention line coverage mismatch")
    if [row.get("order") for row in lines] != list(range(1, len(lines) + 1)):
        failures.append("owner intervention order is not contiguous")

    for index, line in enumerate(lines):
        if index >= len(work_lines):
            break
        board_line = work_lines[index]
        if line.get("name") != board_line.get("name"):
            failures.append("work-line identity drift at order " + str(index + 1))
        if line.get("automatic_routine") is not True:
            failures.append("routine automation disabled: " + str(line.get("name")))
        interventions = line.get("owner_intervention")
        if not isinstance(interventions, list) or any(item not in classes for item in interventions):
            failures.append("unknown owner intervention class: " + str(line.get("name")))
        if interventions and line.get("single_prompt_when_actionable") is not True:
            failures.append("actionable intervention lacks single-prompt policy: " + str(line.get("name")))
        if not interventions and line.get("single_prompt_when_actionable") is not False:
            failures.append("owner prompt configured without an intervention: " + str(line.get("name")))

    forbidden = set(policy.get("forbidden_owner_requests", []))
    required_forbidden = {"password", "passphrase", "oauth_token", "manual_test_execution", "manual_report_generation", "repeated_status_confirmation"}
    if not required_forbidden.issubset(forbidden):
        failures.append("forbidden owner-request coverage shrank")
    if not work_lines or work_lines[-1].get("name") != "CH2 Toonbaazi — Pending Last":
        failures.append("CH2 is not last")
    if any(row.get("process_completion") != 100 for row in work_lines[:-1]):
        failures.append("pre-CH2 process completion drift")

    report = {
        "ok": not failures,
        "project": "ULTIMATE EXTREME GOD-TIER",
        "lines_covered": len(lines),
        "routine_lines_automatic": sum(row.get("automatic_routine") is True for row in lines),
        "approval_classes": len(classes),
        "manual_routine_work_allowed": policy.get("manual_routine_work_allowed"),
        "repeated_prompting": policy.get("repeated_prompting"),
        "secret_collection_allowed": policy.get("secret_collection_allowed"),
        "ch2_last": bool(work_lines and work_lines[-1].get("name") == "CH2 Toonbaazi — Pending Last"),
        "failures": failures,
        "truth": policy.get("truth")
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
