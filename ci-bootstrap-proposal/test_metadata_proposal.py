"""Run the NOT-DEPLOYED PR #73 proposal against isolated synthetic fixtures.

Only current SCOPED_PATHS are copied. The proposal is applied to the temporary
copy, never the repository. Synthetic test logs stay in .cache; protected blobs,
GitHub credentials, live CI and instruction-file contents are not accessed.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
from fixture_safety import scoped_paths  # noqa: E402

SCOPED_PATHS = scoped_paths(ROOT)
PATCH = ROOT / 'ci-bootstrap-proposal/PR73-METADATA-ONLY-OWNER-RECONCILED-DRAFT.patch'
EXPECTED_SHA256 = 'cdbe3ff0cefa04b598b300e062b67edd855f5582acc405aa4681bbdb49a1aaf3'
EXPECTED_TESTS = 138
TESTS = [
    'test_ch1_owner_receipt_gate', 'test_ch1_receipt_path_safety', 'test_command_gate',
    'test_control_plane', 'test_dashboard_cycle_regressions', 'test_fail_closed_regressions',
    'test_operations', 'test_owner_validation_authorization', 'test_scoped_pr_validation',
    'test_ci_checkout_scope.CICheckoutScopeTests.test_main_full_audit_fails_before_any_checkout_or_api_call',
    'test_ci_checkout_scope.CICheckoutScopeTests.test_owner_authorized_checkout_has_full_history_and_exact_event_head',
    'test_ci_checkout_scope.CICheckoutScopeTests.test_precheckout_guard_and_postcheckout_live_binding_are_both_required',
    'test_ci_checkout_scope.CICheckoutScopeTests.test_precheckout_guard_accepts_only_exact_owner_delegation',
    'test_ci_checkout_scope.CICheckoutScopeTests.test_no_artifact_upload_and_no_post_checkout_git_transport',
    'test_owner_doctor.OwnerDoctorTests.test_status_attestation_requires_fail_closed_same_step_wiring_and_no_upload',
    'test_control_plane_coverage_gate.ControlPlaneCoverageGateTests.test_both_lanes_have_independent_bounded_timeouts',
    'test_control_plane_coverage_gate.ControlPlaneCoverageGateTests.test_meta_gate_with_nonprotected_synthetic_queue',
    'test_validate_project.ProjectValidationTests.test_local_steps_cover_workflow_python_commands_in_order',
    'test_unattended_safety_gate',
]


def main():
    if hashlib.sha256(PATCH.read_bytes()).hexdigest() != EXPECTED_SHA256:
        raise RuntimeError('Proposal changed; stop and re-review its digest')
    scratch = ROOT / '.cache/pr73-ci'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='proposal-regression-', dir=scratch) as tmp:
        fixture = Path(tmp)
        for rel in sorted(SCOPED_PATHS):
            src = ROOT / rel
            if not src.is_file() or src.is_symlink():
                raise RuntimeError(f'Unexpected or missing scoped fixture input: {rel}')
            target = fixture / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, target)
        applied = subprocess.run(['patch', '--batch', '--forward', '-s', '-p1', '-d', tmp],
                                 input=PATCH.read_bytes(), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, timeout=30, check=False)
        if applied.returncode:
            raise RuntimeError('Proposal did not apply cleanly inside the fixture')

        # The draft test sets a deliberately short PATH. Override only that
        # fixture test environment so the actual embedded workflow guard also
        # runs under the interpreter used for this test, not /usr/bin/python3.
        bin_dir = fixture / 'fixture-bin'
        bin_dir.mkdir()
        (bin_dir / 'python3').symlink_to(Path(sys.executable).resolve())
        test_file = fixture / 'tests/test_scoped_pr_validation.py'
        text = test_file.read_text()
        old = "'PATH': '/usr/bin:/bin', 'HOME': tmp, 'PYTHONPATH': tmp, 'FIXTURE_ROOT': tmp,"
        new = (f"'PATH': {str(bin_dir) + ':/usr/bin:/bin'!r}, 'HOME': tmp, "
               "'PYTHONPATH': tmp, 'FIXTURE_ROOT': tmp,")
        class_start = 'class Pr73MetadataOnlyTests(unittest.TestCase):\n'
        class_end = 'class ScopedMetadataTests(unittest.TestCase):\n'
        if text.count(class_start) != 1 or text.count(class_end) != 1:
            raise RuntimeError('Unexpected metadata test class layout')
        prefix, tail = text.split(class_start, 1)
        block, suffix = tail.split(class_end, 1)
        if block.count(old) != 1:
            raise RuntimeError('Unexpected embedded-guard fixture layout')
        test_file.write_text(prefix + class_start + block.replace(old, new) + class_end + suffix)

        home = fixture / 'fixture-home'
        home.mkdir()
        env = {
            'PATH': str(bin_dir) + ':/usr/bin:/bin',
            'HOME': str(home), 'TMPDIR': str(home),
            'PYTHONPATH': str(fixture) + ':' + str(fixture / 'tests'),
            'PYTHONDONTWRITEBYTECODE': '1', 'GIT_ALLOW_PROTOCOL': '',
            'GIT_NO_LAZY_FETCH': '1', 'GIT_TERMINAL_PROMPT': '0',
            'GIT_CONFIG_NOSYSTEM': '1',
        }
        result = subprocess.run([sys.executable, '-m', 'unittest', '-v', *TESTS],
                                cwd=fixture, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=180,
                                check=False)
        log = scratch / ('reproducible-proposal-python' +
                         str(sys.version_info.major) + '.' + str(sys.version_info.minor) + '.log')
        log.write_text(result.stdout)
        match = re.search(r'^Ran (\d+) tests? in [\d.]+s$', result.stdout, re.MULTILINE)
        if (result.returncode or match is None or int(match.group(1)) != EXPECTED_TESTS
                or not re.search(r'^OK$', result.stdout, re.MULTILINE)):
            raise RuntimeError('Fixture regression failed or was incomplete; inspect its local log privately')
        print(f'Python {sys.version_info.major}.{sys.version_info.minor}: '
              f'{EXPECTED_TESTS} synthetic tests passed, including embedded guard.')
        print('Fixture only; trusted controls, owner approval and hosted CI unchanged.')


if __name__ == '__main__':
    main()
