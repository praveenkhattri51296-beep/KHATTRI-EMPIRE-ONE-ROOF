"""Fail-closed regression tests for the shallow, sparse ``scoped_main`` push audit lane."""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts import main_scoped_audit as main_audit
from scripts import scoped_pr_validation as scoped

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/control-plane.yml'


class MainScopedAuditTests(unittest.TestCase):
    def test_identity_validation_enforces_exact_main_push_or_dispatch(self):
        sha = 'a' * 40
        for event in ('push', 'workflow_dispatch', 'schedule'):
            main_audit.validate_main_identity(main_audit.MainIdentity('refs/heads/main', sha, sha, event))

        bad_cases = [
            main_audit.MainIdentity('refs/heads/feature', sha, sha, 'push'),
            main_audit.MainIdentity('refs/heads/main', sha, 'b' * 40, 'push'),
            main_audit.MainIdentity('refs/heads/main', 'not-a-sha', 'not-a-sha', 'push'),
            main_audit.MainIdentity('refs/heads/main', sha, sha, 'pull_request'),
            main_audit.MainIdentity('refs/heads/main', sha, sha, 'pull_request_target'),
        ]
        for ident in bad_cases:
            with self.subTest(ident=ident):
                with self.assertRaises(scoped.ScopeError):
                    main_audit.validate_main_identity(ident)

    def test_live_main_ref_verification_fails_closed_on_drift(self):
        sha = 'c' * 40
        ok_payload = json.dumps({'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': sha}}).encode()
        main_audit.verify_live_main_ref(sha, 'token', fetcher=lambda url, tok: ok_payload)

        for bad in (
            {'ref': 'refs/heads/other', 'object': {'type': 'commit', 'sha': sha}},
            {'ref': 'refs/heads/main', 'object': {'type': 'tag', 'sha': sha}},
            {'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': 'd' * 40}},
            {},
        ):
            raw = json.dumps(bad).encode()
            with self.subTest(bad=bad):
                with self.assertRaises(scoped.ScopeError):
                    main_audit.verify_live_main_ref(sha, 'token', fetcher=lambda url, tok, r=raw: r)

    def test_workflow_scoped_main_job_is_unprivileged_sparse_and_aligned(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn('\n  scoped_main:\n', workflow)
        main_job = workflow.split('\n  scoped_main:\n', 1)[1]
        self.assertIn("github.event_name == 'push' && github.ref == 'refs/heads/main'", main_job)
        self.assertIn("github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'", main_job)
        self.assertIn("github.event_name == 'schedule' && github.ref == 'refs/heads/main'", main_job)
        self.assertIn('runs-on: ubuntu-24.04', main_job)
        self.assertIn('timeout-minutes: 10', main_job)
        self.assertIn('contents: read', main_job)
        self.assertIn('--filter=blob:none --depth=1', main_job)
        self.assertIn('unset auth GH_TOKEN', main_job)
        self.assertIn('env -i PATH=', main_job)
        self.assertIn('python3 scripts/main_scoped_audit.py', main_job)
        self.assertIn('python3 scripts/disaster_recovery_drill.py --summary-only', main_job)
        self.assertIn('python3 deployment/ch1_ch2_worker/worker.py --once --summary-only', main_job)
        self.assertIn('detect_secrets', main_job)
        self.assertNotIn('GH_TOKEN', main_job.split('      - name: Run main scoped safety regressions', 1)[1])
        self.assertNotRegex(main_job, r'(?m)^\s*-\s*uses:')
        self.assertNotIn('upload-artifact', main_job.lower())

        # Embedded SCOPED_PATHS in scoped_main pre-checkout step must match SCOPED_PATHS verbatim.
        block = main_job.split('# BEGIN MAIN SCOPED PATHS\n', 1)[1].split('# END MAIN SCOPED PATHS', 1)[0]
        paths = [line.strip().strip("',\"") for line in block.splitlines() if line.strip().startswith("'")]
        self.assertEqual(set(paths), scoped.SCOPED_PATHS)
        self.assertEqual(len(paths), len(scoped.SCOPED_PATHS))
        self.assertTrue(set(paths).isdisjoint(scoped.EXCLUDED_PATHS))

    def test_scoped_main_precheckout_guard_accepts_only_live_main_tip(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        main_job = workflow.split('\n  scoped_main:\n', 1)[1]
        step = main_job.split('      - name: Verify main scoped push guard before checkout\n', 1)[1].split(
            '\n      - name: Fetch exact shallow sparse main checkout', 1
        )[0]
        lines = step.splitlines()
        start = lines.index('        run: |') + 1
        shell = '\n'.join(line[10:] for line in lines[start:])
        sha = 'e' * 40
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_file = root / 'github_output.txt'
            out_file.write_text('', encoding='utf-8')
            ref_file = root / 'ref.json'
            ref_file.write_text(json.dumps({'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': sha}}))
            gh = root / 'gh'
            gh.write_text(
                '#!/usr/bin/python3\nimport os,sys\nfrom pathlib import Path\n'
                'sys.stdout.write((Path(os.environ["FIXTURE_ROOT"]) / "ref.json").read_text())\n',
                encoding='utf-8',
            )
            gh.chmod(0o755)
            env = {
                'PATH': tmp + ':/usr/bin:/bin',
                'HOME': tmp,
                'FIXTURE_ROOT': tmp,
                'GITHUB_ACTIONS': 'true',
                'GITHUB_REPOSITORY': scoped.REPOSITORY,
                'GITHUB_EVENT_NAME': 'push',
                'GITHUB_REF': 'refs/heads/main',
                'GITHUB_SHA': sha,
                'GITHUB_WORKFLOW_SHA': sha,
                'GITHUB_WORKFLOW_REF': f'{scoped.REPOSITORY}/{scoped.WORKFLOW}@refs/heads/main',
                'GITHUB_OUTPUT': str(out_file),
                'GH_TOKEN': 'fixture-token',
            }
            res = subprocess.run(['bash', '-e', '-c', shell], cwd=tmp, env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            emitted = out_file.read_text(encoding='utf-8')
            self.assertIn('sparse_paths<<SCOPED_MAIN_PATHS_END\n', emitted)
            self.assertIn('/scripts/disaster_recovery_drill.py\n', emitted)

            # Fail closed on non-main ref
            bad_env = dict(env, GITHUB_REF='refs/heads/other')
            bad_res = subprocess.run(['bash', '-e', '-c', shell], cwd=tmp, env=bad_env, capture_output=True, text=True)
            self.assertNotEqual(bad_res.returncode, 0)

            # Fail closed on stale live main ref
            ref_file.write_text(json.dumps({'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': 'f' * 40}}))
            stale_res = subprocess.run(['bash', '-e', '-c', shell], cwd=tmp, env=env, capture_output=True, text=True)
            self.assertNotEqual(stale_res.returncode, 0)

            # Fail closed on STOP kill switch
            ref_file.write_text(json.dumps({'ref': 'refs/heads/main', 'object': {'type': 'commit', 'sha': sha}}))
            stop_env = dict(env, CONTROL_PLANE_STOP='1')
            stop_res = subprocess.run(['bash', '-e', '-c', shell], cwd=tmp, env=stop_env, capture_output=True, text=True)
            self.assertNotEqual(stop_res.returncode, 0)


if __name__ == '__main__':
    unittest.main()
