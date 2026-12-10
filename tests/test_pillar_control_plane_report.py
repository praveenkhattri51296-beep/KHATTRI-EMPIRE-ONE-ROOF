from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from scripts.ch1_workflow_status import CH1_STATUS_SCHEMA, CH1_WORKFLOW_FILES
from scripts.pillar_control_plane_report import (
    HEARTBEAT_SCHEMA,
    REPORT_SCHEMA,
    build_report,
    fetch_latest_scheduled_heartbeat,
    main,
    render_markdown,
    scheduled_heartbeat_exit_code,
    select_latest_scheduled_run,
)


NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def _needs():
    rows = {
        "roof_audit": {"result": "success", "outputs": {"state": "TARGET_NOT_OPERATIONAL"}},
        "ch1_status": {"result": "success", "outputs": {"state": "OWNER_PROTECTED_STATUS_ONLY"}},
        "ch2_preflight": {"result": "success", "outputs": {"state": "BLOCKED"}},
        "facebook_preflight": {"result": "success", "outputs": {"state": "BLOCKED_NO_VERIFIED_CH2_RELEASE"}},
        "instagram_preflight": {"result": "success", "outputs": {"state": "BLOCKED_INDEPENDENT_CONTENT_NOT_READY"}},
        "ch3_preflight": {"result": "success", "outputs": {"state": "BLOCKED_NO_LIVE_RESEARCH_FEED"}},
        "trading_lock": {"result": "success", "outputs": {"state": "LOCKED_FINANCE_NO_AGENT_ACCESS"}},
    }
    return rows


def _ch1_workflow_statuses():
    return [{
        "schema": CH1_STATUS_SCHEMA,
        "workflow_file": CH1_WORKFLOW_FILES[0],
        "state": "LATEST_RUN_SUCCESS",
        "reason": "observed_run_metadata",
        "last_run": {
            "run_id": "12345",
            "event": "workflow_dispatch",
            "status": "completed",
            "conclusion": "success",
            "created_at_utc": "2026-11-30T10:00:00Z",
            "updated_at_utc": "2026-11-30T11:00:00Z",
            "age_seconds": 3600,
        },
        "readiness_attested": False,
    }]


class PillarControlPlaneReportTests(unittest.TestCase):
    def test_latest_successful_scheduled_run_uses_github_head_branch_field(self):
        payload = {"workflow_runs": [
            {
                "id": 22, "event": "schedule", "head_branch": "main", "status": "completed",
                "conclusion": "success", "created_at": "2026-11-30T05:55:00Z", "updated_at": "2026-11-30T06:00:00Z",
            },
            {
                "id": 23, "event": "workflow_dispatch", "head_branch": "main", "status": "completed",
                "conclusion": "failure", "created_at": "2026-11-30T11:45:00Z", "updated_at": "2026-11-30T11:50:00Z",
            },
            {
                "id": 24, "event": "schedule", "head_branch": "main", "status": "in_progress",
                "conclusion": None, "created_at": "2026-11-30T11:55:00Z", "updated_at": "2026-11-30T12:00:00Z",
            },
            {
                "id": 21, "event": "schedule", "head_branch": "release", "status": "completed",
                "conclusion": "failure", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
            },
        ]}
        report = select_latest_scheduled_run(
            payload, branch="main", current_run_id="24", now=NOW,
        )
        self.assertEqual(report["schema"], HEARTBEAT_SCHEMA)
        self.assertEqual(report["state"], "FRESH_SCHEDULED_RUN")
        self.assertEqual(report["last_scheduled_run"]["run_id"], "22")
        self.assertFalse(report["live_host_heartbeat_attested"])
        self.assertTrue(report["schedule_best_effort"])
        legacy_branch_field = {"workflow_runs": [{
            "id": 25, "event": "schedule", "branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
        }]}
        legacy = select_latest_scheduled_run(
            legacy_branch_field, branch="main", current_run_id="", now=NOW,
        )
        self.assertEqual(legacy["state"], "UNKNOWN")
        self.assertEqual(legacy["reason"], "invalid_response")

    def test_equal_completion_timestamps_use_run_id_not_api_response_order(self):
        older_run = {
            "id": 40, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "failure", "created_at": "2026-11-30T10:55:00Z",
            "updated_at": "2026-11-30T11:00:00Z",
        }
        newer_run = {
            "id": 41, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T10:56:00Z",
            "updated_at": "2026-11-30T11:00:00Z",
        }
        for rows in ([older_run, newer_run], [newer_run, older_run]):
            with self.subTest(first_run_id=rows[0]["id"]):
                report = select_latest_scheduled_run(
                    {"workflow_runs": rows}, branch="main", current_run_id="", now=NOW,
                )
                self.assertEqual(report["state"], "FRESH_SCHEDULED_RUN")
                self.assertEqual(report["last_scheduled_run"]["run_id"], "41")

    def test_failed_stale_future_and_missing_scheduled_runs_fail_closed(self):
        recent_failure = {"workflow_runs": [{
            "id": 2, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "failure", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
        }]}
        stale = {"workflow_runs": [{
            "id": 3, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-29T09:55:00Z", "updated_at": "2026-11-29T10:00:00Z",
        }]}
        future = {"workflow_runs": [{
            "id": 4, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T12:55:00Z", "updated_at": "2026-11-30T13:00:00Z",
        }]}
        unknown_status = {"workflow_runs": [{
            "id": 5, "event": "schedule", "head_branch": "main", "status": "succeeded",
            "conclusion": "success", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
        }]}
        zero_id = {"workflow_runs": [{
            "id": 0, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
        }]}
        self.assertEqual(select_latest_scheduled_run(recent_failure, branch="main", current_run_id="", now=NOW)["state"], "RECENT_SCHEDULED_RUN_FAILED")
        self.assertEqual(select_latest_scheduled_run(stale, branch="main", current_run_id="", now=NOW)["state"], "STALE_SCHEDULED_RUN")
        self.assertEqual(select_latest_scheduled_run(future, branch="main", current_run_id="", now=NOW)["state"], "UNKNOWN")
        self.assertEqual(select_latest_scheduled_run(unknown_status, branch="main", current_run_id="", now=NOW)["state"], "UNKNOWN")
        self.assertEqual(select_latest_scheduled_run(zero_id, branch="main", current_run_id="", now=NOW)["state"], "UNKNOWN")
        self.assertEqual(select_latest_scheduled_run({"workflow_runs": []}, branch="main", current_run_id="", now=NOW)["state"], "NO_PRIOR_SCHEDULED_RUN")
        self.assertEqual(select_latest_scheduled_run({"bad": []}, branch="main", current_run_id="", now=NOW)["state"], "UNKNOWN")

        malformed_with_older_valid = {"workflow_runs": [
            {
                "id": 5, "event": "schedule", "head_branch": "main", "status": "completed",
                "conclusion": "success", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
            },
            {
                "id": 4, "event": "schedule", "head_branch": "main", "status": "completed",
                "conclusion": "success", "created_at": "2026-11-30T12:55:00Z", "updated_at": "2026-11-30T13:00:00Z",
            },
        ]}
        malformed_result = select_latest_scheduled_run(
            malformed_with_older_valid, branch="main", current_run_id="", now=NOW,
        )
        self.assertEqual(malformed_result["state"], "UNKNOWN")
        self.assertEqual(malformed_result["reason"], "invalid_response")

    def test_completed_run_requires_consistent_creation_and_update_timestamps(self):
        missing_creation_time = {"workflow_runs": [{
            "id": 32, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "updated_at": "2026-11-30T11:00:00Z",
        }]}
        reversed_timestamps = {"workflow_runs": [{
            "id": 33, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T11:01:00Z",
            "updated_at": "2026-11-30T11:00:00Z",
        }]}
        implausibly_old_creation = {"workflow_runs": [{
            "id": 35, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2000-01-01T00:00:00Z",
            "updated_at": "2026-11-30T11:00:00Z",
        }]}
        valid = {"workflow_runs": [{
            "id": 34, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T10:55:00Z",
            "updated_at": "2026-11-30T11:00:00Z",
        }]}
        for payload in (missing_creation_time, reversed_timestamps, implausibly_old_creation):
            with self.subTest(run_id=payload["workflow_runs"][0]["id"]):
                result = select_latest_scheduled_run(
                    payload, branch="main", current_run_id="", now=NOW,
                )
                self.assertEqual(result["state"], "UNKNOWN")
                self.assertEqual(result["reason"], "invalid_response")
        accepted = select_latest_scheduled_run(
            valid, branch="main", current_run_id="", now=NOW,
        )
        self.assertEqual(accepted["state"], "FRESH_SCHEDULED_RUN")
        self.assertEqual(accepted["last_scheduled_run"]["run_id"], "34")

    def test_invalid_evaluation_clock_fails_closed_without_crashing_the_reporter(self):
        payload = {"workflow_runs": [{
            "id": 31, "event": "schedule", "head_branch": "main", "status": "completed",
            "conclusion": "success", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
        }]}
        invalid_clocks = (
            "not-a-datetime",
            datetime(2026, 11, 30, 12, 0, tzinfo=timezone(timedelta(hours=1))),
        )
        for invalid_clock in invalid_clocks:
            with self.subTest(clock=type(invalid_clock).__name__):
                selected = select_latest_scheduled_run(
                    payload, branch="main", current_run_id="", now=invalid_clock,
                )
                self.assertEqual(selected["state"], "UNKNOWN")
                self.assertEqual(selected["reason"], "invalid_response")
                report = build_report(_needs(), now=invalid_clock)
                self.assertEqual(report["health"]["github_schedule_heartbeat"]["state"], "UNKNOWN")
                self.assertEqual(report["health"]["report_step_gate"]["state"], "FAIL")
                parsed_generated_at = datetime.fromisoformat(
                    report["generated_at_utc"].replace("Z", "+00:00")
                )
                self.assertEqual(parsed_generated_at.utcoffset(), timedelta(0))

    def test_missing_token_refuses_network_and_returns_unknown(self):
        opener = Mock(side_effect=AssertionError("must not make a network request"))
        report = fetch_latest_scheduled_heartbeat("owner/repo", "main", "", opener=opener)
        opener.assert_not_called()
        self.assertEqual(report["state"], "UNKNOWN")
        self.assertFalse(report["live_host_heartbeat_attested"])

    def test_fetch_uses_actions_api_head_branch_field_and_does_not_echo_token(self):
        from urllib.parse import parse_qs, urlparse

        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, _limit):
                return json.dumps({"workflow_runs": [{
                    "id": 124, "event": "schedule", "head_branch": "main",
                    "status": "completed", "conclusion": "success",
                    "created_at": "2026-11-30T05:55:00Z", "updated_at": "2026-11-30T06:00:00Z",
                }]}).encode("utf-8")

        class FakeOpener:
            request = None
            timeout = None

            def open(self, request, *, timeout):
                self.request = request
                self.timeout = timeout
                return FakeResponse()

        opener = FakeOpener()
        report = fetch_latest_scheduled_heartbeat(
            "owner/repo", "main", "fixture-token-not-a-secret",
            current_run_id="125", now=NOW, opener=opener,
        )
        self.assertEqual(report["state"], "FRESH_SCHEDULED_RUN")
        self.assertEqual(opener.timeout, 10)
        parsed = urlparse(opener.request.full_url)
        self.assertEqual(parsed.path, "/repos/owner/repo/actions/workflows/non-ch1-channel-kit-operations.yml/runs")
        self.assertEqual(parse_qs(parsed.query), {"event": ["schedule"], "branch": ["main"], "per_page": ["100"]})
        self.assertEqual(opener.request.headers["Authorization"], "Bearer fixture-token-not-a-secret")
        self.assertNotIn("fixture-token-not-a-secret", json.dumps(report))

    def test_run_report_sanitizes_each_job_and_never_means_readiness(self):
        report = build_report(
            _needs(),
            context={
                "repository": "owner/repo", "run_id": "100", "run_attempt": 1,
                "event": "schedule", "ref": "refs/heads/main", "sha": "a" * 40,
            },
            heartbeat=select_latest_scheduled_run(
                {"workflow_runs": [{
                    "id": 99, "event": "schedule", "head_branch": "main", "status": "completed",
                    "conclusion": "success", "created_at": "2026-11-30T05:55:00Z", "updated_at": "2026-11-30T06:00:00Z",
                }]},
                branch="main", current_run_id="100", now=NOW,
            ),
            ch1_workflow_statuses=_ch1_workflow_statuses(),
            now=NOW,
        )
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["run"]["state"], "READ_ONLY_CHECKS_COMPLETED")
        self.assertEqual(report["run"]["run_id"], "100")
        self.assertEqual(report["health"]["report_step_gate"], {
            "state": "PASS",
            "exit_code": 0,
            "failure_policy": "FAIL_ON_STALE_OR_UNKNOWN_HEARTBEAT",
        })
        self.assertEqual([row["id"] for row in report["pillars"]], ["CH1", "CH2", "FACEBOOK", "INSTAGRAM", "CH3", "TRADING"])
        self.assertEqual(report["pillars"][0]["state"], "OWNER_PROTECTED_STATUS_ONLY")
        ch1 = report["ch1_existing_workflows"]
        self.assertEqual(ch1["scope"], "ALLOWLISTED_GITHUB_ACTIONS_RUN_METADATA_ONLY")
        self.assertFalse(ch1["workflow_source_read"])
        self.assertFalse(ch1["workflow_logs_or_artifacts_read"])
        self.assertFalse(ch1["workflow_execution_or_dispatch_attempted"])
        self.assertFalse(ch1["readiness_attested"])
        self.assertEqual(len(ch1["workflows"]), len(CH1_WORKFLOW_FILES))
        self.assertEqual(ch1["workflows"][0]["state"], "LATEST_RUN_SUCCESS")
        self.assertEqual(ch1["workflows"][0]["last_run"]["run_id"], "12345")
        self.assertEqual(ch1["workflows"][1]["state"], "UNKNOWN")
        self.assertEqual(report["pillars"][-1]["state"], "LOCKED_FINANCE_NO_AGENT_ACCESS")
        self.assertFalse(report["readiness_achieved"])
        self.assertEqual(report["retry_and_reconciliation"]["platform_publish_receipt_state"], "NOT_OBSERVED")
        self.assertFalse(report["retry_and_reconciliation"]["platform_publish_receipt_read"])
        self.assertFalse(report["retry_and_reconciliation"]["workflow_success_is_platform_receipt"])
        self.assertFalse(report["retry_and_reconciliation"]["blind_publish_retry"])
        self.assertFalse(report["storage"]["contains_secrets"])
        self.assertFalse(report["storage"]["contains_media"])
        summary = render_markdown(report)
        self.assertIn("not a 24/7 host heartbeat", summary)
        self.assertIn("Scheduled-heartbeat report gate: **PASS** · step exit code `0`", summary)
        self.assertIn("Existing CH1 workflows — read-only run metadata", summary)
        self.assertIn("Platform upload/post result: **NOT OBSERVED**", summary)
        self.assertIn("a successful GitHub run is not proof that an upload landed", summary)
        self.assertIn(CH1_WORKFLOW_FILES[0], summary)
        self.assertIn("does not read workflow source, logs, artifacts", summary)

    def test_ch1_metadata_is_allowlisted_and_malformed_values_fail_closed(self):
        hostile = _ch1_workflow_statuses()
        hostile[0]["state"] = "LATEST_RUN_SUCCESS"
        hostile[0]["last_run"]["conclusion"] = "failure"
        hostile[0]["run_url"] = "https://private-fixture-secret-marker"
        hostile[0]["logs"] = "private-fixture-secret-marker"
        report = build_report(_needs(), ch1_workflow_statuses=hostile, now=NOW)
        encoded = json.dumps(report)
        ch1 = report["ch1_existing_workflows"]
        self.assertEqual(ch1["workflows"][0]["state"], "UNKNOWN")
        self.assertNotIn("private-fixture-secret-marker", encoded)
        self.assertNotIn("run_url", encoded)
        self.assertFalse(ch1["readiness_attested"])

        malformed_state = _ch1_workflow_statuses()
        malformed_state[0]["state"] = []
        safe = build_report(_needs(), ch1_workflow_statuses=malformed_state, now=NOW)
        self.assertEqual(safe["ch1_existing_workflows"]["workflows"][0]["state"], "UNKNOWN")

    def test_ch3_prerequisite_hold_uses_a_fixed_allowlisted_state(self):
        needs = _needs()
        needs["ch3_preflight"]["outputs"]["state"] = "BLOCKED_CH3_PREREQUISITES"
        report = build_report(needs, now=NOW)
        ch3 = next(row for row in report["pillars"] if row["id"] == "CH3")
        self.assertEqual(ch3["state"], "BLOCKED_CH3_PREREQUISITES")
        self.assertFalse(report["readiness_achieved"])

    def test_publisher_code_and_authorization_states_are_distinct_and_allowlisted(self):
        cases = (
            ("facebook_preflight", "FACEBOOK", "BLOCKED_PUBLISHER_IMPLEMENTATION_MISSING"),
            ("facebook_preflight", "FACEBOOK", "BLOCKED_PUBLISHER_BINDING_OR_AUTHORIZATION"),
            ("facebook_preflight", "FACEBOOK", "BLOCKED_RUNTIME_NOT_ATTESTED"),
            ("instagram_preflight", "INSTAGRAM", "GATES_READY_PUBLISH_NOT_RUN"),
            ("ch3_preflight", "CH3", "BLOCKED_PUBLISHER_BINDING_OR_AUTHORIZATION"),
        )
        for job_name, pillar_id, state in cases:
            with self.subTest(pillar=pillar_id, state=state):
                needs = _needs()
                needs[job_name]["outputs"]["state"] = state
                report = build_report(needs, now=NOW)
                row = next(item for item in report["pillars"] if item["id"] == pillar_id)
                self.assertEqual(row["state"], state)

        stale_labels = (
            ("facebook_preflight", "BLOCKED_NO_FACEBOOK_PUBLISHER"),
            ("instagram_preflight", "BLOCKED_NO_INSTAGRAM_PUBLISHER"),
            ("ch3_preflight", "BLOCKED_NO_CH3_PUBLISHER"),
        )
        for job_name, state in stale_labels:
            with self.subTest(job=job_name, stale_state=state):
                needs = _needs()
                needs[job_name]["outputs"]["state"] = state
                report = build_report(needs, now=NOW)
                pillar_id = {"facebook_preflight": "FACEBOOK", "instagram_preflight": "INSTAGRAM", "ch3_preflight": "CH3"}[job_name]
                row = next(item for item in report["pillars"] if item["id"] == pillar_id)
                self.assertEqual(row["state"], "UNKNOWN")

    def test_failed_jobs_and_unrecognized_outputs_are_unknown_without_echoing_them(self):
        needs = _needs()
        needs["ch2_preflight"] = {
            "result": "failure",
            "outputs": {"state": "private-fixture-secret-marker"},
            "logs": "private-fixture-secret-marker",
        }
        report = build_report(needs, now=NOW)
        encoded = json.dumps(report)
        self.assertEqual(report["run"]["state"], "READ_ONLY_CHECKS_INCOMPLETE")
        ch2 = next(row for row in report["pillars"] if row["id"] == "CH2")
        self.assertEqual(ch2["state"], "UNKNOWN")
        self.assertEqual(ch2["job_result"], "failure")
        self.assertNotIn("private-fixture-secret-marker", encoded)

    def test_untrusted_heartbeat_payload_is_not_echoed_or_allowed_to_crash(self):
        heartbeat = {
            "schema": HEARTBEAT_SCHEMA,
            "state": "FRESH_SCHEDULED_RUN",
            "reason": "private-fixture-secret-marker",
            "last_scheduled_run": {
                "run_id": "../private-fixture-secret-marker",
                "completed_at_utc": "private-fixture-secret-marker",
                "conclusion": "success",
                "age_seconds": 10,
            },
            "max_age_hours": 18,
            "schedule_best_effort": True,
            "live_host_heartbeat_attested": False,
        }
        for malformed in (heartbeat, {**heartbeat, "state": []}):
            report = build_report(_needs(), heartbeat=malformed, now=NOW)
            self.assertEqual(report["health"]["github_schedule_heartbeat"]["state"], "UNKNOWN")
            self.assertNotIn("private-fixture-secret-marker", json.dumps(report))

        report = build_report(_needs(), heartbeat=heartbeat, now=NOW)
        report["health"]["report_step_gate"] = {
            "state": "private-fixture-secret-marker",
            "exit_code": [1],
        }
        summary = render_markdown(report)
        self.assertIn("Scheduled-heartbeat report gate: **UNKNOWN** · step exit code `UNKNOWN`", summary)
        self.assertNotIn("private-fixture-secret-marker", summary)

    def test_heartbeat_state_must_match_run_conclusion_age_and_timestamp(self):
        valid = select_latest_scheduled_run(
            {"workflow_runs": [{
                "id": 87, "event": "schedule", "head_branch": "main", "status": "completed",
                "conclusion": "success", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
            }]},
            branch="main", current_run_id="88", now=NOW,
        )
        forged = []
        wrong_state = json.loads(json.dumps(valid))
        wrong_state["state"] = "RECENT_SCHEDULED_RUN_FAILED"
        forged.append(wrong_state)
        wrong_conclusion = json.loads(json.dumps(valid))
        wrong_conclusion["last_scheduled_run"]["conclusion"] = "failure"
        forged.append(wrong_conclusion)
        stale_age_claim = json.loads(json.dumps(valid))
        stale_age_claim["last_scheduled_run"]["age_seconds"] = 19 * 3600
        forged.append(stale_age_claim)
        inconsistent_age = json.loads(json.dumps(valid))
        inconsistent_age["last_scheduled_run"]["age_seconds"] = 1
        forged.append(inconsistent_age)
        future_timestamp = json.loads(json.dumps(valid))
        future_timestamp["last_scheduled_run"]["completed_at_utc"] = "2026-11-30T13:00:00Z"
        forged.append(future_timestamp)

        for index, heartbeat in enumerate(forged):
            with self.subTest(case=index):
                report = build_report(_needs(), heartbeat=heartbeat, now=NOW)
                safe = report["health"]["github_schedule_heartbeat"]
                self.assertEqual(safe["state"], "UNKNOWN")
                self.assertFalse(safe["live_host_heartbeat_attested"])

    def test_schedule_health_exit_policy_fails_stale_but_allows_recovery(self):
        self.assertEqual(scheduled_heartbeat_exit_code("FRESH_SCHEDULED_RUN"), 0)
        self.assertEqual(scheduled_heartbeat_exit_code("NO_PRIOR_SCHEDULED_RUN"), 0)
        self.assertEqual(scheduled_heartbeat_exit_code("RECENT_SCHEDULED_RUN_FAILED"), 0)
        self.assertEqual(scheduled_heartbeat_exit_code("STALE_SCHEDULED_RUN"), 1)
        self.assertEqual(scheduled_heartbeat_exit_code("UNKNOWN"), 1)
        self.assertEqual(scheduled_heartbeat_exit_code({"state": "FRESH_SCHEDULED_RUN"}), 1)

        first_run = select_latest_scheduled_run(
            {"workflow_runs": []}, branch="main", current_run_id="7", now=NOW,
        )
        first_run_report = build_report(_needs(), heartbeat=first_run, now=NOW)
        self.assertEqual(first_run_report["health"]["report_step_gate"]["state"], "PASS")
        self.assertEqual(first_run_report["health"]["report_step_gate"]["exit_code"], 0)

        prior_failure = select_latest_scheduled_run(
            {"workflow_runs": [{
                "id": 6, "event": "schedule", "head_branch": "main", "status": "completed",
                "conclusion": "failure", "created_at": "2026-11-30T10:55:00Z", "updated_at": "2026-11-30T11:00:00Z",
            }]},
            branch="main", current_run_id="7", now=NOW,
        )
        recovery_report = build_report(_needs(), heartbeat=prior_failure, now=NOW)
        self.assertEqual(recovery_report["health"]["github_schedule_heartbeat"]["state"], "RECENT_SCHEDULED_RUN_FAILED")
        self.assertEqual(recovery_report["health"]["report_step_gate"]["state"], "PASS")
        self.assertEqual(recovery_report["health"]["report_step_gate"]["exit_code"], 0)

    def test_main_saves_report_then_fails_on_stale_or_unknown_heartbeat(self):
        now = datetime.now(timezone.utc)
        stale_time = (now - timedelta(hours=20)).replace(microsecond=0)
        created_at = (stale_time - timedelta(minutes=5)).isoformat().replace("+00:00", "Z")
        updated_at = stale_time.isoformat().replace("+00:00", "Z")
        stale = select_latest_scheduled_run(
            {"workflow_runs": [{
                "id": 99, "event": "schedule", "head_branch": "main", "status": "completed",
                "conclusion": "success", "created_at": created_at, "updated_at": updated_at,
            }]},
            branch="main", current_run_id="100", now=now,
        )
        unknown = {
            "schema": HEARTBEAT_SCHEMA,
            "state": "UNKNOWN",
            "reason": "unavailable",
            "last_scheduled_run": None,
            "max_age_hours": 18,
            "schedule_best_effort": True,
            "live_host_heartbeat_attested": False,
        }
        env_base = {
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_REF_NAME": "main",
            "GH_TOKEN": "fixture-token",
            "GITHUB_RUN_ID": "100",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_SHA": "a" * 40,
            "PILLAR_CONTROL_PLANE_NEEDS": json.dumps(_needs()),
        }
        for label, heartbeat, expected_state in (
            ("stale", stale, "STALE_SCHEDULED_RUN"),
            ("unavailable", unknown, "UNKNOWN"),
        ):
            with self.subTest(case=label):
                events: list[str] = []
                with tempfile.TemporaryDirectory() as tmp:
                    output = Path(tmp) / "report.json"
                    summary = Path(tmp) / "summary.md"
                    env = {**env_base, "GITHUB_STEP_SUMMARY": str(summary)}
                    stdout = io.StringIO()
                    with (
                        patch.dict("os.environ", env),
                        patch(
                            "scripts.pillar_control_plane_report.fetch_ch1_workflow_statuses",
                            side_effect=lambda *_args, **_kwargs: events.append("ch1") or [],
                        ),
                        patch(
                            "scripts.pillar_control_plane_report.fetch_latest_scheduled_heartbeat",
                            side_effect=lambda *_args, **_kwargs: events.append("heartbeat") or heartbeat,
                        ),
                        contextlib.redirect_stdout(stdout),
                    ):
                        result = main(["--output", str(output)])

                    self.assertEqual(result, 1)
                    stdout_text = stdout.getvalue()
                    self.assertEqual(json.loads(stdout_text)["report_step_gate"], "FAIL")
                    self.assertNotIn("fixture-token", stdout_text)
                    self.assertEqual(events, ["ch1", "heartbeat"])
                    report_text = output.read_text(encoding="utf-8")
                    self.assertNotIn("fixture-token", report_text)
                    report = json.loads(report_text)
                    self.assertEqual(report["run"]["state"], "READ_ONLY_CHECKS_COMPLETED")
                    self.assertEqual(report["health"]["github_schedule_heartbeat"]["state"], expected_state)
                    self.assertEqual(report["health"]["report_step_gate"], {
                        "state": "FAIL",
                        "exit_code": 1,
                        "failure_policy": "FAIL_ON_STALE_OR_UNKNOWN_HEARTBEAT",
                    })
                    summary_text = summary.read_text(encoding="utf-8")
                    self.assertNotIn("fixture-token", summary_text)
                    self.assertIn(expected_state, summary_text)
                    self.assertIn("Scheduled-heartbeat report gate: **FAIL** · step exit code `1`", summary_text)
                    self.assertIn("fails this report step after the report is saved", summary_text)
                    self.assertIn("sanitized artifact upload is still attempted", summary_text)

    def test_main_refuses_repository_report_output_before_metadata_fetch(self):
        repository = Path(__file__).resolve().parents[1]
        output = repository / f".one-roof-output-guard-{uuid.uuid4().hex}.json"
        self.assertFalse(output.exists())
        with (
            patch("scripts.pillar_control_plane_report.fetch_ch1_workflow_statuses") as ch1_fetch,
            patch("scripts.pillar_control_plane_report.fetch_latest_scheduled_heartbeat") as heartbeat_fetch,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as result:
                main(["--output", str(output)])
        self.assertEqual(result.exception.code, 2)
        ch1_fetch.assert_not_called()
        heartbeat_fetch.assert_not_called()
        self.assertFalse(output.exists())

    def test_main_skips_repo_or_colliding_step_summary_destinations(self):
        repository = Path(__file__).resolve().parents[1]
        unsafe_repo_summary = repository / f".one-roof-summary-guard-{uuid.uuid4().hex}.md"
        self.assertFalse(unsafe_repo_summary.exists())
        unknown = {
            "schema": HEARTBEAT_SCHEMA,
            "state": "UNKNOWN",
            "reason": "unavailable",
            "last_scheduled_run": None,
            "max_age_hours": 18,
            "schedule_best_effort": True,
            "live_host_heartbeat_attested": False,
        }
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.json"
            for summary_path in (unsafe_repo_summary, output):
                with self.subTest(summary_path=summary_path):
                    with (
                        patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary_path)}, clear=True),
                        patch("scripts.pillar_control_plane_report.fetch_ch1_workflow_statuses", return_value=[]),
                        patch("scripts.pillar_control_plane_report.fetch_latest_scheduled_heartbeat", return_value=unknown),
                        contextlib.redirect_stdout(io.StringIO()),
                    ):
                        self.assertEqual(main(["--output", str(output)]), 1)
                    self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["readiness_achieved"], False)
                    self.assertFalse(unsafe_repo_summary.exists())

    def test_direct_script_invocation_resolves_repo_imports_from_another_cwd(self):
        script = Path(__file__).resolve().parents[1] / "scripts/pillar_control_plane_report.py"
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "report.json"
            env = {
                "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            result = subprocess.run(
                [sys.executable, str(script), "--output", str(output)],
                cwd=tmp,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertTrue(output.is_file(), result.stdout + result.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["health"]["github_schedule_heartbeat"]["state"], "UNKNOWN")
            self.assertEqual(report["health"]["report_step_gate"]["state"], "FAIL")
            self.assertIn('"readiness_achieved": false', result.stdout)


if __name__ == "__main__":
    unittest.main()
