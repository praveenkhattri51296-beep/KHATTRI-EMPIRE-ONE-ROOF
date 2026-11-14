import copy
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from scripts import pr_change_metadata as metadata
from scripts import protected_checkout_scope as scope


# Synthetic IDs, paths, and payloads come only from this tracked,
# non-protected source file; no protected artifact is read or reproduced.
FIXTURE_SOURCE = Path(__file__).resolve().parents[1] / 'scripts/resume_ledger_gate.py'


def fixture_digest(label):
    return hashlib.sha256(b'pr-metadata-fixture/v1\0' + FIXTURE_SOURCE.read_bytes()
                          + b'\0' + str(label).encode('ascii')).hexdigest()


def fixture_path(label):
    return 'fixture/' + fixture_digest(label)[:16] + '.py'


def fixture_identity(head=None):
    return metadata.PRIdentity('fixture-' + fixture_digest('owner')[:8] + '/repo', 7,
                               fixture_digest('base')[:40], head or fixture_digest('head')[:40])


def page(identity, nodes, total=None, has_next=False, cursor=None):
    count = len(nodes) if total is None else total
    return {'data': {'repository': {'pullRequest': {
        'number': identity.number, 'state': 'OPEN', 'isCrossRepository': False,
        'baseRefOid': identity.base_sha, 'headRefOid': identity.head_sha,
                                         'baseRef': {'target': {'__typename': 'Commit', 'oid': identity.base_sha}},
                                         'headRef': {'target': {'__typename': 'Commit', 'oid': identity.head_sha}},
        'baseRepository': {'nameWithOwner': identity.repository},
        'headRepository': {'nameWithOwner': identity.repository},
        'changedFiles': count,
        'files': {'totalCount': count, 'nodes': nodes,
                  'pageInfo': {'hasNextPage': has_next, 'endCursor': cursor}},
    }}}}


def one_page_fetch(response):
    return lambda cursor: copy.deepcopy(response)


class PRChangeMetadataTests(unittest.TestCase):
    def setUp(self):
        self.identity = fixture_identity()
        self.path_a = fixture_path('a')
        self.path_b = fixture_path('b')
        self.allowed = frozenset({self.path_a, self.path_b})
        self.nodes = [{'path': self.path_a, 'changeType': 'MODIFIED'}]
        self.page = page(self.identity, self.nodes)

    def verify(self, response=None):
        return metadata.verify_pr_metadata(self.identity, one_page_fetch(response or self.page), self.allowed)

    def test_complete_exact_metadata_is_not_checkout_or_backup_authorization(self):
        result = self.verify()
        self.assertEqual(result.changed_count, 1)
        self.assertFalse(result.checkout_authorized)
        self.assertFalse(result.backup_receipt_verified)
        self.assertFalse(result.historical_areas_inspected)
        self.assertNotIn(self.path_a, repr(result))
        self.assertFalse(result.exact_base_head_comparison_verified)
        self.assertFalse(result.upstream_changed_paths_complete)
        self.assertFalse(bool(result))
        with self.assertRaises(TypeError):
            metadata.MetadataSummary(changed_count=0, checkout_authorized=True)
        identity_repr = repr(self.identity)
        self.assertNotIn(self.identity.repository, identity_repr)
        self.assertNotIn(self.identity.base_sha, identity_repr)
        self.assertNotIn(self.identity.head_sha, identity_repr)

    def test_two_complete_paginated_snapshots_are_required(self):
        first = page(self.identity, [self.nodes[0]], total=2, has_next=True, cursor='fixture-cursor')
        second = page(self.identity, [{'path': self.path_b, 'changeType': 'ADDED'}], total=2)
        calls = []
        def fetch(cursor):
            calls.append(cursor)
            return copy.deepcopy(first if cursor is None else second)
        result = metadata.verify_pr_metadata(self.identity, fetch, self.allowed)
        self.assertEqual(result.changed_count, 2)
        self.assertEqual(calls, [None, 'fixture-cursor', None, 'fixture-cursor'])

    def test_base_head_repository_state_and_pr_number_tampering_fails(self):
        for field, value in (('baseRefOid', fixture_digest('wrong-base')[:40]),
                             ('headRefOid', fixture_digest('wrong-head')[:40]),
                             ('number', self.identity.number + 1), ('state', 'CLOSED'),
                             ('isCrossRepository', True)):
            with self.subTest(field=field):
                altered = copy.deepcopy(self.page)
                altered['data']['repository']['pullRequest'][field] = value
                with self.assertRaises(metadata.MetadataError):
                    self.verify(altered)
        for field in ('baseRepository', 'headRepository'):
            with self.subTest(field=field):
                altered = copy.deepcopy(self.page)
                altered['data']['repository']['pullRequest'][field]['nameWithOwner'] = 'fixture-other/repo'
                with self.assertRaises(metadata.MetadataError):
                    self.verify(altered)

    def test_missing_truncated_and_inconsistent_counts_fail(self):
        for total, node_count in ((2, 1), (0, 1), (metadata.MAX_CHANGED_FILES + 1, 1)):
            with self.subTest():
                altered = page(self.identity, self.nodes[:node_count], total=total)
                with self.assertRaises(metadata.MetadataError):
                    self.verify(altered)
        altered = copy.deepcopy(self.page)
        altered['data']['repository']['pullRequest']['files']['totalCount'] = 2
        with self.assertRaises(metadata.MetadataError):
            self.verify(altered)
        altered = copy.deepcopy(self.page)
        del altered['data']['repository']['pullRequest']['files']['pageInfo']
        with self.assertRaises(metadata.MetadataError):
            self.verify(altered)

    def test_renames_copies_and_ambiguous_change_types_fail(self):
        for status in ('RENAMED', 'COPIED', 'CHANGED', '', 'UNKNOWN'):
            with self.subTest():
                with self.assertRaises(metadata.MetadataError):
                    self.verify(page(self.identity, [{'path': self.path_a, 'changeType': status}]))

    def test_unknown_and_excluded_paths_fail_without_disclosure(self):
        paths = [fixture_path('unknown'), next(iter(scope.PROTECTED_PATHS)),
                 next(iter(scope.UNVERIFIED_PACKAGE_PATHS))]
        for path in paths:
            with self.subTest():
                with self.assertRaises(metadata.MetadataError) as caught:
                    self.verify(page(self.identity, [{'path': path, 'changeType': 'MODIFIED'}]))
                self.assertNotIn(path, str(caught.exception))

    def test_unreviewed_archives_and_excluded_paths_cannot_enter_policy(self):
        for policy in (frozenset(), frozenset({'fixture/unknown.zip'}),
                       frozenset({next(iter(scope.EXCLUDED_PATHS))}),
                       frozenset({'fixture/*.py'}), frozenset({'fixture/../bad.py'})):
            with self.subTest(), self.assertRaises(metadata.MetadataError):
                metadata.verify_pr_metadata(self.identity, one_page_fetch(self.page), policy)

    def test_duplicate_case_colliding_and_unsafe_paths_fail(self):
        for nodes in ([self.nodes[0], self.nodes[0]],
                      [self.nodes[0], {'path': self.path_a.upper(), 'changeType': 'ADDED'}],
                      [{'path': 'fixture/../bad.py', 'changeType': 'MODIFIED'}],
                      [{'path': 'fixture/.git/config', 'changeType': 'MODIFIED'}],
                      [{'path': 'fixture/NUL.py', 'changeType': 'MODIFIED'}]):
            with self.subTest(), self.assertRaises(metadata.MetadataError):
                self.verify(page(self.identity, nodes))

    def test_metadata_snapshot_tamper_is_rejected_even_when_counts_match(self):
        second = page(self.identity, [{'path': self.path_b, 'changeType': 'MODIFIED'}])
        calls = []
        def fetch(cursor):
            calls.append(cursor)
            return copy.deepcopy(self.page if len(calls) == 1 else second)
        with self.assertRaises(metadata.MetadataError):
            metadata.verify_pr_metadata(self.identity, fetch, self.allowed)
        self.assertEqual(len(calls), 2)

    def test_repeated_or_missing_pagination_cursors_fail(self):
        cyclic = page(self.identity, [self.nodes[0]], total=3, has_next=True, cursor='same')
        with self.assertRaises(metadata.MetadataError):
            self.verify(cyclic)
        missing = page(self.identity, [self.nodes[0]], total=2, has_next=True, cursor=None)
        with self.assertRaises(metadata.MetadataError):
            self.verify(missing)
        invalid_final = page(self.identity, self.nodes, cursor=123)
        with self.assertRaises(metadata.MetadataError):
            self.verify(invalid_final)

    def test_source_or_extra_response_fields_are_rejected(self):
        for level in ('root', 'pr', 'files', 'node'):
            with self.subTest():
                altered = copy.deepcopy(self.page)
                pr = altered['data']['repository']['pullRequest']
                destination = {'root': altered, 'pr': pr, 'files': pr['files'],
                               'node': pr['files']['nodes'][0]}[level]
                destination['patch'] = fixture_digest('not-source')
                with self.assertRaises(metadata.MetadataError):
                    self.verify(altered)
        query = metadata.GRAPHQL_QUERY.lower()
        for forbidden in ('patch', 'blob', 'commitmessage', 'body', 'text'):
            self.assertNotIn(forbidden, query)
        self.assertIn('nodes { path changetype }', query)

    def test_graphql_json_duplicate_fields_and_limits_fail(self):
        for raw in (b'{"data":{},"data":{}}', b'{"data":NaN}', b'\xff',
                    fixture_digest('oversize').encode() * (metadata.MAX_RESPONSE_BYTES // 64 + 1)):
            with self.subTest(), self.assertRaises(metadata.MetadataError):
                metadata.decode_api_response(raw)
        self.assertIsInstance(metadata.decode_api_response(json.dumps(self.page).encode()), dict)

    def test_exact_event_fields_are_required(self):
        env = {'GITHUB_ACTIONS': 'true', 'GITHUB_EVENT_NAME': 'pull_request',
               'GITHUB_REPOSITORY': self.identity.repository, 'PR_NUMBER': str(self.identity.number),
               'PR_BASE_SHA': self.identity.base_sha, 'PR_HEAD_SHA': self.identity.head_sha}
        self.assertEqual(metadata.identity_from_event_env(env), self.identity)
        for key, value in (('GITHUB_ACTIONS', 'false'), ('GITHUB_EVENT_NAME', 'push'),
                           ('PR_NUMBER', '0'), ('PR_NUMBER', '9' * 5000),
                           ('PR_BASE_SHA', 'a' * 39), ('PR_HEAD_SHA', 'F' * 40)):
            with self.subTest(), self.assertRaises(metadata.MetadataError):
                metadata.identity_from_event_env({**env, key: value})

    def test_metadata_transport_failures_are_redacted(self):
        candidate = fixture_digest('sensitive-fixture-marker')
        def fetch(_cursor):
            raise RuntimeError(candidate)
        with self.assertRaises(metadata.MetadataError) as caught:
            metadata.verify_pr_metadata(self.identity, fetch, self.allowed)
        self.assertNotIn(candidate, str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)

    def test_head_is_checked_before_and_after_metadata(self):
        fetch = Mock(side_effect=one_page_fetch(self.page))
        correct = (self.identity.head_sha + '\n').encode('ascii')
        wrong = (fixture_digest('changed-head')[:40] + '\n').encode('ascii')
        with patch.object(scope, '_git_metadata', side_effect=[correct, wrong]) as git:
            with self.assertRaises(metadata.MetadataError):
                metadata.verify_exact_head_metadata(Path('/fixture'), self.identity, fetch, self.allowed)
        self.assertEqual(git.call_count, 2)
        self.assertEqual(fetch.call_count, 2)
        fetch.reset_mock()
        with patch.object(scope, '_git_metadata', return_value=wrong):
            with self.assertRaises(metadata.MetadataError):
                metadata.verify_exact_head_metadata(Path('/fixture'), self.identity, fetch, self.allowed)
        fetch.assert_not_called()

    def test_live_refs_require_matching_commit_targets(self):
        for name in ('baseRef', 'headRef'):
            for defect in ('missing', 'null', 'wrong_oid', 'wrong_type', 'extra'):
                altered = copy.deepcopy(self.page)
                pr = altered['data']['repository']['pullRequest']
                if defect == 'missing':
                    del pr[name]
                elif defect == 'null':
                    pr[name] = None
                elif defect == 'wrong_oid':
                    pr[name]['target']['oid'] = self.identity.head_sha if name == 'baseRef' else self.identity.base_sha
                elif defect == 'wrong_type':
                    pr[name]['target']['__typename'] = 'Tree'
                else:
                    pr[name]['extra'] = True
                with self.subTest():
                    with self.assertRaises(metadata.MetadataError):
                        self.verify(altered)


class ExactHeadFixtureTests(unittest.TestCase):
    def git(self, root, *args):
        env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR') if key in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0',
                   GIT_ALLOW_PROTOCOL='', GIT_NO_REPLACE_OBJECTS='1', LC_ALL='C')
        command = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'gc.auto=0',
                   '-c', 'maintenance.auto=false', '-c', 'commit.gpgsign=false', *args]
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=30)
        if result.returncode:
            raise AssertionError('synthetic Git command failed')
        return result.stdout.decode('ascii').strip()

    def test_exact_head_on_detached_source_derived_fixture(self):
        temp_root = Path(tempfile.gettempdir()).resolve()
        repository = Path(__file__).resolve().parents[1]
        if temp_root == repository or repository in temp_root.parents:
            self.fail('synthetic checkout root must be outside the repository')
        with tempfile.TemporaryDirectory(prefix='pr-head-fixture-', dir=temp_root) as directory:
            root = Path(directory)
            self.git(root, 'init', '-q')
            self.git(root, 'config', 'user.name', 'Synthetic Fixture')
            self.git(root, 'config', 'user.email', 'fixture@example.invalid')
            path = fixture_path('head-source')
            target = root / path; target.parent.mkdir()
            target.write_text('# source-derived fixture ' + fixture_digest('payload') + '\n')
            self.git(root, 'add', '--', path)
            tree = self.git(root, 'write-tree')
            head = self.git(root, 'commit-tree', tree, '-m', 'synthetic fixture')
            self.git(root, 'update-ref', '--no-deref', 'HEAD', head)
            self.assertEqual(self.git(root, 'for-each-ref', '--format=%(refname)'), '')
            identity = fixture_identity(head)
            response = page(identity, [{'path': path, 'changeType': 'ADDED'}])
            fetch = Mock(side_effect=one_page_fetch(response))
            result = metadata.verify_exact_head_metadata(root, identity, fetch, frozenset({path}))
            self.assertEqual(result.changed_count, 1)
            self.assertFalse(result.checkout_authorized)
            mismatch = fixture_identity(fixture_digest('not-head')[:40])
            fetch.reset_mock()
            with self.assertRaises(metadata.MetadataError):
                metadata.verify_exact_head_metadata(root, mismatch, fetch, frozenset({path}))
            fetch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
