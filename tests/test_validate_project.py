import contextlib
import io
import json
import re
import shlex
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import validate_project

ROOT = Path(__file__).resolve().parents[1]


class ProjectValidationTests(unittest.TestCase):
    def test_local_steps_cover_workflow_python_commands_in_order(self):
        workflow = (ROOT / '.github/workflows/control-plane.yml').read_text()
        expected = []
        for line in workflow.splitlines():
            match = re.match(r'^\s*(?:run:\s*)?python\s+(.+)$', line)
            if match:
                args = shlex.split(match.group(1))
                if args[:2] == ['-m', 'unittest']:
                    self.assertEqual(args[2:], ['discover', '-s', 'tests', '-v', '>', '$test_log', '2>&1'])
                    args = args[:6]  # CI captures the log; the local runner hashes output.
                elif args[0] == 'scripts/status_proof_manifest.py':
                    self.assertEqual(args[1:], ['--output', '${RUNNER_TEMP}/status-proof-manifest.json'])
                    args = [args[0], '--verify']  # do not write a CI artifact locally
                expected.append(args)
        actual = [args for _, args in validate_project.STEPS]
        self.assertEqual(actual, expected)
        self.assertEqual(len({name for name, _ in validate_project.STEPS}), len(validate_project.STEPS))

    def test_dirty_tracked_tree_blocks_before_clone(self):
        values = [
            subprocess.CompletedProcess([], 0, stdout='a' * 40 + '\n', stderr=''),
            subprocess.CompletedProcess([], 0, stdout=' M some-tracked-file\n', stderr=''),
            subprocess.CompletedProcess([], 0, stdout=b'', stderr=b''),
        ]
        output = io.StringIO()
        with patch.dict(validate_project.os.environ, {'CONTROL_PLANE_STOP': ''}), \
             patch.object(validate_project.subprocess, 'run', side_effect=values) as run, \
             patch.object(validate_project, 'run_command') as command, contextlib.redirect_stdout(output):
            self.assertEqual(validate_project.main(), 1)
        self.assertEqual(run.call_count, 3)
        command.assert_not_called()
        self.assertIn('tracked changes', json.loads(output.getvalue())['failure'])
        self.assertNotIn('some-tracked-file', output.getvalue())

    def test_kill_switch_blocks_before_any_process(self):
        with patch.dict(validate_project.os.environ, {'CONTROL_PLANE_STOP': 'YES'}), \
             patch.object(validate_project.subprocess, 'run') as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(validate_project.main(), 1)
        run.assert_not_called()

    def test_failure_diagnostics_do_not_disclose_command_output(self):
        with patch.object(validate_project.subprocess, 'run', return_value=subprocess.CompletedProcess([], 2, b'private output', b'error')):
            result = validate_project.run_command(['unused'], ROOT, {}, 1)
        self.assertEqual(result['exit_code'], 2)
        self.assertEqual(result['output_bytes'], len(b'private output\nerror'))
        self.assertNotIn('private output', json.dumps(result))
        self.assertEqual(len(result['output_sha256']), 64)


if __name__ == '__main__':
    unittest.main()
