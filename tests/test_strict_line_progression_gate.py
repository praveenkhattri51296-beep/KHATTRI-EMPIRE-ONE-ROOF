import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import strict_line_progression_gate

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts/strict_line_progression_gate.py"
CONTRACT = ROOT / "config/strict-line-progression.json"


class StrictLineProgressionGateTests(unittest.TestCase):
    def test_ch1_remains_active_and_laptop_precedes_ch2(self):
        result = subprocess.run(["python3", str(GATE)], cwd=ROOT, capture_output=True, text=True)
        self.assertIn(result.returncode, (0, 1), result.stdout + result.stderr)
        report = json.loads(result.stdout)
        if result.returncode:
            self.assertTrue(report["failures"])
        else:
            self.assertFalse(report["failures"])
        self.assertEqual(report["active_line"], 1)
        self.assertEqual(report["active_name"], "CH1 Owner Control")
        self.assertIn(report["ch1_receipt_state"], ("PENDING_OWNER_RECEIPT", "PENDING_INDEPENDENT_CHANNEL_ID_PIN", "VERIFIED_READ_ONLY_OWNER_CONTROL"))
        self.assertFalse(report["line_2_active"])
        self.assertTrue(report["laptop_before_ch2"])
        evidence = report["derived_evidence"][0]
        expected = "VERIFIED" if report["ch1_receipt_state"] == "VERIFIED_READ_ONLY_OWNER_CONTROL" else "PENDING_EXTERNAL_EVIDENCE"
        self.assertEqual(evidence["state"], expected)
        self.assertEqual(evidence["requirement_id"], "CH1-L1-READ-ONLY-RECEIPT")
        self.assertEqual(evidence["ci_result"], "NOT_OBSERVED_BY_THIS_GATE")
        self.assertRegex(evidence["progression_contract_sha256"], r"^[a-f0-9]{64}$")
        self.assertRegex(evidence["receipt_contract_sha256"], r"^[a-f0-9]{64}$")
        self.assertRegex(evidence["source_commit"], r"^[a-f0-9]{40}$")
        self.assertTrue(evidence["evaluated_at_utc"])
        self.assertIn("not the complete CH1 Line 1 lock", evidence["scope"])
        self.assertEqual(report["ch1_subline_mapping"]["state"], "PENDING_OWNER_CANON")
        self.assertIs(report["ch1_subline_mapping"]["progression_permitted"], False)
        self.assertEqual(json.loads((ROOT / 'config/ch1-subline-canon.json').read_text())['line_requirements'],
                         ['REPOSITORY_RECEIPT_LOCK_READ_ONLY', None, None, None, None])
        self.assertNotRegex(result.stdout, r"UC[A-Za-z0-9_-]{22}")

    def test_sequence_drift_reports_blocker_without_crashing(self):
        board = json.loads((ROOT / "config/ultimate-master-workboard.json").read_text(encoding="utf-8"))
        original = board["work_lines"]
        for variant in (original[:-2] + original[-1:], original[:-1], original[:-2] + original[-2:][::-1], original + [original[-2]]):
            with self.subTest(names=[row["name"] for row in variant]), tempfile.TemporaryDirectory() as temp:
                board_path = Path(temp) / "board.json"
                board_path.write_text(json.dumps({**board, "work_lines": variant}), encoding="utf-8")
                output = io.StringIO()
                with patch.object(strict_line_progression_gate, "BOARD", board_path), contextlib.redirect_stdout(output):
                    result = strict_line_progression_gate.main()
                report = json.loads(output.getvalue())
                self.assertEqual(result, 1)
                self.assertFalse(report["ok"])
                self.assertFalse(report["laptop_before_ch2"])
                self.assertIn("parent line sequence drift", report["failures"])
                self.assertIn("laptop line is missing, duplicated, or not before CH2", report["failures"])
                self.assertFalse(report["line_2_active"])

    def test_evidence_view_handles_pending_and_invalid_receipt_without_claiming_verification(self):
        actual_run = subprocess.run
        for receipt_output, exit_code, expected in [
            ('{"state":"PENDING_OWNER_RECEIPT","present":false}', 0, 'PENDING_EXTERNAL_EVIDENCE'),
            ('{"state":"VERIFIED_READ_ONLY_OWNER_CONTROL","state":"PENDING_OWNER_RECEIPT","present":true}', 0, 'BLOCKED'),
            ('{"state":"BLOCKED","present":true}', 1, 'BLOCKED'),
        ]:
            with self.subTest(expected=expected):
                def run(args, **kwargs):
                    if any(str(arg).endswith('ch1_owner_receipt_gate.py') for arg in args):
                        return subprocess.CompletedProcess(args, exit_code, stdout=receipt_output, stderr='')
                    return actual_run(args, **kwargs)
                output = io.StringIO()
                with patch.object(strict_line_progression_gate.subprocess, 'run', side_effect=run), contextlib.redirect_stdout(output):
                    result = strict_line_progression_gate.main()
                report = json.loads(output.getvalue())
                self.assertEqual(report['derived_evidence'][0]['state'], expected)
                self.assertEqual(result, 0 if not report['failures'] else 1)
                if report['failures']:
                    self.assertTrue(report['failures'])
                self.assertFalse(report['line_2_active'])

    def test_matching_contract_and_board_sequence_drift_still_blocks(self):
        contract = json.loads(CONTRACT.read_text())
        board = json.loads((ROOT / 'config/ultimate-master-workboard.json').read_text())
        contract['sequence'][1:3] = reversed(contract['sequence'][1:3])
        board['work_lines'][1:3] = reversed(board['work_lines'][1:3])
        with tempfile.TemporaryDirectory() as temp:
            cp, bp = Path(temp)/'contract.json', Path(temp)/'board.json'
            cp.write_text(json.dumps(contract)); bp.write_text(json.dumps(board))
            output = io.StringIO()
            with patch.object(strict_line_progression_gate, 'CONTRACT', cp), patch.object(strict_line_progression_gate, 'BOARD', bp), contextlib.redirect_stdout(output):
                result = strict_line_progression_gate.main()
            self.assertEqual(result, 1)
            self.assertIn('parent line sequence drift', json.loads(output.getvalue())['failures'])

    def test_missing_boundaries_duplicate_keys_and_boolean_active_line_block(self):
        original = json.loads(CONTRACT.read_text())
        with tempfile.TemporaryDirectory() as temp:
            cp = Path(temp)/'contract.json'
            missing = json.loads(json.dumps(original)); missing['boundaries'].pop('publish')
            boolean = json.loads(json.dumps(original)); boolean['active_line'] = True
            variants = [(json.dumps(missing), 'strict progression boundary drift'),
                        (json.dumps(boolean), 'active line skipped CH1'),
                        ('{"active_line": 1, "active_line": 2}', 'progression input unreadable, invalid or has duplicate JSON object members'),
                        ('[]', 'progression input unreadable, invalid or has duplicate JSON object members')]
            for raw, expected in variants:
                with self.subTest(expected=expected):
                    cp.write_text(raw); output = io.StringIO()
                    with patch.object(strict_line_progression_gate, 'CONTRACT', cp), contextlib.redirect_stdout(output):
                        result = strict_line_progression_gate.main()
                    report = json.loads(output.getvalue())
                    self.assertEqual(result, 1); self.assertFalse(report['ok']); self.assertIn(expected, report['failures']); self.assertFalse(report['line_2_active'])

    def test_subline_canon_drift_and_invalid_inputs_fail_closed(self):
        original = (ROOT / 'config/ch1-subline-canon.json').read_text(encoding='utf-8')
        for kind in ('forged', 'mapping', 'extra', 'duplicate', 'missing'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'canon.json'
                data = json.loads(original)
                if kind == 'forged': data['state'] = 'OWNER_CONFIRMED'
                if kind == 'mapping': data['line_requirements'][1] = 'assumed audit'
                if kind == 'extra': data['unreviewed'] = True
                if kind != 'missing':
                    path.write_text('{"state":"a","state":"b"}' if kind == 'duplicate' else json.dumps(data), encoding='utf-8')
                output = io.StringIO()
                with patch.object(strict_line_progression_gate, 'CH1_CANON', path), contextlib.redirect_stdout(output):
                    result = strict_line_progression_gate.main()
                self.assertEqual(result, 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])

    def test_golu_and_future_instagram_are_preserved_not_activated(self):
        contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
        self.assertEqual(contract["ch2_preservation"]["golu_identity_voice_id"], "voice-46")
        self.assertFalse(contract["ch2_preservation"]["golu_exact_take_locked"])
        self.assertFalse(contract["ch2_preservation"]["automatic_voice_selection"])
        instagram = contract["future_intake"]["instagram"]
        self.assertEqual(instagram["state"], "RESERVED_PENDING_OWNER_CONCEPT")
        self.assertFalse(instagram["active_work_line"])
        self.assertFalse(instagram["automatic_action_allowed"])
        trading = contract["future_intake"]["trading"]
        self.assertEqual(trading["state"], "RESERVED_PENDING_OWNER_CONCEPT")
        self.assertFalse(trading["active_work_line"])
        self.assertFalse(trading["automatic_action_allowed"])
        self.assertTrue(all(value is False for value in contract["boundaries"].values()))


if __name__ == "__main__":
    unittest.main()
