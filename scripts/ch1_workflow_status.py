#!/usr/bin/env python3
"""Read allowlisted CH1 GitHub Actions run metadata without touching CH1 data.

This is an observation-only bridge into the One Roof report. It queries the
latest run metadata for fixed existing CH1 workflow names on `main`; it never
reads workflow source, logs, artifacts, channel files, media, credentials, or
secrets, and it never dispatches a workflow. A successful run is not proof of
channel readiness, owner approval, a valid upload, or a live 24/7 runtime.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

CH1_WORKFLOW_FILES = (
    "ch1-channel-id-lookup.yml",
    "ch1-daily-produce.yml",
    "ch1-produce-artifact-inspect.yml",
    "ch1-produce-diag.yml",
    "ch1-publish-approved.yml",
    "ch1-telegram-diagnostic.yml",
    # Added 2026-12-10 as part of finishing CH1: the phone consent handoff that
    # replaced the desktop-only consent script, and the owner-control proof that
    # produces the receipt ch1_youtube_publish refuses to upload without.
    "ch1-consent-handoff.yml",
    "ch1-owner-control-handoff.yml",
)
CH1_STATUS_SCHEMA = "KHATTRI_CH1_WORKFLOW_METADATA_STATUS_V1"
MAX_API_RESPONSE_BYTES = 512_000
MAX_RUN_ROWS = 20
MAX_REPORTED_AGE_SECONDS = 10 * 365 * 24 * 3600
REPOSITORY_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}\Z")
RUN_ID_RE = re.compile(r"[1-9][0-9]{0,23}\Z")
UTC_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)\Z")
ALLOWED_EVENTS = frozenset({
    "schedule", "workflow_dispatch", "push", "workflow_run", "pull_request",
    "pull_request_target", "repository_dispatch", "workflow_call", "merge_group",
    "release", "issue_comment",
})
ALLOWED_STATUSES = frozenset({"queued", "in_progress", "waiting", "requested", "pending", "completed"})
ALLOWED_CONCLUSIONS = frozenset({
    "success", "failure", "cancelled", "timed_out", "action_required", "neutral",
    "skipped", "stale", "startup_failure",
})
ALLOWED_STATES = frozenset({
    "LATEST_RUN_SUCCESS", "LATEST_RUN_NOT_SUCCESS", "LATEST_RUN_NEUTRAL",
    "LATEST_RUN_ACTIVE", "NO_DEFAULT_BRANCH_RUN", "UNKNOWN", "NOT_QUERIED",
})
ALLOWED_REASONS = frozenset({
    "observed_run_metadata", "no_token", "invalid_response", "unavailable",
    "no_default_branch_run", "not_default_branch",
})


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any):  # noqa: D401 - stdlib override
        return None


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


def _now_utc(now: datetime | None) -> datetime | None:
    if now is None:
        return datetime.now(timezone.utc)
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() != timedelta(0):
        return None
    return now.astimezone(timezone.utc)


def _utc_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _empty_status(workflow_file: str, state: str, reason: str) -> dict[str, Any]:
    if workflow_file not in CH1_WORKFLOW_FILES:
        raise ValueError("workflow_file is not in the fixed CH1 allowlist")
    if state not in ALLOWED_STATES:
        state = "UNKNOWN"
    if reason not in ALLOWED_REASONS:
        reason = "unavailable"
    return {
        "schema": CH1_STATUS_SCHEMA,
        "workflow_file": workflow_file,
        "state": state,
        "reason": reason,
        "last_run": None,
        "readiness_attested": False,
    }


def _state_for_run(status: str, conclusion: str | None) -> str | None:
    if not isinstance(status, str):
        return None
    if status != "completed":
        return "LATEST_RUN_ACTIVE" if conclusion is None else None
    if not isinstance(conclusion, str):
        return None
    if conclusion == "success":
        return "LATEST_RUN_SUCCESS"
    if conclusion in {"failure", "timed_out", "action_required", "startup_failure"}:
        return "LATEST_RUN_NOT_SUCCESS"
    if conclusion in {"cancelled", "neutral", "skipped", "stale"}:
        return "LATEST_RUN_NEUTRAL"
    return None


def _safe_run(row: Any, *, now: datetime) -> tuple[datetime, dict[str, Any]] | None:
    if not isinstance(row, dict):
        return None
    run_id = row.get("id")
    created_at = _parse_utc(row.get("created_at"))
    updated_at = _parse_utc(row.get("updated_at"))
    status = row.get("status")
    if (
        type(run_id) is not int or run_id <= 0
        or created_at is None or updated_at is None
        or created_at > updated_at or updated_at > now
        or (now - created_at).total_seconds() > MAX_REPORTED_AGE_SECONDS
        or not isinstance(status, str) or status not in ALLOWED_STATUSES
    ):
        return None
    conclusion = row.get("conclusion")
    if status == "completed":
        if not isinstance(conclusion, str) or conclusion not in ALLOWED_CONCLUSIONS:
            return None
    elif conclusion is not None:
        return None
    state = _state_for_run(status, conclusion)
    if state is None:
        return None
    event = row.get("event")
    safe_event = event if isinstance(event, str) and event in ALLOWED_EVENTS else "UNKNOWN"
    age_seconds = int((now - updated_at).total_seconds())
    return created_at, {
        "state": state,
        "run_id": str(run_id),
        "event": safe_event,
        "status": status,
        "conclusion": conclusion,
        "created_at_utc": _utc_text(created_at),
        "updated_at_utc": _utc_text(updated_at),
        "age_seconds": max(0, age_seconds),
    }


def select_latest_workflow_run(
    payload: Any,
    workflow_file: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Select the newest `main` run and reduce it to safe metadata fields."""
    if workflow_file not in CH1_WORKFLOW_FILES:
        raise ValueError("workflow_file is not in the fixed CH1 allowlist")
    current = _now_utc(now)
    if current is None or not isinstance(payload, dict) or not isinstance(payload.get("workflow_runs"), list):
        return _empty_status(workflow_file, "UNKNOWN", "invalid_response")

    candidates: list[tuple[datetime, dict[str, Any]]] = []
    saw_default_branch_row = False
    for row in payload["workflow_runs"][:MAX_RUN_ROWS]:
        if not isinstance(row, dict) or row.get("head_branch") != "main":
            continue
        saw_default_branch_row = True
        safe = _safe_run(row, now=current)
        if safe is not None:
            candidates.append(safe)
    if not candidates:
        reason = "invalid_response" if saw_default_branch_row else "no_default_branch_run"
        state = "UNKNOWN" if saw_default_branch_row else "NO_DEFAULT_BRANCH_RUN"
        return _empty_status(workflow_file, state, reason)

    _created_at, latest = max(candidates, key=lambda item: (item[0], int(item[1]["run_id"])))
    return {
        "schema": CH1_STATUS_SCHEMA,
        "workflow_file": workflow_file,
        "state": latest["state"],
        "reason": "observed_run_metadata",
        "last_run": {
            key: latest[key]
            for key in (
                "run_id", "event", "status", "conclusion", "created_at_utc",
                "updated_at_utc", "age_seconds",
            )
        },
        "readiness_attested": False,
    }


def sanitize_ch1_workflow_statuses(
    value: Any,
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Rebuild exactly five allowlisted rows; never trust caller-supplied text."""
    current = _now_utc(now)
    if current is None:
        current = datetime.now(timezone.utc)
    rows_by_file: dict[str, dict[str, Any]] = {}
    if isinstance(value, list):
        for row in value:
            if isinstance(row, dict) and row.get("workflow_file") in CH1_WORKFLOW_FILES:
                rows_by_file.setdefault(row["workflow_file"], row)

    safe_rows: list[dict[str, Any]] = []
    for workflow_file in CH1_WORKFLOW_FILES:
        row = rows_by_file.get(workflow_file)
        if (
            not isinstance(row, dict)
            or row.get("schema") != CH1_STATUS_SCHEMA
            or row.get("readiness_attested") is not False
            or not isinstance(row.get("state"), str)
            or row["state"] not in ALLOWED_STATES
        ):
            safe_rows.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
            continue
        state = row["state"]
        raw_reason = row.get("reason")
        reason = raw_reason if isinstance(raw_reason, str) and raw_reason in ALLOWED_REASONS else "unavailable"
        last = row.get("last_run")
        safe_last: dict[str, Any] | None = None
        if isinstance(last, dict):
            run_id = last.get("run_id")
            event = last.get("event")
            status = last.get("status")
            conclusion = last.get("conclusion")
            created_at = _parse_utc(last.get("created_at_utc"))
            updated_at = _parse_utc(last.get("updated_at_utc"))
            age = last.get("age_seconds")
            valid_conclusion = (
                conclusion is None
                or (isinstance(conclusion, str) and conclusion in ALLOWED_CONCLUSIONS)
            )
            inferred_state = _state_for_run(status, conclusion) if isinstance(status, str) and valid_conclusion else None
            if (
                isinstance(run_id, str) and RUN_ID_RE.fullmatch(run_id)
                and isinstance(event, str) and (event in ALLOWED_EVENTS or event == "UNKNOWN")
                and isinstance(status, str) and status in ALLOWED_STATUSES
                and valid_conclusion
                and created_at is not None and updated_at is not None
                and created_at <= updated_at <= current
                and type(age) is int and 0 <= age <= MAX_REPORTED_AGE_SECONDS
                and int((current - updated_at).total_seconds()) <= MAX_REPORTED_AGE_SECONDS
                and inferred_state == state
            ):
                safe_last = {
                    "run_id": run_id,
                    "event": event,
                    "status": status,
                    "conclusion": conclusion,
                    "created_at_utc": _utc_text(created_at),
                    "updated_at_utc": _utc_text(updated_at),
                    "age_seconds": max(0, int((current - updated_at).total_seconds())),
                }
        if state in {
            "LATEST_RUN_SUCCESS", "LATEST_RUN_NOT_SUCCESS", "LATEST_RUN_NEUTRAL", "LATEST_RUN_ACTIVE",
        } and safe_last is None:
            safe_rows.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
            continue
        if state in {"NO_DEFAULT_BRANCH_RUN", "UNKNOWN", "NOT_QUERIED"} and safe_last is not None:
            safe_rows.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
            continue
        if state == "NO_DEFAULT_BRANCH_RUN" and reason != "no_default_branch_run":
            safe_rows.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
            continue
        if state == "NOT_QUERIED" and reason != "not_default_branch":
            safe_rows.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
            continue
        if state == "UNKNOWN" and reason not in {"no_token", "invalid_response", "unavailable"}:
            safe_rows.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
            continue
        safe_rows.append({
            "schema": CH1_STATUS_SCHEMA,
            "workflow_file": workflow_file,
            "state": state,
            "reason": reason,
            "last_run": safe_last,
            "readiness_attested": False,
        })
    return safe_rows


def _status_rows(state: str, reason: str) -> list[dict[str, Any]]:
    return [_empty_status(name, state, reason) for name in CH1_WORKFLOW_FILES]


def fetch_ch1_workflow_statuses(
    repository: str,
    branch: str,
    token: str,
    *,
    now: datetime | None = None,
    opener: Any = None,
) -> list[dict[str, Any]]:
    """Fetch metadata for fixed CH1 workflow names on `main`, never source.

    Non-main runs return `NOT_QUERIED`, so feature branches cannot use this
    report as a side channel into protected default-branch run history.
    """
    if (
        not isinstance(repository, str) or not REPOSITORY_RE.fullmatch(repository)
        or any(part in {".", ".."} for part in repository.split("/"))
    ):
        return _status_rows("UNKNOWN", "invalid_response")
    if branch != "main":
        return sanitize_ch1_workflow_statuses(_status_rows("NOT_QUERIED", "not_default_branch"), now=now)
    if (
        not isinstance(token, str) or not token or len(token) > 4096
        or any(character in token for character in "\r\n\x00")
    ):
        return sanitize_ch1_workflow_statuses(_status_rows("UNKNOWN", "no_token"), now=now)

    client = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    results: list[dict[str, Any]] = []
    for workflow_file in CH1_WORKFLOW_FILES:
        query = urllib.parse.urlencode({"branch": "main", "per_page": str(MAX_RUN_ROWS)})
        url = (
            f"https://api.github.com/repos/{repository}/actions/workflows/"
            f"{workflow_file}/runs?{query}"
        )
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "khattri-ch1-workflow-status/1",
            },
            method="GET",
        )
        try:
            with client.open(request, timeout=10) as response:
                if getattr(response, "status", 200) != 200:
                    results.append(_empty_status(workflow_file, "UNKNOWN", "unavailable"))
                    continue
                raw = response.read(MAX_API_RESPONSE_BYTES + 1)
            if len(raw) > MAX_API_RESPONSE_BYTES:
                results.append(_empty_status(workflow_file, "UNKNOWN", "invalid_response"))
                continue
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            # Do not expose provider errors, response text, or token values.
            results.append(_empty_status(workflow_file, "UNKNOWN", "unavailable"))
            continue
        results.append(select_latest_workflow_run(payload, workflow_file, now=now))
    return sanitize_ch1_workflow_statuses(results, now=now)


def run_cli() -> int:
    """Print this bridge's own report so a subprocess caller can read it.

    Until now the module was library-only: it parsed to definitions and printed
    nothing, so `overall_empire_score.py` shelled out, found no `{`, and scored
    CH1's script stage false no matter how healthy the lane was. That is a
    measurement bug, not evidence about the channel.

    It stays honest in the only way that matters: with no token, or with a
    non-main branch, the rows come back UNKNOWN/NOT_QUERIED and the report says
    so. Nothing here invents an observation, and no source text is fetched --
    only allowlisted run metadata.
    """
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    rows = fetch_ch1_workflow_statuses(repository, "main", token)
    observed = [
        row for row in rows
        if isinstance(row, dict) and row.get("state") not in (None, "UNKNOWN", "NOT_QUERIED")
    ]
    report = {
        "schema": "CH1_WORKFLOW_STATUS_V1",
        "observed_at_utc": _utc_text(datetime.now(timezone.utc)),
        "repository": repository if REPOSITORY_RE.fullmatch(repository or "") else "",
        # A schema alone would let the caller treat "I could not look" as "all
        # good". These two fields carry the difference.
        "observed_any_run": bool(observed),
        "rows": rows,
        "truth": ("Run metadata only. UNKNOWN means the API did not answer; "
                  "NOT_QUERIED means this branch is not main. Neither is a pass."),
    }
    if not observed and not token:
        report.pop("schema", None)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
