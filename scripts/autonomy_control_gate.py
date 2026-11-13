#!/usr/bin/env python3
"""Verify adopted autonomy controls and evidence-based deferrals fail closed."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/autonomy-control-gate.json"
REQUIRED_ADOPTED = {
    "multi_writer_audit_dag_v2",
    "kill_switch",
    "github_scheduled_audit",
    "bounded_sequential_verification_queue",
    "per_run_compute_budget",
    "single_run_failure_quarantine",
}
REQUIRED_DEFERRED = {
    "content_addressed_memo",
    "three_failure_quarantine",
    "deadman_alert",
    "daily_compute_budget",
    "level_9_self_healing",
}
PROHIBITED_AUTHORIZATIONS = {
    "self-modification",
    "auto-commit",
    "auto-merge",
    "cloud or laptop mutation",
    "external publish",
    "owner approval",
}


def load(root: Path, relative: str) -> dict[str, Any]:
    return json.loads((root / relative).read_text(encoding="utf-8"))


def evaluate(root: Path = ROOT) -> tuple[dict[str, Any], list[str]]:
    engineering = load(root, "config/autonomy-engineering.json")
    queue = load(root, "config/safe-improvement-queue.json")
    ultimate = load(root, "config/ultimate-extreme-god-tier.json")
    workflow = (root / ".github/workflows/control-plane.yml").read_text(encoding="utf-8")
    failures: list[str] = []

    adopted = set(engineering.get("adopted", {}))
    deferred = set(engineering.get("deferred_until_measured_need", {}))
    if adopted != REQUIRED_ADOPTED:
        failures.append("adopted autonomy control set drift")
    if deferred != REQUIRED_DEFERRED:
        failures.append("deferred autonomy control set drift")
    if adopted & deferred:
        failures.append("autonomy control cannot be both adopted and deferred")
    if not all(value is False for value in engineering.get("rejected_claims", {}).values()):
        failures.append("rejected autonomy claim became enabled")

    limits = queue.get("limits", {})
    failure_policy = queue.get("failure_policy", {})
    boundaries = queue.get("boundaries", {})
    queue_controls_ok = (
        limits.get("maximum_total_seconds", 999999) <= 240
        and limits.get("maximum_seconds_per_task", 999999) <= 35
        and limits.get("retries_per_task") == 0
        and failure_policy.get("retry_failed_task") is False
        and failure_policy.get("quarantine_for_remainder_of_run") is True
        and failure_policy.get("continue_independent_tasks") is True
        and failure_policy.get("queue_exit_fails_when_any_task_fails") is True
        and boundaries
        and all(value is False for value in boundaries.values())
    )
    if not queue_controls_ok:
        failures.append("bounded queue evidence does not prove adopted controls")

    schedule = queue.get("schedule")
    schedule_ok = (
        schedule == engineering.get("adopted", {}).get("github_scheduled_audit", {}).get("schedule")
        and schedule == ultimate.get("automation", {}).get("github_audit_schedule")
        and f'cron: "{schedule}"' in workflow
    )
    if not schedule_ok:
        failures.append("scheduled audit evidence drift")

    claimed = set(ultimate.get("automation", {}).get("controls_adopted", []))
    expected_claimed = {
        "bounded_sequential_improvement_queue",
        "per_run_compute_budget",
        "single_run_failure_quarantine",
    }
    if claimed != expected_claimed:
        failures.append("parent adopted queue-control claim drift")

    review = engineering.get("measurement_review", {})
    review_ok = (
        review.get("result") == "KEEP_FIVE_CONTROLS_DEFERRED"
        and set(review.get("does_not_authorize", [])) == PROHIBITED_AUTHORIZATIONS
        and isinstance(review.get("next_review_trigger"), str)
        and bool(review.get("next_review_trigger"))
    )
    if not review_ok:
        failures.append("measurement review or non-authorization boundary drift")

    report = {
        "version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ok": not failures,
        "adopted": sorted(adopted),
        "deferred": sorted(deferred),
        "queue_controls": {
            "maximum_total_seconds": limits.get("maximum_total_seconds"),
            "maximum_seconds_per_task": limits.get("maximum_seconds_per_task"),
            "retries_per_task": limits.get("retries_per_task"),
            "same_run_quarantine": failure_policy.get("quarantine_for_remainder_of_run"),
            "cross_run_quarantine_claimed": False,
        },
        "schedule": schedule,
        "review_result": review.get("result"),
        "failures": failures,
        "boundaries": {
            "self_modification": False,
            "auto_commit_or_merge": False,
            "external_mutation": False,
            "creative_or_final_quality_scored": False,
        },
        "truth": "This gate proves configured backend controls and honest deferrals only. It does not provide durable cross-run quarantine, independent dead-man monitoring, creative judgment, owner approval or external evidence.",
    }
    return report, failures


def main() -> int:
    report, failures = evaluate()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
