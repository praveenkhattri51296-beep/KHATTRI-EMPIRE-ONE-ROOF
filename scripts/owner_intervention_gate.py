#!/usr/bin/env python3
"""Enforce the no-manual-routine-work, approval-only owner boundary."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import _object, _read
from scripts.strict_line_progression_gate import EXPECTED_SEQUENCE

MAX_INPUT_BYTES = 1_000_000
POLICY = ROOT / "config/owner-intervention-budget.json"
BOARD = ROOT / "config/ultimate-master-workboard.json"
# This gate reads policy only; its configured line count is not runtime proof.
REPORT_SCOPE = {
    'measurement_scope': 'policy_configuration_only',
    'runtime_automation_state': 'NOT_CHECKED',
    'live_operation_verified': False,
}


def main():
    try:
        # Reuse strict admission: duplicate rules and nonfinite numeric
        # extension values must never be hidden by last-member-wins parsing.
        policy = _object(_read(POLICY, MAX_INPUT_BYTES)[0])
        board = _object(_read(BOARD, MAX_INPUT_BYTES)[0])
        if not isinstance(policy, dict) or not isinstance(board, dict):
            raise ValueError('invalid policy objects')
        classes = policy.get('approval_classes')
        lines = policy.get('lines')
        work_lines = board.get('work_lines')
        forbidden = policy.get('forbidden_owner_requests')
        if (not isinstance(classes, dict)
                or any(not isinstance(row, dict) for row in classes.values())
                or not isinstance(lines, list) or any(not isinstance(row, dict) for row in lines)
                or not isinstance(work_lines, list)
                or any(not isinstance(row, dict) for row in work_lines)
                or not isinstance(forbidden, list)
                or any(not isinstance(item, str) for item in forbidden)):
            raise ValueError('invalid policy structure')
        for line in lines:
            interventions = line.get('owner_intervention')
            if (not isinstance(interventions, list)
                    or any(not isinstance(item, str) for item in interventions)
                    or len(interventions) != len(set(interventions))):
                raise ValueError('invalid intervention references')
    except (OSError, ValueError, TypeError, RecursionError):
        print(json.dumps({**REPORT_SCOPE, 'ok': False, 'project': 'ULTIMATE EXTREME GOD-TIER',
                          'failures': ['owner intervention policy or workboard missing or malformed']},
                         ensure_ascii=False, indent=2))
        return 1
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
    decisions = policy.get('decision_handling')
    if (not isinstance(decisions, dict)
            or decisions.get('routine_popups_allowed') is not False
            or decisions.get('unchanged_hold_prompts_allowed') is not False
            or decisions.get('reuse_decisions_across_sessions') is not True):
        failures.append('exact-scope decision reuse or no-repeat/no-popup policy drift')
    required_classes = {'oauth_consent', 'device_presence', 'rights_or_legal_evidence',
                        'irreversible_or_external_impact', 'human_creative_judgment'}
    if not isinstance(classes, dict) or not required_classes.issubset(classes):
        failures.append('owner-reserved approval class coverage shrank')
    if (not isinstance(classes, dict) or not classes
            or any(not isinstance(row, dict) or row.get('approval_only') is not True
                   for row in classes.values())):
        failures.append("approval class is not approval-only")
    if len(lines) != len(work_lines):
        failures.append("owner intervention line coverage mismatch")
    if ([row.get('name') for row in lines] != EXPECTED_SEQUENCE
            or [row.get('name') for row in work_lines] != EXPECTED_SEQUENCE):
        failures.append('parent work-line sequence drift')
    if (any(type(row.get('order')) is not int for row in lines)
            or [row.get("order") for row in lines] != list(range(1, len(lines) + 1))):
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
    required_forbidden = {"password", "passphrase", "recovery_key", "oauth_token", "manual_test_execution", "manual_report_generation", "repeated_status_confirmation"}
    if not required_forbidden.issubset(forbidden):
        failures.append("forbidden owner-request coverage shrank")
    if not work_lines or work_lines[-1].get("name") != "CH2 Toonbaazi — Pending Last":
        failures.append("CH2 is not last")
    if any(row.get("process_completion") != 100 for row in work_lines[:-1]):
        failures.append("pre-CH2 process completion drift")

    report = {
        **REPORT_SCOPE,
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
