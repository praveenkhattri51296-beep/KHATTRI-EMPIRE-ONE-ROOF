"""Regression checks for the One Roof workflow's schedule and safety boundary."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_PATH = ROOT / ".github/workflows/non-ch1-channel-kit-operations.yml"
PIN_RE = re.compile(r"[a-f0-9]{40}\Z")
EXPECTED_JOBS = {
    "roof_audit",
    "ch1_status",
    "ch2_preflight",
    "facebook_preflight",
    "instagram_preflight",
    "ch3_preflight",
    "trading_lock",
    "report",
}
EXPECTED_JOB_PERMISSIONS = {
    "roof_audit": {"contents": "read"},
    "ch1_status": {},
    "ch2_preflight": {"contents": "read"},
    "facebook_preflight": {"contents": "read"},
    "instagram_preflight": {"contents": "read"},
    "ch3_preflight": {"contents": "read"},
    "trading_lock": {},
    "report": {"actions": "read", "contents": "read"},
}


def _job_blocks(text: str) -> dict[str, str]:
    """Extract top-level job blocks for fixed-source contract assertions."""
    lines = text.splitlines()
    try:
        jobs_header = lines.index("jobs:")
    except ValueError as exc:
        raise AssertionError("One Roof workflow is missing jobs:") from exc
    starts = [
        (index, match.group(1))
        for index, line in enumerate(lines[jobs_header + 1 :], jobs_header + 1)
        if (match := re.fullmatch(r"  ([a-z][a-z0-9_]*):", line))
    ]
    result: dict[str, str] = {}
    for position, (start, name) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        result[name] = "\n".join(lines[start:end])
    return result


def _job_permissions(block: str) -> dict[str, str]:
    lines = block.splitlines()
    headings = [index for index, line in enumerate(lines) if line.startswith("    permissions:")]
    if len(headings) != 1:
        raise AssertionError("Each job must declare exactly one permission boundary")
    heading = lines[headings[0]]
    inline = heading.partition(":")[2].strip()
    if inline == "{}":
        return {}
    if inline:
        raise AssertionError("Unexpected inline permissions mapping")

    result: dict[str, str] = {}
    for line in lines[headings[0] + 1 :]:
        if not line.startswith("      "):
            break
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"      ([a-z][a-z-]*): (read|write|none)", line)
        if not match or match.group(1) in result:
            raise AssertionError("Malformed or duplicate job permission")
        result[match.group(1)] = match.group(2)
    return result


class OneRoofWorkflowContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = WORKFLOW_PATH.read_text(encoding="utf-8")
        cls.jobs = _job_blocks(cls.raw)

    def test_only_best_effort_schedule_and_manual_dispatch_are_enabled(self):
        triggers = re.search(
            r"(?ms)^on:\n(?P<body>(?:[ ]{2,}[^\n]*\n|[ \t]*\n)*)",
            self.raw,
        )
        self.assertIsNotNone(triggers)
        body = triggers.group("body")
        trigger_names = re.findall(r"(?m)^  ([a-z][a-z0-9_-]*):", body)
        self.assertEqual(trigger_names, ["schedule", "workflow_dispatch"])
        self.assertIn('    - cron: "0 */6 * * *"', body)
        self.assertIn("  workflow_dispatch: {}", body)
        self.assertRegex(self.raw, r"(?m)^permissions: \{\}$")
        self.assertEqual(set(self.jobs), EXPECTED_JOBS)

    def test_every_job_has_only_its_exact_read_permissions(self):
        for name, expected in EXPECTED_JOB_PERMISSIONS.items():
            with self.subTest(job=name):
                block = self.jobs[name]
                self.assertEqual(_job_permissions(block), expected)
                self.assertRegex(block, r"(?m)^    runs-on: ubuntu-latest$")

    def test_actions_are_allowlisted_and_pinned_to_registry_shas(self):
        registry = json.loads((ROOT / "config/pipeline-registry.json").read_text(encoding="utf-8"))
        workflow_policy = registry.get("current_workflows", {}).get("non-ch1-channel-kit-operations.yml")
        self.assertIsInstance(workflow_policy, dict)
        self.assertEqual(workflow_policy.get("schedule"), "0 */6 * * *")
        self.assertIs(workflow_policy.get("external_publish"), False)
        self.assertIs(workflow_policy.get("destructive_actions"), False)
        pin_rows = registry.get("action_pins", {})
        expected_pins = {
            action: row.get("commit")
            for action, row in pin_rows.items()
            if isinstance(row, dict)
        }
        observed: list[str] = []
        for job_name, block in self.jobs.items():
            for uses in re.findall(r"(?m)^\s+(?:-\s+)?uses: ([^\s#]+)", block):
                action, separator, ref = uses.rpartition("@")
                self.assertTrue(separator, uses)
                self.assertRegex(ref, PIN_RE)
                self.assertIn(action, expected_pins)
                self.assertEqual(ref, expected_pins[action], uses)
                observed.append(action)
        self.assertEqual(set(observed), {
            "actions/checkout",
            "actions/setup-python",
            "actions/upload-artifact",
        })
        upload_pin = pin_rows["actions/upload-artifact"]
        self.assertEqual(upload_pin["release"], "v7.0.2")
        self.assertEqual(upload_pin["commit"], "cf430e030ddbb5b0abf93d22962f4752f3646cd9")
        self.assertEqual(upload_pin["runtime"], "node24")

    def test_ch1_and_trading_marker_jobs_have_no_code_or_credential_access(self):
        expected_markers = {
            "ch1_status": "OWNER_PROTECTED_STATUS_ONLY",
            "trading_lock": "LOCKED_FINANCE_NO_AGENT_ACCESS",
        }
        for name, marker in expected_markers.items():
            with self.subTest(job=name):
                block = self.jobs[name]
                self.assertEqual(_job_permissions(block), {})
                self.assertNotRegex(block, r"(?m)^\s+(?:-\s+)?uses:")
                self.assertIn(marker, block)

    def test_facebook_preflight_validates_the_separate_team_and_exact_release_contract(self):
        block = self.jobs["facebook_preflight"]
        self.assertIn('report = evaluate(Path.cwd(), channel="Facebook")', block)
        self.assertIn('report.get("contracts_valid") is not True', block)
        self.assertIn('"team_boundary": "FACEBOOK_TEAM_AND_TOOLCHAIN_SEPARATE_FROM_CH2"', block)
        self.assertIn('"source_boundary": "CH2_HASH_BOUND_RELEASE_ONLY"', block)
        self.assertIn('"publish_authorized": False', block)
        self.assertIn('"publishing_performed": False', block)
        self.assertNotIn("facebook_posting_automation", block)
        self.assertNotIn("Meta API", block)

    def test_publisher_entrypoints_are_not_mislabeled_as_missing(self):
        expected = {
            "facebook_preflight": "Facebook separate-team CH2-release preflight (publisher code; binding/authorization off)",
            "instagram_preflight": "Instagram independent-content preflight (publisher code; binding/authorization off)",
            "ch3_preflight": "CH3 independent research and fact-check preflight (publisher code; binding/authorization off)",
        }
        for job_name, title in expected.items():
            with self.subTest(job=job_name):
                block = self.jobs[job_name]
                self.assertIn(f"name: {title}", block)
                self.assertIn("from scripts.channel_kit_lane_gate import classify", block)
                self.assertIn('"publisher_entrypoint_present": publisher_entrypoint_present', block)
                self.assertIn('"publish_authorized": False', block)
                self.assertIn('"publishing_performed": False', block)
        self.assertNotIn("no Meta publisher", self.raw)
        self.assertNotIn("preflight (no publisher)", self.raw)
        for stale in (
            "BLOCKED_NO_FACEBOOK_PUBLISHER",
            "BLOCKED_NO_INSTAGRAM_PUBLISHER",
            "BLOCKED_NO_CH3_PUBLISHER",
        ):
            self.assertNotIn(stale, self.raw)

    def test_expected_ch2_holds_are_reported_without_failing_the_workflow_job(self):
        block = self.jobs["ch2_preflight"]
        self.assertIn("from scripts.ch2_control_gate import evaluate as evaluate_control", block)
        self.assertIn("from scripts.ch2_publish_authority_gate import evaluate as evaluate_publish", block)
        self.assertIn("from scripts.channel_kit_operations_gate import evaluate as evaluate_kits", block)
        self.assertIn('control.get("overall") not in {"READY", "BLOCKED"}', block)
        self.assertIn('authority.get("publish_authorized") is not False', block)
        self.assertIn('authority.get("publishing_performed") is not False', block)
        self.assertIn('"publisher_adapter_code_present": (root / "scripts/ch2_youtube_publish.py").is_file()', block)
        self.assertIn('state = "GATES_READY_PUBLISH_NOT_RUN" if row.get("state") == "READY" else "BLOCKED"', block)
        self.assertNotIn("python3 scripts/ch2_control_gate.py", block)
        self.assertNotIn("python3 scripts/ch2_publish_authority_gate.py", block)

    def test_report_runs_after_all_lanes_and_uploads_only_short_lived_json(self):
        report = self.jobs["report"]
        self.assertIn("    if: ${{ always() }}", report)
        needs = re.search(r"(?m)^    needs:\n((?:      - [a-z][a-z0-9_]*\n)+)", report)
        self.assertIsNotNone(needs)
        needed_jobs = set(re.findall(r"      - ([a-z][a-z0-9_]*)", needs.group(1)))
        self.assertEqual(needed_jobs, EXPECTED_JOBS - {"report"})
        self.assertEqual(_job_permissions(report), {"actions": "read", "contents": "read"})
        self.assertEqual(len(re.findall(r"(?m)^[ ]+GH_TOKEN:", report)), 1)
        self.assertEqual(len(re.findall(r"(?m)^[ ]+PILLAR_CONTROL_PLANE_NEEDS:", report)), 1)
        self.assertNotRegex(report, r"(?m)^      (?:GH_TOKEN|PILLAR_CONTROL_PLANE_NEEDS):")
        self.assertRegex(report, r"(?m)^          GH_TOKEN: \$\{\{ github\.token \}\}$")
        self.assertRegex(report, r"(?m)^          PILLAR_CONTROL_PLANE_NEEDS: \$\{\{ toJSON\(needs\) \}\}$")
        self.assertIn(
            '        run: python3 scripts/pillar_control_plane_report.py --output "$RUNNER_TEMP/pillar-control-plane-report.json"',
            report,
        )
        self.assertNotRegex(report, r"(?m)^\s+continue-on-error:\s*true$")

        artifacts = re.findall(r"(?m)^\s+(?:-\s+)?uses: (actions/upload-artifact@[^\s#]+)$", report)
        self.assertEqual(len(artifacts), 1)
        self.assertIn("        if: ${{ always() }}", report)
        self.assertIn("          path: ${{ runner.temp }}/pillar-control-plane-report.json", report)
        self.assertIn("          retention-days: 14", report)
        self.assertIn("          if-no-files-found: error", report)

    def test_no_unscoped_secrets_or_self_hosted_runner_are_configured(self):
        self.assertNotRegex(self.raw, r"\$\{\{\s*secrets(?:\.|\s)")
        self.assertNotIn("self-hosted", self.raw.casefold())
        self.assertIn("  cancel-in-progress: false", self.raw)

    def test_missed_publish_recovery_never_blindly_retries(self):
        guide = (ROOT / "docs/MASTER-CONTROL-PANEL.md").read_text(encoding="utf-8")
        self.assertIn("Never blindly retry a publisher", guide)
        self.assertIn("UNKNOWN / RECONCILIATION_REQUIRED", guide)
        self.assertIn("One Roof runs local contract checks and reads allowlisted GitHub run metadata", guide)
        self.assertIn("cannot confirm a video or post was published", guide)
        self.assertIn("Future-dated or internally inconsistent timestamps fail closed as `UNKNOWN`", guide)
        self.assertIn("`RECENT_SCHEDULED_RUN_FAILED` | `PASS` / exit 0", guide)
        self.assertIn("`STALE_SCHEDULED_RUN` | `FAIL` / exit 1", guide)
        self.assertIn("`UNKNOWN` | `FAIL` / exit 1", guide)
        self.assertIn("Publisher ledger (local, not wired)", guide)
        self.assertIn("does not grant publishing authority", guide)
        self.assertIn("not that a missed upload was recovered", guide)
        self.assertIn("Five fixed workflow filenames plus allowlisted GitHub run metadata only", guide)
        self.assertIn("both files are present in this checkout", guide)
        self.assertIn("One Roof does not call or dispatch either workflow", guide)
        self.assertNotIn("workflow sources are not in this checkout", guide)
        self.assertIn("Facebook has its own kit, tools, and production team", guide)
        self.assertIn("separately released CH2 source assets", guide)
        self.assertIn("Instagram has independent content and no cross-pillar inputs", guide)
        self.assertIn("Facebook's separate team may consume only the exact CH2 assets covered by a release receipt", guide)
        self.assertIn("The receipt writer is not implemented and no release receipt currently exists", guide)
        self.assertIn("A valid release would still grant no Facebook publishing authority", guide)


if __name__ == "__main__":
    unittest.main()
