#!/usr/bin/env python3
"""Build a sanitized, read-only six-pillar GitHub Actions run report.

The report records job outcomes, this workflow's scheduled-run history, and
allowlisted CH1 workflow-run metadata. GitHub API access is GET-only with the
workflow's scoped Actions-read token. It never reads platform/channel secrets,
workflow source, logs or artifacts; dispatches workflows; publishes; or retries
publishers. Run-history metadata is not a live-host or 24/7 heartbeat.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ch1_workflow_status import (
    fetch_ch1_workflow_statuses,
    sanitize_ch1_workflow_statuses,
)
from scripts.one_roof_safe_paths import safe_report_output_path

REPORT_SCHEMA = "KHATTRI_PILLAR_CONTROL_PLANE_RUN_REPORT_V2"
HEARTBEAT_SCHEMA = "KHATTRI_CONTROL_PLANE_HEARTBEAT_V1"
WORKFLOW_FILE = "non-ch1-channel-kit-operations.yml"
MAX_HEARTBEAT_AGE_HOURS = 18
MAX_HEARTBEAT_AGE_DRIFT_SECONDS = 60
MAX_RUN_METADATA_AGE_SECONDS = 10 * 365 * 24 * 3600
MAX_API_RESPONSE_BYTES = 1_000_000
MAX_NEEDS_BYTES = 128_000

JOB_TO_PILLAR = (
    ("ch1_status", "CH1"),
    ("ch2_preflight", "CH2"),
    ("facebook_preflight", "FACEBOOK"),
    ("instagram_preflight", "INSTAGRAM"),
    ("ch3_preflight", "CH3"),
    ("trading_lock", "TRADING"),
)
ALLOWED_JOB_RESULTS = frozenset({"success", "failure", "cancelled", "skipped"})
ALLOWED_PILLAR_STATES = {
    "CH1": frozenset({"OWNER_PROTECTED_STATUS_ONLY", "UNKNOWN"}),
    "CH2": frozenset({"BLOCKED", "GATES_READY_PUBLISH_NOT_RUN", "UNKNOWN"}),
    "FACEBOOK": frozenset({
        "BLOCKED_NO_VERIFIED_CH2_RELEASE", "BLOCKED_FACEBOOK_PRODUCTION_NOT_READY",
        "BLOCKED_PUBLISHER_IMPLEMENTATION_MISSING", "BLOCKED_PUBLISHER_BINDING_OR_AUTHORIZATION",
        "BLOCKED_RUNTIME_NOT_ATTESTED", "GATES_READY_PUBLISH_NOT_RUN", "UNKNOWN",
    }),
    "INSTAGRAM": frozenset({
        "BLOCKED_INDEPENDENT_CONTENT_NOT_READY", "BLOCKED_PUBLISHER_IMPLEMENTATION_MISSING",
        "BLOCKED_PUBLISHER_BINDING_OR_AUTHORIZATION", "BLOCKED_RUNTIME_NOT_ATTESTED",
        "GATES_READY_PUBLISH_NOT_RUN", "UNKNOWN",
    }),
    "CH3": frozenset({
        "BLOCKED_NO_LIVE_RESEARCH_FEED", "BLOCKED_INDEPENDENT_FACT_CHECK",
        "BLOCKED_CH3_PREREQUISITES", "BLOCKED_PUBLISHER_IMPLEMENTATION_MISSING",
        "BLOCKED_PUBLISHER_BINDING_OR_AUTHORIZATION", "BLOCKED_RUNTIME_NOT_ATTESTED",
        "GATES_READY_PUBLISH_NOT_RUN", "UNKNOWN",
    }),
    "TRADING": frozenset({"LOCKED_FINANCE_NO_AGENT_ACCESS", "UNKNOWN"}),
}
ALLOWED_AUDIT_STATES = frozenset({"READY", "TARGET_NOT_OPERATIONAL", "AUDIT_INVALID", "UNKNOWN"})
RUN_STATUSES = frozenset({"queued", "in_progress", "waiting", "requested", "pending", "completed"})
RUN_CONCLUSIONS = frozenset({
    "success", "failure", "cancelled", "timed_out", "action_required", "neutral", "skipped",
    "startup_failure", "stale",
})
REPOSITORY_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")
BRANCH_RE = re.compile(r"[^\x00-\x1f\x7f]{1,255}\Z")
SHA_RE = re.compile(r"[a-f0-9]{40}\Z")
RUN_ID_RE = re.compile(r"[1-9][0-9]{0,23}\Z")
UTC_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)\Z")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):  # noqa: D401 - stdlib override
        return None


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not UTC_RE.fullmatch(value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        return None
    return parsed.astimezone(timezone.utc)


def _now_utc(value: Any) -> datetime | None:
    if value is None:
        return datetime.now(timezone.utc)
    if not isinstance(value, datetime):
        return None
    try:
        if value.tzinfo is None or value.utcoffset() != timedelta(0):
            return None
        return value.astimezone(timezone.utc)
    except (OverflowError, TypeError, ValueError):
        return None


def _unknown_heartbeat(reason: str = "unavailable") -> dict[str, Any]:
    # `reason` is deliberately a fixed internal enum; never echo API responses,
    # exception text, or tokens into an artifact or Telegram message.
    if not isinstance(reason, str) or reason not in {"unavailable", "invalid_response", "no_token", "no_prior_run"}:
        reason = "unavailable"
    return {
        "schema": HEARTBEAT_SCHEMA,
        "state": "UNKNOWN" if reason != "no_prior_run" else "NO_PRIOR_SCHEDULED_RUN",
        "reason": reason,
        "last_scheduled_run": None,
        "max_age_hours": MAX_HEARTBEAT_AGE_HOURS,
        "schedule_best_effort": True,
        "live_host_heartbeat_attested": False,
    }


def select_latest_scheduled_run(
    payload: Any,
    *,
    branch: str,
    current_run_id: str,
    now: datetime | None = None,
    max_age_hours: int = MAX_HEARTBEAT_AGE_HOURS,
) -> dict[str, Any]:
    """Classify the latest completed scheduled run without trusting raw text."""
    current = _now_utc(now)
    if current is None:
        return _unknown_heartbeat("invalid_response")
    if not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
        return _unknown_heartbeat("invalid_response")
    if not isinstance(branch, str) or not BRANCH_RE.fullmatch(branch):
        return _unknown_heartbeat("invalid_response")
    if type(max_age_hours) is not int or not 1 <= max_age_hours <= 168:
        return _unknown_heartbeat("invalid_response")

    candidates: list[tuple[datetime, int, dict[str, Any]]] = []
    invalid_completed_history = False
    for row in payload["workflow_runs"][:100]:
        if not isinstance(row, dict):
            invalid_completed_history = True
            continue
        if row.get("event") != "schedule":
            continue
        row_branch = row.get("head_branch")
        if not isinstance(row_branch, str):
            invalid_completed_history = True
            continue
        if row_branch != branch:
            continue
        status = row.get("status")
        if not isinstance(status, str) or status not in RUN_STATUSES:
            invalid_completed_history = True
            continue
        if status != "completed":
            continue
        run_id = row.get("id")
        if type(run_id) is int and run_id > 0 and str(run_id) == current_run_id:
            continue
        run_id_text = str(run_id) if type(run_id) is int and run_id > 0 else ""
        conclusion = row.get("conclusion")
        created_at = _parse_utc(row.get("created_at"))
        completed_at = _parse_utc(row.get("updated_at"))
        if (
            not run_id_text
            or not isinstance(conclusion, str)
            or conclusion not in RUN_CONCLUSIONS
            or created_at is None
            or completed_at is None
            or created_at > completed_at
            or completed_at > current
            or (current - created_at).total_seconds() > MAX_RUN_METADATA_AGE_SECONDS
        ):
            invalid_completed_history = True
            continue
        candidates.append((completed_at, run_id, row))
    if invalid_completed_history:
        return _unknown_heartbeat("invalid_response")
    if not candidates:
        return _unknown_heartbeat("no_prior_run")

    # API rows can share second-resolution timestamps. Use the monotonically
    # increasing run ID as a deterministic tie-break rather than response order.
    completed_at, _run_id, selected = max(candidates, key=lambda item: (item[0], item[1]))
    age_seconds = int((current - completed_at).total_seconds())
    if age_seconds > max_age_hours * 3600:
        state = "STALE_SCHEDULED_RUN"
    elif selected.get("conclusion") == "success":
        state = "FRESH_SCHEDULED_RUN"
    else:
        state = "RECENT_SCHEDULED_RUN_FAILED"
    selected_id = selected.get("id")
    return {
        "schema": HEARTBEAT_SCHEMA,
        "state": state,
        "reason": "observed_from_github_actions_run_history",
        "last_scheduled_run": {
            "run_id": str(selected_id) if type(selected_id) is int and selected_id > 0 else None,
            "completed_at_utc": _utc_text(completed_at),
            "conclusion": selected["conclusion"],
            "age_seconds": age_seconds,
        },
        "max_age_hours": max_age_hours,
        "schedule_best_effort": True,
        "live_host_heartbeat_attested": False,
    }


def _valid_repository(repository: Any) -> bool:
    return (
        isinstance(repository, str)
        and REPOSITORY_RE.fullmatch(repository) is not None
        and all(part not in {".", ".."} for part in repository.split("/"))
    )


def fetch_latest_scheduled_heartbeat(
    repository: str,
    branch: str,
    token: str,
    *,
    current_run_id: str = "",
    now: datetime | None = None,
    opener: Any = None,
) -> dict[str, Any]:
    """Read GitHub Actions history with a read-only token; failure is UNKNOWN."""
    if not _valid_repository(repository) or not isinstance(branch, str) or not BRANCH_RE.fullmatch(branch):
        return _unknown_heartbeat("invalid_response")
    if not isinstance(token, str) or not token or len(token) > 4096:
        return _unknown_heartbeat("no_token")
    if current_run_id and not RUN_ID_RE.fullmatch(current_run_id):
        return _unknown_heartbeat("invalid_response")

    query = urllib.parse.urlencode({
        "event": "schedule",
        "branch": branch,
        "per_page": "100",
    })
    url = (
        f"https://api.github.com/repos/{repository}/actions/workflows/"
        f"{WORKFLOW_FILE}/runs?{query}"
    )
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "khattri-pillar-control-plane-health/1",
        },
        method="GET",
    )
    try:
        client = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with client.open(request, timeout=10) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                return _unknown_heartbeat("unavailable")
            raw = response.read(MAX_API_RESPONSE_BYTES + 1)
        if len(raw) > MAX_API_RESPONSE_BYTES:
            return _unknown_heartbeat("invalid_response")
        payload = json.loads(raw.decode("utf-8"))
    except Exception:
        # Do not return provider bodies, HTTP errors, or credentials in status.
        return _unknown_heartbeat("unavailable")
    return select_latest_scheduled_run(
        payload,
        branch=branch,
        current_run_id=current_run_id,
        now=now,
    )


def _safe_result(row: Any) -> str:
    if not isinstance(row, dict):
        return "unknown"
    result = row.get("result")
    return result if isinstance(result, str) and result in ALLOWED_JOB_RESULTS else "unknown"


def _safe_state(pillar: str, row: Any) -> str:
    if not isinstance(row, dict):
        return "UNKNOWN"
    outputs = row.get("outputs")
    state = outputs.get("state") if isinstance(outputs, dict) else None
    return state if isinstance(state, str) and state in ALLOWED_PILLAR_STATES[pillar] else "UNKNOWN"


def _safe_audit_state(row: Any) -> str:
    if not isinstance(row, dict):
        return "UNKNOWN"
    outputs = row.get("outputs")
    state = outputs.get("state") if isinstance(outputs, dict) else None
    return state if isinstance(state, str) and state in ALLOWED_AUDIT_STATES else "UNKNOWN"


def _safe_heartbeat(value: Any, *, now: datetime | None = None) -> dict[str, Any]:
    """Validate heartbeat shape and ensure its state matches its run evidence."""
    allowed_states = {
        "FRESH_SCHEDULED_RUN", "RECENT_SCHEDULED_RUN_FAILED", "STALE_SCHEDULED_RUN",
        "NO_PRIOR_SCHEDULED_RUN", "UNKNOWN",
    }
    current = _now_utc(now)
    if current is None:
        return _unknown_heartbeat("invalid_response")
    state = value.get("state") if isinstance(value, dict) else None
    if (
        not isinstance(value, dict)
        or value.get("schema") != HEARTBEAT_SCHEMA
        or not isinstance(state, str)
        or state not in allowed_states
        or value.get("live_host_heartbeat_attested") is not False
        or value.get("schedule_best_effort") is not True
    ):
        return _unknown_heartbeat("invalid_response")

    reason = value.get("reason")
    allowed_reasons = {
        "unavailable", "invalid_response", "no_token", "no_prior_run",
        "observed_from_github_actions_run_history",
    }
    age_limit = value.get("max_age_hours")
    if (
        not isinstance(reason, str)
        or reason not in allowed_reasons
        or type(age_limit) is not int
        or not 1 <= age_limit <= 168
    ):
        return _unknown_heartbeat("invalid_response")

    last = value.get("last_scheduled_run")
    if state in {"UNKNOWN", "NO_PRIOR_SCHEDULED_RUN"}:
        if last is not None:
            return _unknown_heartbeat("invalid_response")
        if state == "NO_PRIOR_SCHEDULED_RUN":
            if reason != "no_prior_run":
                return _unknown_heartbeat("invalid_response")
        elif reason not in {"unavailable", "invalid_response", "no_token"}:
            return _unknown_heartbeat("invalid_response")
        return {
            "schema": HEARTBEAT_SCHEMA,
            "state": state,
            "reason": reason,
            "last_scheduled_run": None,
            "max_age_hours": age_limit,
            "schedule_best_effort": True,
            "live_host_heartbeat_attested": False,
        }

    if reason != "observed_from_github_actions_run_history" or not isinstance(last, dict):
        return _unknown_heartbeat("invalid_response")
    run_id = last.get("run_id")
    completed_at = _parse_utc(last.get("completed_at_utc"))
    conclusion = last.get("conclusion")
    age_seconds = last.get("age_seconds")
    if (
        not isinstance(run_id, str)
        or not RUN_ID_RE.fullmatch(run_id)
        or completed_at is None
        or completed_at > current
        or not isinstance(conclusion, str)
        or conclusion not in RUN_CONCLUSIONS
        or type(age_seconds) is not int
        or not 0 <= age_seconds <= 10 * 365 * 24 * 3600
    ):
        return _unknown_heartbeat("invalid_response")

    observed_age = int((current - completed_at).total_seconds())
    if abs(observed_age - age_seconds) > MAX_HEARTBEAT_AGE_DRIFT_SECONDS:
        return _unknown_heartbeat("invalid_response")
    if age_seconds > age_limit * 3600:
        expected_state = "STALE_SCHEDULED_RUN"
    elif conclusion == "success":
        expected_state = "FRESH_SCHEDULED_RUN"
    else:
        expected_state = "RECENT_SCHEDULED_RUN_FAILED"
    if state != expected_state:
        return _unknown_heartbeat("invalid_response")

    return {
        "schema": HEARTBEAT_SCHEMA,
        "state": state,
        "reason": reason,
        "last_scheduled_run": {
            "run_id": run_id,
            "completed_at_utc": _utc_text(completed_at),
            "conclusion": conclusion,
            "age_seconds": age_seconds,
        },
        "max_age_hours": age_limit,
        "schedule_best_effort": True,
        "live_host_heartbeat_attested": False,
    }


def scheduled_heartbeat_exit_code(state: Any) -> int:
    """Fail closed on stale or unverifiable history, while allowing recovery.

    A prior failed run is reported but does not prevent a successful current
    run from recovering the schedule. The next run can then observe that pass.
    """
    if isinstance(state, str) and state in {
        "FRESH_SCHEDULED_RUN", "RECENT_SCHEDULED_RUN_FAILED", "NO_PRIOR_SCHEDULED_RUN",
    }:
        return 0
    return 1


def build_report(
    needs: Any,
    *,
    context: dict[str, Any] | None = None,
    heartbeat: dict[str, Any] | None = None,
    ch1_workflow_statuses: Any = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Create a report from allowlisted strings only; never echo job logs."""
    now = _now_utc(now) or datetime.now(timezone.utc)
    if not isinstance(needs, dict):
        needs = {}
    if not isinstance(context, dict):
        context = {}

    jobs: dict[str, dict[str, str]] = {}
    pillars: list[dict[str, Any]] = []
    all_jobs = ("roof_audit", *(job for job, _pillar in JOB_TO_PILLAR))
    for job_name in all_jobs:
        row = needs.get(job_name)
        result = _safe_result(row)
        jobs[job_name] = {"result": result}
        if job_name == "roof_audit":
            jobs[job_name]["audit_state"] = _safe_audit_state(row)
            continue
        pillar = next(name for key, name in JOB_TO_PILLAR if key == job_name)
        state = _safe_state(pillar, row)
        pillars.append({
            "id": pillar,
            "state": state,
            "job": job_name,
            "job_result": result,
        })

    complete = all(jobs[name]["result"] == "success" for name in all_jobs)
    raw_context = context
    raw_run_id = raw_context.get("run_id")
    raw_attempt = raw_context.get("run_attempt")
    raw_sha = raw_context.get("sha")
    raw_event = raw_context.get("event")
    raw_ref = raw_context.get("ref")
    repository = raw_context.get("repository")
    run_id = str(raw_run_id) if type(raw_run_id) is int and raw_run_id > 0 else (
        raw_run_id if isinstance(raw_run_id, str) and RUN_ID_RE.fullmatch(raw_run_id) else None
    )
    attempt = raw_attempt if type(raw_attempt) is int and 1 <= raw_attempt <= 100 else None
    event = raw_event if isinstance(raw_event, str) and raw_event in {"schedule", "workflow_dispatch"} else "UNKNOWN"
    ref = raw_ref if isinstance(raw_ref, str) and BRANCH_RE.fullmatch(raw_ref) else None
    sha = raw_sha if isinstance(raw_sha, str) and SHA_RE.fullmatch(raw_sha) else None
    safe_repo = repository if _valid_repository(repository) else None
    safe_heartbeat = _safe_heartbeat(heartbeat, now=now)
    heartbeat_exit_code = scheduled_heartbeat_exit_code(safe_heartbeat["state"])
    safe_ch1_workflows = sanitize_ch1_workflow_statuses(ch1_workflow_statuses, now=now)

    report = {
        "schema": REPORT_SCHEMA,
        "generated_at_utc": _utc_text(now),
        "workflow": WORKFLOW_FILE,
        "run": {
            "repository": safe_repo,
            "run_id": run_id,
            "run_attempt": attempt,
            "event": event,
            "ref": ref,
            "head_sha": sha,
            "state": "READ_ONLY_CHECKS_COMPLETED" if complete else "READ_ONLY_CHECKS_INCOMPLETE",
        },
        "roof_audit": jobs["roof_audit"],
        "pillars": pillars,
        "ch1_existing_workflows": {
            "scope": "ALLOWLISTED_GITHUB_ACTIONS_RUN_METADATA_ONLY",
            "workflow_source_read": False,
            "workflow_logs_or_artifacts_read": False,
            "workflow_execution_or_dispatch_attempted": False,
            "readiness_attested": False,
            "workflows": safe_ch1_workflows,
        },
        "health": {
            "github_schedule_heartbeat": safe_heartbeat,
            "report_step_gate": {
                "state": "FAIL" if heartbeat_exit_code else "PASS",
                "exit_code": heartbeat_exit_code,
                "failure_policy": "FAIL_ON_STALE_OR_UNKNOWN_HEARTBEAT",
            },
            "live_host_heartbeat_attested": False,
            "runtime_claim": "NO_LIVE_HOST_OR_24_7_RUNTIME_CLAIM",
        },
        "retry_and_reconciliation": {
            "control_plane_jobs_are_read_only_and_idempotent": True,
            "safe_to_rerun_control_plane_jobs": True,
            "publisher_or_financial_action_in_this_workflow": False,
            "platform_publish_receipt_state": "NOT_OBSERVED",
            "platform_publish_receipt_read": False,
            "workflow_success_is_platform_receipt": False,
            "ambiguous_external_action_policy": "HOLD_FOR_RECONCILIATION",
            "blind_publish_retry": False,
            "external_publisher_reconciliation_implemented_here": False,
        },
        "storage": {
            "artifact_scope": "SANITIZED_RUN_REPORT_ONLY",
            "contains_secrets": False,
            "contains_media": False,
            "contains_platform_credentials": False,
            "retention_days": 14,
            "verified_release_receipt": False,
        },
        "readiness_achieved": False,
    }
    return report


def render_markdown(report: dict[str, Any]) -> str:
    """Render a short, fixed-vocabulary summary for GITHUB_STEP_SUMMARY."""
    if not isinstance(report, dict) or report.get("schema") != REPORT_SCHEMA:
        return "## Pillar control-plane report\n\nReport unavailable; status is unknown.\n"
    run = report.get("run", {})
    health_payload = report.get("health", {})
    health_payload = health_payload if isinstance(health_payload, dict) else {}
    health = health_payload.get("github_schedule_heartbeat", {})
    health = health if isinstance(health, dict) else {}
    gate = health_payload.get("report_step_gate", {})
    gate = gate if isinstance(gate, dict) else {}
    raw_gate_state = gate.get("state")
    gate_state = raw_gate_state if isinstance(raw_gate_state, str) and raw_gate_state in {"PASS", "FAIL"} else "UNKNOWN"
    raw_gate_exit_code = gate.get("exit_code")
    gate_exit_code = raw_gate_exit_code if type(raw_gate_exit_code) is int and raw_gate_exit_code in {0, 1} else "UNKNOWN"
    ch1_panel = report.get("ch1_existing_workflows", {})
    raw_ch1_rows = ch1_panel.get("workflows") if isinstance(ch1_panel, dict) else None
    ch1_rows = sanitize_ch1_workflow_statuses(raw_ch1_rows)
    lines = [
        "## KHATTRI SUPREME V1 — One Roof Master Control Panel (read-only run report)",
        "",
        f"Run: **{run.get('state', 'UNKNOWN')}** · event `{run.get('event', 'UNKNOWN')}` · id `{run.get('run_id') or 'UNKNOWN'}`",
        f"Latest scheduled run: **{health.get('state', 'UNKNOWN')}** · host heartbeat attested: **false**",
        f"Scheduled-heartbeat report gate: **{gate_state}** · step exit code `{gate_exit_code}`",
        "> A stale or unverifiable schedule record fails this report step after the report is saved; the sanitized artifact upload is still attempted. A recent prior failure remains visible but does not prevent recovery. GitHub schedules are best-effort, not a persistent 24/7 host heartbeat.",
        "",
        "| Pillar | Status | Job result |",
        "|---|---|---|",
    ]
    for row in report.get("pillars", []):
        if not isinstance(row, dict):
            continue
        lines.append(f"| {row.get('id', 'UNKNOWN')} | {row.get('state', 'UNKNOWN')} | {row.get('job_result', 'unknown')} |")
    lines.extend([
        "",
        "### Existing CH1 workflows — read-only run metadata",
        "",
        "> CH1 remains owner-protected and outside this workflow's write/dispatch path. This panel reads only allowlisted GitHub Actions run metadata; it does not read workflow source, logs, artifacts, media, or channel credentials. A successful run does not attest channel readiness or 24/7 operation.",
        "> Platform upload/post result: **NOT OBSERVED**. This report does not read platform receipts; a successful GitHub run is not proof that an upload landed. Ambiguous outcomes stay held—no automatic retry.",
        "",
        "| Workflow | Latest result | Run status | Event | Updated (UTC) | Age (seconds) |",
        "|---|---|---|---|---|---:|",
    ])
    for row in ch1_rows:
        last = row.get("last_run")
        if isinstance(last, dict):
            run_status = last["status"]
            event = last["event"]
            conclusion = last["conclusion"] or "—"
            if run_status == "completed":
                latest_result = conclusion
            else:
                latest_result = row["state"]
            updated = last["updated_at_utc"]
            age = str(last["age_seconds"])
        else:
            latest_result = row["state"]
            run_status = event = conclusion = updated = age = "—"
        lines.append(
            f"| {row['workflow_file']} | {latest_result} | {run_status} | {event} | {updated} | {age} |"
        )
    lines.extend([
        "",
        "> Read-only gates are safe to rerun. This workflow performs no publish or finance action; ambiguous external effects remain held for reconciliation. GitHub schedules are best-effort and are not a 24/7 host heartbeat.",
        "",
        "The attached 14-day artifact contains only this sanitized run report; it contains no secrets, platform credentials, or media.",
        "",
    ])
    return "\n".join(lines)


def _load_needs_from_env() -> dict[str, Any]:
    raw = os.environ.get("PILLAR_CONTROL_PLANE_NEEDS", "")
    if not raw or len(raw.encode("utf-8", "ignore")) > MAX_NEEDS_BYTES:
        return {}
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return {}
    return payload if isinstance(payload, dict) else {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", required=True, type=Path,
        help="write the sanitized report outside the repository",
    )
    args = parser.parse_args(argv)
    try:
        output_path = safe_report_output_path(args.output, repository_root=ROOT)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))

    summary_path = None
    raw_summary_path = os.environ.get("GITHUB_STEP_SUMMARY", "")
    if raw_summary_path:
        try:
            candidate = safe_report_output_path(Path(raw_summary_path), repository_root=ROOT)
            if candidate.resolve(strict=False) != output_path.resolve(strict=False):
                summary_path = candidate
        except (OSError, RuntimeError, ValueError):
            # The summary is optional; an unsafe destination is ignored, never written.
            summary_path = None

    repository = os.environ.get("GITHUB_REPOSITORY", "")
    branch = os.environ.get("GITHUB_REF_NAME", "")
    token = os.environ.get("GH_TOKEN", "")
    current_run_id = os.environ.get("GITHUB_RUN_ID", "")
    ch1_workflow_statuses = fetch_ch1_workflow_statuses(
        repository,
        branch,
        token,
    )
    # Fetch the schedule heartbeat last so its timestamp remains fresh during
    # the strict state/age cross-check in build_report.
    heartbeat = fetch_latest_scheduled_heartbeat(
        repository,
        branch,
        token,
        current_run_id=current_run_id,
    )
    context = {
        "repository": repository,
        "run_id": current_run_id,
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "event": os.environ.get("GITHUB_EVENT_NAME"),
        "ref": os.environ.get("GITHUB_REF"),
        "sha": os.environ.get("GITHUB_SHA"),
    }
    # Convert the environment's decimal attempt only after validation.
    if isinstance(context["run_attempt"], str) and context["run_attempt"].isdigit():
        context["run_attempt"] = int(context["run_attempt"])
    report = build_report(
        _load_needs_from_env(),
        context=context,
        heartbeat=heartbeat,
        ch1_workflow_statuses=ch1_workflow_statuses,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if summary_path is not None:
        try:
            with summary_path.open("a", encoding="utf-8") as handle:
                handle.write(render_markdown(report))
        except OSError:
            # Artifact generation is the primary report path; a summary-write
            # failure does not change or fabricate any pillar state.
            pass
    safe_heartbeat_state = report["health"]["github_schedule_heartbeat"]["state"]
    report_step_gate = report["health"]["report_step_gate"]
    print(json.dumps({
        "schema": REPORT_SCHEMA,
        "run_state": report["run"]["state"],
        "heartbeat_state": safe_heartbeat_state,
        "report_step_gate": report_step_gate["state"],
        "readiness_achieved": False,
    }, sort_keys=True))
    return report_step_gate["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
