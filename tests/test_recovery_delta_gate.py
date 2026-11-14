import ast
import contextlib
import hashlib
import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import pr_change_metadata as metadata
from scripts import protected_checkout_scope as scope
from scripts import recovery_delta_gate as gate


FIXTURE_SOURCE = Path(__file__).resolve().parents[1] / 'scripts/resume_ledger_gate.py'


def fixture_digest(label):
    return hashlib.sha256(b'recovery-pr-fixture/v1\0' + FIXTURE_SOURCE.read_bytes()
                          + b'\0' + str(label).encode('ascii')).hexdigest()


def fixture_identity():
    return metadata.PRIdentity('fixture-' + fixture_digest('owner')[:8] + '/repo', 7,
                               fixture_digest('base')[:40], fixture_digest('head')[:40])


def fixture_page(identity, path='scripts/recovery_delta_gate.py'):
    return {'data': {'repository': {'pullRequest': {
        'number': identity.number, 'state': 'OPEN', 'isCrossRepository': False,
        'baseRefOid': identity.base_sha, 'headRefOid': identity.head_sha,
                                         'baseRef': {'target': {'__typename': 'Commit', 'oid': identity.base_sha}},
                                         'headRef': {'target': {'__typename': 'Commit', 'oid': identity.head_sha}},
        'baseRepository': {'nameWithOwner': identity.repository},
        'headRepository': {'nameWithOwner': identity.repository},
        'changedFiles': 1, 'files': {'totalCount': 1,
            'nodes': [{'path': path, 'changeType': 'MODIFIED'}],
            'pageInfo': {'hasNextPage': False, 'endCursor': None}},
    }}}}


class RecoveryDeltaGateTests(unittest.TestCase):
    def setUp(self):
        self.identity = fixture_identity()
        self.env = {'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'pull_request',
                    'GITHUB_REPOSITORY': self.identity.repository, 'PR_NUMBER': str(self.identity.number),
                    'PR_BASE_SHA': self.identity.base_sha, 'PR_HEAD_SHA': self.identity.head_sha,
                    'GITHUB_TOKEN': fixture_digest('synthetic-token')}
        self.page = fixture_page(self.identity)

    def evaluate_fixture(self, response=None):
        page = response if response is not None else self.page
        with patch.dict(os.environ, self.env, clear=True), \
             patch.object(metadata, 'github_page_fetcher', return_value=lambda _cursor: page), \
             patch.object(scope, '_git_metadata', return_value=(self.identity.head_sha + '\n').encode()):
            return gate.evaluate(Path('/synthetic'))

    def test_no_pr_event_blocks_before_git_api_or_receipt_access(self):
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(metadata, 'github_page_fetcher') as api, \
             patch.object(scope, '_git_metadata') as git, \
             patch.object(Path, 'read_text', side_effect=AssertionError('unexpected read')):
            result = gate.evaluate(Path('/synthetic'))
        api.assert_not_called(); git.assert_not_called()
        self.assertFalse(result['ok'])
        self.assertEqual(result['state'], 'BLOCKED')
        self.assertFalse(result['protected_receipt_read'])
        self.assertFalse(result['historical_areas_inspected'])

    def test_verified_pr_metadata_does_not_claim_checkout_or_backup_proof(self):
        result = self.evaluate_fixture()
        self.assertTrue(result['pr_changed_path_metadata_verified'])
        self.assertEqual(result['changed_tracked_paths'], 1)
        self.assertFalse(result['ok'])
        self.assertEqual(result['blocker'], 'CHECKOUT_NOT_AUTHORIZED')
        self.assertFalse(result['checkout_authorized'])
        self.assertFalse(result['historical_backup_delta_verified'])
        self.assertFalse(result['protected_receipt_read'])
        self.assertFalse(result['full_disaster_recovery_proven'])
        self.assertFalse(result['paths_or_contents_disclosed'])
        self.assertEqual(result['platform_managed_logs'], 'NOT_VERIFIED_PLATFORM_MANAGED')
        self.assertFalse(result['exact_base_head_comparison_verified'])
        self.assertFalse(result['upstream_changed_paths_complete'])

    def test_mismatched_head_or_unknown_change_blocks_without_disclosure(self):
        for response in (fixture_page(self.identity, 'fixture/' + fixture_digest('unknown')[:12] + '.py'),
                         fixture_page(self.identity, next(iter(scope.PROTECTED_PATHS)))):
            with self.subTest():
                result = self.evaluate_fixture(response)
                self.assertFalse(result['ok'])
                self.assertFalse(result['pr_changed_path_metadata_verified'])
                self.assertEqual(result['blocker'], 'PR_METADATA_UNAVAILABLE_OR_UNVERIFIED')
                self.assertNotIn(response['data']['repository']['pullRequest']['files']['nodes'][0]['path'],
                                 json.dumps(result))
        altered = fixture_page(self.identity)
        altered['data']['repository']['pullRequest']['headRefOid'] = fixture_digest('wrong-head')[:40]
        result = self.evaluate_fixture(altered)
        self.assertFalse(result['pr_changed_path_metadata_verified'])

    def test_metadata_only_gate_never_opens_a_receipt(self):
        with patch.object(Path, 'read_text', side_effect=AssertionError('unexpected protected read')):
            result = self.evaluate_fixture()
        self.assertFalse(result['protected_receipt_read'])
        self.assertTrue(result['pr_changed_path_metadata_verified'])

    def test_entrypoint_reports_blocked_without_source_or_candidate_values(self):
        output = io.StringIO()
        with patch.object(gate, 'evaluate', return_value=self.evaluate_fixture()), contextlib.redirect_stdout(output):
            self.assertEqual(gate.main(), 1)
        report = json.loads(output.getvalue())
        self.assertFalse(report['ok'])
        self.assertNotIn(self.identity.head_sha, output.getvalue())
        self.assertNotIn(self.env['GITHUB_TOKEN'], output.getvalue())
        self.assertNotIn('scripts/recovery_delta_gate.py', output.getvalue())

    def test_gate_source_contains_no_history_or_clone_command(self):
        source = (Path(__file__).resolve().parents[1] / 'scripts/recovery_delta_gate.py').read_text()
        tree = ast.parse(source)
        literals = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)}
        self.assertTrue({'diff', 'log', 'show', 'rev-list', 'clone', 'checkout'}.isdisjoint(literals))


if __name__ == '__main__':
    unittest.main()
