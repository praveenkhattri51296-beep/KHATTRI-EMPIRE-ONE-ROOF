from __future__ import annotations

import json
import unittest
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock

from scripts.ch1_workflow_status import (
    CH1_STATUS_SCHEMA,
    CH1_WORKFLOW_FILES,
    MAX_API_RESPONSE_BYTES,
    fetch_ch1_workflow_statuses,
    sanitize_ch1_workflow_statuses,
    select_latest_workflow_run,
)


NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def _run(
    run_id: int,
    *,
    branch: str = "main",
    created: str = "2026-11-30T10:00:00Z",
    updated: str = "2026-11-30T10:05:00Z",
    status: str = "completed",
    conclusion: str | None = "success",
    event: str = "schedule",
    **extra,
):
    return {
        "id": run_id,
        "head_branch": branch,
        "created_at": created,
        "updated_at": updated,
        "status": status,
        "conclusion": conclusion,
        "event": event,
        **extra,
    }


class Ch1WorkflowStatusTests(unittest.TestCase):
    def test_selects_newest_main_run_and_drops_all_unapproved_api_fields(self):
        payload = {
            "workflow_runs": [
                _run(12, created="2026-11-30T09:00:00Z", updated="2026-11-30T09:05:00Z"),
                _run(
                    14,
                    created="2026-11-30T11:00:00Z",
                    updated="2026-11-30T11:20:00Z",
                    status="in_progress",
                    conclusion=None,
                    run_name="private-fixture-secret-marker",
                    path="private-fixture-secret-marker",
                    head_commit={"message": "private-fixture-secret-marker"},
                ),
                _run(
                    99,
                    branch="feature/private",
                    created="2026-11-30T11:50:00Z",
                    updated="2026-11-30T11:55:00Z",
                    conclusion="failure",
                ),
            ]
        }
        status = select_latest_workflow_run(payload, CH1_WORKFLOW_FILES[1], now=NOW)
        self.assertEqual(status["schema"], CH1_STATUS_SCHEMA)
        self.assertEqual(status["workflow_file"], CH1_WORKFLOW_FILES[1])
        self.assertEqual(status["state"], "LATEST_RUN_ACTIVE")
        self.assertEqual(status["last_run"]["run_id"], "14")
        self.assertEqual(status["last_run"]["event"], "schedule")
        self.assertEqual(status["last_run"]["status"], "in_progress")
        self.assertEqual(status["last_run"]["age_seconds"], 2400)
        encoded = json.dumps(status)
        self.assertNotIn("private-fixture-secret-marker", encoded)
        self.assertNotIn("head_branch", encoded)
        self.assertNotIn("head_commit", encoded)
        self.assertFalse(status["readiness_attested"])

    def test_completion_outcomes_are_classified_without_treating_success_as_readiness(self):
        fixtures = [
            ("success", "LATEST_RUN_SUCCESS"),
            ("failure", "LATEST_RUN_NOT_SUCCESS"),
            ("timed_out", "LATEST_RUN_NOT_SUCCESS"),
            ("cancelled", "LATEST_RUN_NEUTRAL"),
            ("skipped", "LATEST_RUN_NEUTRAL"),
        ]
        for conclusion, expected_state in fixtures:
            with self.subTest(conclusion=conclusion):
                status = select_latest_workflow_run(
                    {"workflow_runs": [_run(25, conclusion=conclusion)]},
                    CH1_WORKFLOW_FILES[0],
                    now=NOW,
                )
                self.assertEqual(status["state"], expected_state)
                self.assertFalse(status["readiness_attested"])

    def test_missing_malformed_and_future_runs_fail_closed(self):
        cases = (
            ({"workflow_runs": []}, "NO_DEFAULT_BRANCH_RUN", "no_default_branch_run"),
            ({"workflow_runs": [_run(1, branch="feature") ]}, "NO_DEFAULT_BRANCH_RUN", "no_default_branch_run"),
            ({"workflow_runs": [_run(1, created="2026-11-30T13:00:00Z", updated="2026-11-30T13:01:00Z")]}, "UNKNOWN", "invalid_response"),
            ({"workflow_runs": [_run(1, status="completed", conclusion=None)]}, "UNKNOWN", "invalid_response"),
            ({"workflow_runs": [_run(1, created="2000-01-01T00:00:00Z", updated="2026-11-30T11:00:00Z")]}, "UNKNOWN", "invalid_response"),
            ({"workflow_runs": "not-a-list"}, "UNKNOWN", "invalid_response"),
        )
        for payload, expected_state, expected_reason in cases:
            with self.subTest(payload=payload):
                status = select_latest_workflow_run(payload, CH1_WORKFLOW_FILES[0], now=NOW)
                self.assertEqual(status["state"], expected_state)
                self.assertEqual(status["reason"], expected_reason)
                self.assertIsNone(status["last_run"])
        with self.assertRaises(ValueError):
            select_latest_workflow_run({"workflow_runs": []}, "ch1-unapproved.yml", now=NOW)

    def test_sanitizer_outputs_exact_allowlist_and_rederives_run_state(self):
        valid = select_latest_workflow_run(
            {"workflow_runs": [_run(25, conclusion="failure")]},
            CH1_WORKFLOW_FILES[0],
            now=NOW,
        )
        forged = {
            **valid,
            "state": "LATEST_RUN_SUCCESS",
            "workflow_url": "https://private-fixture-secret-marker",
            "logs": "private-fixture-secret-marker",
        }
        result = sanitize_ch1_workflow_statuses([forged, {"workflow_file": "ch1-extra.yml"}], now=NOW)
        self.assertEqual([row["workflow_file"] for row in result], list(CH1_WORKFLOW_FILES))
        self.assertEqual(result[0]["state"], "UNKNOWN")
        self.assertEqual(result[1]["state"], "UNKNOWN")
        self.assertNotIn("private-fixture-secret-marker", json.dumps(result))
        self.assertNotIn("workflow_url", json.dumps(result))

        malformed = {**valid, "state": []}
        safe = sanitize_ch1_workflow_statuses([malformed], now=NOW)
        self.assertTrue(all(row["state"] == "UNKNOWN" for row in safe))

    def test_non_main_branch_missing_token_and_invalid_repo_make_no_requests(self):
        opener = Mock(side_effect=AssertionError("unexpected API access"))
        not_main = fetch_ch1_workflow_statuses("owner/repo", "feature", "fixture-token", now=NOW, opener=opener)
        self.assertTrue(all(row["state"] == "NOT_QUERIED" for row in not_main))
        self.assertTrue(all(row["reason"] == "not_default_branch" for row in not_main))

        no_token = fetch_ch1_workflow_statuses("owner/repo", "main", "", now=NOW, opener=opener)
        self.assertTrue(all(row["state"] == "UNKNOWN" for row in no_token))
        self.assertTrue(all(row["reason"] == "no_token" for row in no_token))

        invalid_repo = fetch_ch1_workflow_statuses("owner/../repo", "main", "fixture-token", now=NOW, opener=opener)
        self.assertTrue(all(row["state"] == "UNKNOWN" for row in invalid_repo))
        opener.assert_not_called()

    def test_fetch_uses_only_the_allowlisted_get_metadata_endpoints(self):
        class FakeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, limit):
                self.limit = limit
                payload = {"workflow_runs": [_run(
                    2468,
                    created="2026-11-30T10:00:00Z",
                    updated="2026-11-30T11:00:00Z",
                    conclusion="success",
                    run_name="private-fixture-secret-marker",
                    run_url="https://private-fixture-secret-marker",
                    head_commit={"message": "private-fixture-secret-marker"},
                )]}
                return json.dumps(payload).encode("utf-8")

        class FakeOpener:
            def __init__(self):
                self.requests = []
                self.timeouts = []

            def open(self, request, *, timeout):
                self.requests.append(request)
                self.timeouts.append(timeout)
                return FakeResponse()

        opener = FakeOpener()
        rows = fetch_ch1_workflow_statuses(
            "owner/repo", "main", "fixture-token-not-a-secret", now=NOW, opener=opener,
        )
        expected = len(CH1_WORKFLOW_FILES)
        self.assertEqual(len(rows), expected)
        self.assertTrue(all(row["state"] == "LATEST_RUN_SUCCESS" for row in rows))
        self.assertEqual(len(opener.requests), expected)
        self.assertEqual(opener.timeouts, [10] * expected)
        for request, workflow_file in zip(opener.requests, CH1_WORKFLOW_FILES, strict=True):
            parsed = urlparse(request.full_url)
            self.assertEqual(parsed.scheme, "https")
            self.assertEqual(parsed.netloc, "api.github.com")
            self.assertEqual(parsed.path, f"/repos/owner/repo/actions/workflows/{workflow_file}/runs")
            self.assertEqual(parse_qs(parsed.query), {"branch": ["main"], "per_page": ["20"]})
            self.assertEqual(request.get_method(), "GET")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture-token-not-a-secret")
        encoded = json.dumps(rows)
        self.assertNotIn("fixture-token-not-a-secret", encoded)
        self.assertNotIn("private-fixture-secret-marker", encoded)
        self.assertNotIn("run_url", encoded)

    def test_fetch_rejects_provider_run_timestamps_ahead_of_evaluation_clock(self):
        class FutureResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, _limit):
                return json.dumps({"workflow_runs": [_run(
                    9876,
                    created="2026-12-01T00:00:00Z",
                    updated="2026-12-01T00:01:00Z",
                )]}).encode("utf-8")

        class FutureOpener:
            def open(self, _request, *, timeout):
                self.timeout = timeout
                return FutureResponse()

        opener = FutureOpener()
        rows = fetch_ch1_workflow_statuses(
            "owner/repo", "main", "fixture-token", now=NOW, opener=opener,
        )
        self.assertEqual(opener.timeout, 10)
        self.assertEqual(len(rows), len(CH1_WORKFLOW_FILES))
        self.assertTrue(all(row["state"] == "UNKNOWN" for row in rows))
        self.assertTrue(all(row["reason"] == "invalid_response" for row in rows))
        self.assertTrue(all(row["last_run"] is None for row in rows))

    def test_oversized_api_responses_are_rejected_without_parsing(self):
        class LargeResponse:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, limit):
                self.limit = limit
                return b"x" * limit

        class LargeOpener:
            def __init__(self):
                self.limits = []

            def open(self, _request, *, timeout):
                response = LargeResponse()
                self.limits.append((response, timeout))
                return response

        opener = LargeOpener()
        rows = fetch_ch1_workflow_statuses(
            "owner/repo", "main", "fixture-token", now=NOW, opener=opener,
        )
        self.assertEqual(len(opener.limits), len(CH1_WORKFLOW_FILES))
        self.assertTrue(all(response.limit == MAX_API_RESPONSE_BYTES + 1 for response, _ in opener.limits))
        self.assertTrue(all(timeout == 10 for _, timeout in opener.limits))
        self.assertTrue(all(row["state"] == "UNKNOWN" for row in rows))
        self.assertTrue(all(row["reason"] == "invalid_response" for row in rows))

    def test_api_errors_are_sanitized_and_do_not_echo_provider_text(self):
        marker = "private-fixture-secret-marker"

        class BrokenOpener:
            def open(self, _request, *, timeout):
                raise RuntimeError(marker)

        rows = fetch_ch1_workflow_statuses(
            "owner/repo", "main", "fixture-token", now=NOW, opener=BrokenOpener(),
        )
        self.assertEqual(len(rows), len(CH1_WORKFLOW_FILES))
        self.assertTrue(all(row["state"] == "UNKNOWN" for row in rows))
        self.assertTrue(all(row["reason"] == "unavailable" for row in rows))
        self.assertNotIn(marker, json.dumps(rows))
        self.assertEqual(MAX_API_RESPONSE_BYTES, 512_000)


ROOT_DIR = Path(__file__).resolve().parent.parent
MODULE_PATH = ROOT_DIR / "scripts" / "ch1_workflow_status.py"


class CliEntryPointTests(unittest.TestCase):
    """The score script runs this file as a subprocess, so it must print JSON.

    Before this existed the module was library-only: the subprocess produced no
    output, `overall_empire_score.py` found no `{`, and CH1's script stage was
    scored false for a reason that had nothing to do with the channel.
    """

    def _run(self, env):
        import os
        import subprocess
        import sys
        base = {k: v for k, v in os.environ.items() if k not in {
            "GH_TOKEN", "GITHUB_TOKEN", "GITHUB_REPOSITORY"}}
        base.update(env)
        return subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH)],
            capture_output=True, text=True, timeout=120, env=base)

    def test_no_token_prints_json_but_never_claims_an_observation(self):
        done = self._run({"GITHUB_REPOSITORY": "owner/repo"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("{", done.stdout)
        payload = json.loads(done.stdout[done.stdout.find("{"):])
        self.assertIs(payload["observed_any_run"], False)
        self.assertNotIn("schema", payload)
        self.assertEqual(len(payload["rows"]), len(CH1_WORKFLOW_FILES))
        for row in payload["rows"]:
            self.assertIn(row["state"], ("UNKNOWN", "NOT_QUERIED"))

    def test_an_absent_repository_is_reported_as_unobserved(self):
        done = self._run({})
        payload = json.loads(done.stdout[done.stdout.find("{"):])
        self.assertIs(payload["observed_any_run"], False)
        self.assertEqual(payload["repository"], "")


if __name__ == "__main__":
    unittest.main()
