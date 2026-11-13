import json
import tempfile
import unittest
from pathlib import Path

from scripts.ch1_policy_result import (
    DiagnosticResultError,
    OWNER_STATEMENT,
    build_receipt,
    parse_output,
    validate_receipt,
    verify,
)

VALID_OUTPUT = """CMD_DIAGNOSTIC_LAUNCHED=YES
POWERSHELL_PRESENT=YES
MACHINE_POWERSHELL_POLICY=NOT_SET_OR_NOT_VISIBLE
USER_POWERSHELL_POLICY=SET_AND_VISIBLE
APPLOCKER_SERVICE_QUERY=AVAILABLE
WDAC_POLICY_FILE=NOT_OBSERVED
POWERSHELL_INVOKED=NO
EXECUTION_POLICY_BYPASS=NO
OAUTH_STARTED=NO
NETWORK_REQUESTS=NO
FILES_WRITTEN=NO
TASKS_CHANGED=NO
CHANNEL_WRITES=NO
ADMIN_REQUIRED=NO
"""


class Ch1PolicyResultTests(unittest.TestCase):
    def test_exact_output_becomes_privacy_minimal_non_control_receipt(self):
        rows = parse_output(VALID_OUTPUT)
        receipt = build_receipt(rows, observed_at="2026-11-13T00:00:00Z")
        self.assertFalse(validate_receipt(receipt))
        self.assertEqual(set(receipt), {
            "schema", "observed_at", "cmd_diagnostic_launched", "powershell_present",
            "machine_powershell_policy", "user_powershell_policy",
            "applocker_service_query", "wdac_policy_file", "owner_statement",
        })
        self.assertEqual(receipt["owner_statement"], OWNER_STATEMENT)
        self.assertNotIn("username", json.dumps(receipt).lower())
        self.assertNotIn("path", json.dumps(receipt).lower())
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "result.json"
            path.write_text(json.dumps(receipt), encoding="utf-8")
            report, code = verify(path)
        self.assertEqual(code, 0)
        self.assertEqual(report["state"], "PASS_PRIVACY_MINIMAL_DIAGNOSTIC_ONLY")
        self.assertFalse(report["proves_channel_control"])

    def test_missing_result_is_pending_not_fabricated(self):
        with tempfile.TemporaryDirectory() as temp:
            report, code = verify(Path(temp) / "missing.json")
        self.assertEqual(code, 0)
        self.assertEqual(report["state"], "PENDING_OWNER_RUN")
        self.assertFalse(report["present"])
        self.assertFalse(report["proves_channel_control"])

    def test_unexpected_private_or_unsafe_rows_are_rejected(self):
        for extra in (
            "USERNAME=owner\n",
            "TOKEN=secret\n",
            "OAUTH_STARTED=YES\n",
            "FILES_WRITTEN=YES\n",
            "POWERSHELL_PRESENT=YES\n",
            "not-a-key-value-line\n",
        ):
            with self.subTest(extra=extra):
                with self.assertRaises(DiagnosticResultError):
                    parse_output(VALID_OUTPUT + extra)

    def test_receipt_with_extra_field_or_owner_statement_drift_is_blocked(self):
        receipt = build_receipt(parse_output(VALID_OUTPUT), observed_at="2026-11-13T00:00:00Z")
        receipt["username"] = "private"
        self.assertIn("receipt fields are incomplete or unexpected", validate_receipt(receipt))
        del receipt["username"]
        receipt["owner_statement"] = "automatic"
        self.assertIn("exact owner run statement is missing", validate_receipt(receipt))


if __name__ == "__main__":
    unittest.main()
