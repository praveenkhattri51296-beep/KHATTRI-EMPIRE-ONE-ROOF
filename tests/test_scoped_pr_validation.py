"""Synthetic fixtures for the separate, non-protected PR validation lane."""
import base64
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import owner_validation_authorization as full_auth
from scripts import protected_checkout_scope as scope
from scripts import scoped_pr_validation as scoped

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/control-plane.yml'

# Exact changed-file set from merged PR #391; these become eligible for the
# restricted shallow/sparse PR lane, not for privileged execution or publishing.
PR391_SCOPED_PATHS = frozenset({
    '.github/workflows/ch1-daily-produce.yml',
    '.github/workflows/ch3-daily-produce.yml',
    'config/ch3-voice-identity.json',
    'config/owner-voice-theme-preferences.json',
    'scripts/ch1_daily_autopilot.py',
    'scripts/ch1_voiceover.py',
    'scripts/ch1_youtube_publish.py',
    'scripts/ch3_asset_render_engine.py',
    'scripts/ch3_youtube_publish.py',
    'scripts/empire_studio_assets.py',
    'scripts/git_persist_state.py',
    'scripts/owner_voice_theme_heal.py',
    'tests/test_ch1_daily_autopilot.py',
    'tests/test_ch1_voiceover.py',
    'tests/test_ch1_youtube_publish.py',
    'tests/test_ch3_asset_render_engine.py',
    'tests/test_ch3_decision_engine.py',
    'tests/test_ch3_live_feed_and_publish.py',
    'tests/test_ch3_quality_gate.py',
    'tests/test_cross_channel_quality_and_dedup.py',
    'tests/test_git_persist_state.py',
    'tests/test_owner_voice_theme_heal.py',
    'tests/test_owner_voice_theme_preference_proposal.py',
})


def bootstrap_identity():
    return scoped.Identity(
        scoped.BOOTSTRAP_PR, scoped.BOOTSTRAP_BRANCH, scoped.BOOTSTRAP_BASE,
        'a' * 40, 'b' * 40, 'pull_request',
    )


def standard_identity(number=75, event_name='pull_request'):
    base = 'c' * 40
    workflow_sha = base if event_name == 'pull_request_target' else 'b' * 40
    return scoped.Identity(number, 'arena/standard-branch', base, 'a' * 40, workflow_sha, event_name)


def pr_base_fields(identity):
    return {
        'number': identity.number, 'state': 'OPEN', 'isCrossRepository': False,
        'baseRefOid': identity.base, 'headRefOid': identity.head,
        'baseRefName': 'main', 'headRefName': identity.branch,
        'baseRepository': {'nameWithOwner': scoped.REPOSITORY},
        'headRepository': {'nameWithOwner': scoped.REPOSITORY},
        'baseRef': {'target': {'__typename': 'Commit', 'oid': identity.base}},
        'headRef': {'target': {'__typename': 'Commit', 'oid': identity.head}},
    }


def files_page(identity, nodes, *, total=None, has_next=False, end_cursor=None, changed_files=None):
    count = len(nodes) if total is None else total
    pr = pr_base_fields(identity)
    pr['changedFiles'] = count if changed_files is None else changed_files
    pr['files'] = {
        'totalCount': count,
        'pageInfo': {'hasNextPage': has_next, 'endCursor': end_cursor},
        'nodes': nodes,
    }
    return {'data': {'repository': {'pullRequest': pr}}}


def comments_page(identity, nodes, *, total=None, has_next=False, end_cursor=None):
    count = len(nodes) if total is None else total
    pr = pr_base_fields(identity)
    pr['comments'] = {
        'totalCount': count,
        'pageInfo': {'hasNextPage': has_next, 'endCursor': end_cursor},
        'nodes': nodes,
    }
    return {'data': {'repository': {'pullRequest': pr}}}


def history_page(identity, oids, *, has_next=False, end_cursor=None):
    return {'data': {'repository': {
        'pullRequest': pr_base_fields(identity),
        'object': {
            '__typename': 'Commit', 'oid': identity.head,
            'history': {
                'pageInfo': {'hasNextPage': has_next, 'endCursor': end_cursor},
                'nodes': [{'oid': oid} for oid in oids],
            },
        },
    }}}


def owner_comment(identity, database_id=123):
    body = scoped.MARKER + '\n' + json.dumps(scoped.expected_document(identity), sort_keys=True)
    return {'databaseId': database_id, 'author': {'login': scoped.OWNER}, 'body': body}


def trees(base_mode='standard'):
    entries = [
        {'path': path, 'mode': '100644', 'type': 'blob',
         'sha': (scoped.TEST_SUPPORT_CATALOG_BLOB_SHA1 if path == scoped.TEST_SUPPORT_CATALOG
                 else hashlib.sha1(path.encode()).hexdigest())}
        for path in sorted(scoped.SCOPED_PATHS | scoped.EXCLUDED_PATHS)
    ]
    head = {'truncated': False, 'tree': copy.deepcopy(entries)}
    running = {'truncated': False, 'tree': copy.deepcopy(entries)}
    base = {'truncated': False, 'tree': copy.deepcopy(entries)}
    if base_mode == 'bootstrap':
        for row in base['tree']:
            if row['path'] in scoped.BOOTSTRAP_BASE_CONTROL_BLOBS:
                mode, kind, oid = scoped.BOOTSTRAP_BASE_CONTROL_BLOBS[row['path']]
                row['mode'], row['type'], row['sha'] = mode, kind, oid
    return head, running, base


def make_router(identity, file_pages, comment_pages, history_pages, head_tree, running_tree, base_tree):
    def fetch(path, _token, payload=None):
        if path == '/graphql':
            query = payload['query']
            cursor = payload['variables'].get('after')
            if 'files(first:100' in query:
                return copy.deepcopy(file_pages[cursor])
            if 'comments(first:100' in query:
                return copy.deepcopy(comment_pages[cursor])
            if 'history(first:100' in query:
                return copy.deepcopy(history_pages[cursor])
            raise AssertionError('unexpected query')
        if identity.head in path:
            return copy.deepcopy(head_tree)
        if identity.workflow_sha in path:
            return copy.deepcopy(running_tree)
        if identity.base in path:
            return copy.deepcopy(base_tree)
        raise AssertionError('unexpected path: ' + path)
    return fetch


def event(identity):
    return {
        'number': identity.number, 'repository': {'full_name': scoped.REPOSITORY},
        'pull_request': {
            'number': identity.number, 'state': 'open',
            'head': {'sha': identity.head, 'ref': identity.branch,
                     'repo': {'full_name': scoped.REPOSITORY}},
            'base': {'sha': identity.base, 'ref': 'main',
                     'repo': {'full_name': scoped.REPOSITORY}},
        },
    }


class ScopedMetadataTests(unittest.TestCase):
    def setUp(self):
        self.identity = bootstrap_identity()
        self.standard = standard_identity()
        self.head_tree, self.running_tree, self.base_tree = trees('bootstrap')
        self.std_head, self.std_running, self.std_base = trees('standard')

    def test_pr391_paths_are_explicitly_in_scoped_checkout_allowlist(self):
        self.assertEqual(len(PR391_SCOPED_PATHS), 23)
        self.assertLessEqual(PR391_SCOPED_PATHS, scoped.SCOPED_PATHS)
        self.assertTrue(PR391_SCOPED_PATHS.isdisjoint(scoped.EXCLUDED_PATHS))
        catalog = json.loads((ROOT / scoped.TEST_SUPPORT_CATALOG).read_text(encoding='utf-8'))
        self.assertEqual(catalog['schema'], 'SCOPED_PR_TEST_SUPPORT_V1')
        self.assertEqual(set(catalog['paths']), scoped.TEST_SUPPORT_PATHS)
        self.assertLessEqual(len(scoped.TEST_SUPPORT_PATHS), 192)
        self.assertTrue(scoped.TEST_SUPPORT_PATHS.isdisjoint(scoped.EXCLUDED_PATHS))
        self.assertTrue(scoped.TEST_SUPPORT_PATHS <= scoped.CONTROL_PATHS)
        self.assertTrue(scoped.TEST_SUPPORT_PATHS.isdisjoint(scoped.BOOTSTRAP_ALLOWED_CHANGES))
        for relative in scoped.TEST_SUPPORT_PATHS:
            with self.subTest(support_path=relative):
                candidate = ROOT / relative
                self.assertTrue(candidate.is_file())
                self.assertFalse(candidate.is_symlink())
        for relative in PR391_SCOPED_PATHS:
            with self.subTest(path=relative):
                candidate = ROOT / relative
                self.assertTrue(candidate.is_file())
                self.assertFalse(candidate.is_symlink())

    def test_valid_exact_head_is_scoped_and_excludes_protected_paths(self):
        scoped._validate_scope_policy()
        scoped.validate_tree(self.head_tree, self.running_tree)
        scoped.validate_bootstrap_base_tree(self.head_tree, self.base_tree)
        self.assertEqual(scoped.EXCLUDED_PATHS, scope.EXCLUDED_PATHS)
        self.assertTrue(scoped.SCOPED_PATHS.isdisjoint(scoped.EXCLUDED_PATHS))
        self.assertTrue(scoped.CONTROL_PATHS <= scoped.SCOPED_PATHS)
        self.assertTrue(scoped.BOOTSTRAP_ALLOWED_CHANGES <= scoped.SCOPED_PATHS)
        self.assertFalse(scoped.expected_document(self.identity)['protected_reads_authorized'])
        self.assertFalse(scoped.expected_document(self.identity)['history_blob_reads_authorized'])
        self.assertFalse(scoped.expected_document(self.identity)['youtube_publish_authorized'])
        self.assertFalse(scoped.expected_document(self.identity)['independent_review_claimed'])
        with patch.dict(os.environ, {'OWNER_VALIDATION_CONTEXT': 'owner-scoped-pr',
                                     'OWNER_VALIDATION_REPOSITORY': scoped.REPOSITORY,
                                     'OWNER_VALIDATION_PR': str(scoped.BOOTSTRAP_PR),
                                     'GH_TOKEN': 'fixture'}, clear=True):
            self.assertFalse(full_auth.runtime_authorized(ROOT))

    def test_paginated_files_comments_and_history_succeed_across_multiple_pages(self):
        identity = self.standard
        f_pages = {
            None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                             total=2, has_next=True, end_cursor='file-page-1'),
            'file-page-1': files_page(identity, [{'path': 'main.py', 'changeType': 'MODIFIED'}],
                                      total=2, has_next=False, end_cursor='file-page-2'),
        }
        c_pages = {
            None: comments_page(identity, [{'databaseId': 10, 'author': {'login': 'reviewer'}, 'body': 'note 1'}],
                                total=3, has_next=True, end_cursor='comment-page-1'),
            'comment-page-1': comments_page(identity, [owner_comment(identity, database_id=20)],
                                            total=3, has_next=True, end_cursor='comment-page-2'),
            'comment-page-2': comments_page(identity, [{'databaseId': 30, 'author': None, 'body': 'note 3'}],
                                            total=3, has_next=False, end_cursor='comment-page-3'),
        }
        mid = 'd' * 40
        h_pages = {
            None: history_page(identity, [identity.head, mid], has_next=True, end_cursor='hist-page-1'),
            'hist-page-1': history_page(identity, ['e' * 40, identity.base], has_next=False, end_cursor='hist-page-2'),
        }
        calls = []
        router = make_router(identity, f_pages, c_pages, h_pages, self.std_head, self.std_running, self.std_base)
        def tracked(path, token, payload=None):
            calls.append((path, None if payload is None else payload['variables'].get('after')))
            return router(path, token, payload)
        scoped.verify_live(identity, 'fixture', tracked)
        graphql_cursors = [cursor for path, cursor in calls if path == '/graphql']
        # Ancestry is collected before comments so one owner authorization can be
        # checked against the commits it is allowed to cover.
        expected_one_pass = [None, 'file-page-1', None, 'hist-page-1', None, 'comment-page-1', 'comment-page-2']
        self.assertEqual(graphql_cursors, expected_one_pass * 2)

    def test_pagination_rejects_cycles_missing_cursors_empty_pages_and_count_drift(self):
        identity = self.standard
        allowed = scoped.SCOPED_PATHS - scoped.CONTROL_PATHS
        # Repeated cursor cycle in files
        cyclic_files = {
            None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                             total=3, has_next=True, end_cursor='same-cursor'),
            'same-cursor': files_page(identity, [{'path': 'main.py', 'changeType': 'MODIFIED'}],
                                      total=3, has_next=True, end_cursor='same-cursor'),
        }
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_changed_files(identity, 'fixture',
                                         lambda _p, _t, pl: copy.deepcopy(cyclic_files[pl['variables']['after']]),
                                         allowed)
        # Missing cursor with hasNextPage=True
        missing_cursor = {None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                                           total=2, has_next=True, end_cursor=None)}
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_changed_files(identity, 'fixture',
                                         lambda _p, _t, pl: copy.deepcopy(missing_cursor[pl['variables']['after']]),
                                         allowed)
        # Empty nodes on non-final page
        empty_page = {None: files_page(identity, [], total=1, has_next=True, end_cursor='cur-1')}
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_changed_files(identity, 'fixture',
                                         lambda _p, _t, pl: copy.deepcopy(empty_page[pl['variables']['after']]),
                                         allowed)
        # Total count drift between page 1 and page 2
        drift_pages = {
            None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                             total=2, has_next=True, end_cursor='cur-1'),
            'cur-1': files_page(identity, [{'path': 'main.py', 'changeType': 'MODIFIED'}],
                                total=3, has_next=False, end_cursor='cur-2'),
        }
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_changed_files(identity, 'fixture',
                                         lambda _p, _t, pl: copy.deepcopy(drift_pages[pl['variables']['after']]),
                                         allowed)
        # Over provider 3000-file truncation ceiling and zero files
        for bad_total in (0, scoped.MAX_CHANGED_FILES + 1):
            bad = files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}], total=bad_total)
            with self.subTest(bad_total=bad_total), self.assertRaises(scoped.ScopeError):
                scoped.collect_changed_files(identity, 'fixture', lambda *_a: copy.deepcopy(bad), allowed)
        # Duplicate path across pages (exact and case-insensitive)
        for second_path in ('README.md', 'readme.md'):
            dup_pages = {
                None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                                 total=2, has_next=True, end_cursor='cur-1'),
                'cur-1': files_page(identity, [{'path': second_path, 'changeType': 'MODIFIED'}],
                                    total=2, has_next=False, end_cursor='cur-2'),
            }
            with self.subTest(second_path=second_path), self.assertRaises(scoped.ScopeError):
                scoped.collect_changed_files(identity, 'fixture',
                                             lambda _p, _t, pl: copy.deepcopy(dup_pages[pl['variables']['after']]),
                                             allowed)
        # Pagination page budget exceeded for files, comments, and history
        with patch.object(scoped, 'MAX_FILE_PAGES', 1):
            with self.assertRaises(scoped.ScopeError):
                scoped.collect_changed_files(identity, 'fixture',
                                             lambda _p, _t, _pl: files_page(
                                                 identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                                                 total=2, has_next=True, end_cursor='cur-1'),
                                             allowed)
        with patch.object(scoped, 'MAX_COMMENT_PAGES', 1):
            with self.assertRaises(scoped.ScopeError):
                scoped.collect_comments(identity, 'fixture',
                                        lambda _p, _t, _pl: comments_page(
                                            identity, [owner_comment(identity)],
                                            total=2, has_next=True, end_cursor='cur-1'))
        with patch.object(scoped, 'MAX_HISTORY_PAGES', 1):
            with self.assertRaises(scoped.ScopeError):
                scoped.verify_ancestry(identity, 'fixture',
                                       lambda _p, _t, _pl: history_page(
                                           identity, [identity.head], has_next=True, end_cursor='cur-1'))

    def test_stale_head_base_branch_fork_ancestry_and_extra_fields_block(self):
        identity = self.standard
        allowed = scoped.SCOPED_PATHS - scoped.CONTROL_PATHS
        base_file_page = files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}])
        variants = []
        for key, value in (('number', 76), ('state', 'CLOSED'), ('isCrossRepository', True),
                           ('baseRefOid', 'f' * 40), ('headRefOid', 'f' * 40),
                           ('baseRefName', 'not-main'), ('headRefName', 'other')):
            item = copy.deepcopy(base_file_page)
            item['data']['repository']['pullRequest'][key] = value
            variants.append(item)
        item = copy.deepcopy(base_file_page)
        item['data']['repository']['pullRequest']['headRepository']['nameWithOwner'] = 'foreign/repo'
        variants.append(item)
        # baseRef is the LIVE base-branch tip and legitimately moves while a run is
        # in flight; the frozen pin is baseRefOid (asserted exhausted above). Only a
        # malformed or non-commit live tip is rejected, which is covered by
        # test_live_base_tip_may_advance_but_stays_strictly_typed.
        for bad_ref in ({'target': {'__typename': 'Tree', 'oid': 'f' * 40}},
                        {'target': {'__typename': 'Commit', 'oid': 'not-a-sha'}},
                        {'target': {'__typename': 'Commit'}},
                        {'target': 'f' * 40},
                        {}):
            item = copy.deepcopy(base_file_page)
            item['data']['repository']['pullRequest']['baseRef'] = bad_ref
            variants.append(item)
        # Unrequested extra field must fail closed
        item = copy.deepcopy(base_file_page)
        item['data']['repository']['pullRequest']['files']['nodes'][0]['patch'] = 'unexpected'
        variants.append(item)
        for item in variants:
            with self.subTest(), self.assertRaises(scoped.ScopeError):
                scoped.collect_changed_files(identity, 'fixture', lambda *_a: copy.deepcopy(item), allowed)
        # Ancestry missing base or wrong initial commit or duplicate commit OID
        for bad_oids in ([identity.head, 'f' * 40], ['f' * 40, identity.base], [identity.head, identity.head]):
            h_bad = history_page(identity, bad_oids, has_next=False)
            with self.subTest(bad_oids=bad_oids), self.assertRaises(scoped.ScopeError):
                scoped.verify_ancestry(identity, 'fixture', lambda *_a: copy.deepcopy(h_bad))
        # Queries must never request source patches, blobs, or commit messages
        for query in (scoped.FILES_QUERY, scoped.COMMENTS_QUERY, scoped.HISTORY_QUERY):
            lowered = query.lower()
            for forbidden in ('patch', 'blob', 'commitmessage', 'text'):
                self.assertNotIn(forbidden, lowered)

    def test_a_phone_posted_crlf_authorization_is_accepted(self):
        """GitHub's mobile editor always writes CR LF for a comment line break.

        An owner typing the authorization on a phone therefore produces
        ``MARKER CR LF {json}``. That has to authorize, or the gate is
        unusable on the only device the owner has.
        """
        identity = self.standard
        body = scoped.MARKER + '\r\n' + json.dumps(
            scoped.expected_document(identity), sort_keys=True)
        page = comments_page(identity, [{
            'databaseId': 501, 'author': {'login': scoped.OWNER}, 'body': body,
        }])
        marked = scoped.collect_comments(identity, 'fixture', lambda *_a: copy.deepcopy(page))
        self.assertEqual(len(marked), 1)

    def test_the_line_ending_is_the_only_thing_forgiven(self):
        """A second terminator, or CR LF inside the payload, still fails closed."""
        identity = self.standard
        document = json.dumps(scoped.expected_document(identity), sort_keys=True)
        for body in (
            scoped.MARKER + '\r\n\r\n' + document,
            scoped.MARKER + '\n\n' + document,
            scoped.MARKER + '\r\n' + document.replace('{', '{\r\n', 1),
            scoped.MARKER + ' \r\n' + document,
            scoped.MARKER + '\r' + document,
        ):
            page = comments_page(identity, [{
                'databaseId': 502, 'author': {'login': scoped.OWNER}, 'body': body,
            }])
            with self.subTest(body=body[:40]), self.assertRaises(scoped.ScopeError):
                scoped.collect_comments(identity, 'fixture', lambda *_a: copy.deepcopy(page))

    def test_owner_comment_must_be_unique_exact_and_unambiguous_across_pages(self):
        identity = self.standard
        base_page = comments_page(identity, [owner_comment(identity)])
        variants = []
        for value in (None, {'login': 'another-user'}):
            item = copy.deepcopy(base_page)
            item['data']['repository']['pullRequest']['comments']['nodes'][0]['author'] = value
            variants.append(item)
        for field, value in (('head_sha', 'f' * 40), ('base_sha', 'f' * 40),
                             ('protected_reads_authorized', True), ('history_blob_reads_authorized', True),
                             ('youtube_publish_authorized', True), ('independent_review_claimed', True),
                             ('pull_request', str(identity.number))):
            item = copy.deepcopy(base_page)
            document = scoped.expected_document(identity)
            document[field] = value
            item['data']['repository']['pullRequest']['comments']['nodes'][0]['body'] = (
                scoped.MARKER + '\n' + json.dumps(document)
            )
            variants.append(item)
        item = copy.deepcopy(base_page)
        body = item['data']['repository']['pullRequest']['comments']['nodes'][0]['body']
        target = f'"pull_request": {identity.number}'
        item['data']['repository']['pullRequest']['comments']['nodes'][0]['body'] = body.replace(
            target, target + ', ' + target
        )
        variants.append(item)
        for item in variants:
            with self.subTest(), self.assertRaises(scoped.ScopeError):
                scoped.collect_comments(identity, 'fixture', lambda *_a: copy.deepcopy(item))
        # Second marked owner comment hidden on page 2 must fail closed
        split_dup = {
            None: comments_page(identity, [owner_comment(identity, database_id=101)],
                                total=2, has_next=True, end_cursor='c1'),
            'c1': comments_page(identity, [owner_comment(identity, database_id=102)],
                                total=2, has_next=False, end_cursor='c2'),
        }
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(identity, 'fixture',
                                    lambda _p, _t, pl: copy.deepcopy(split_dup[pl['variables']['after']]))
        # Duplicate databaseId across pages must fail closed
        dup_id = {
            None: comments_page(identity, [owner_comment(identity, database_id=101)],
                                total=2, has_next=True, end_cursor='c1'),
            'c1': comments_page(identity, [{'databaseId': 101, 'author': None, 'body': 'other'}],
                                total=2, has_next=False, end_cursor='c2'),
        }
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(identity, 'fixture',
                                    lambda _p, _t, pl: copy.deepcopy(dup_id[pl['variables']['after']]))

    def test_live_base_tip_may_advance_but_the_frozen_base_is_still_pinned(self):
        """Scheduled state commits move main; that must not read as an identity break.

        The frozen pin is baseRefOid (set when the PR opened) plus content equality
        of every control blob at that commit. The live tip is checked for type and
        shape only -- it must never be trusted as the validated base.
        """
        identity = self.standard
        allowed = scoped.SCOPED_PATHS - scoped.CONTROL_PATHS
        page = files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}])
        advanced = copy.deepcopy(page)
        advanced['data']['repository']['pullRequest']['baseRef']['target']['oid'] = 'e' * 40
        # A moved live tip is accepted ...
        scoped.collect_changed_files(identity, 'fixture', lambda *_a: copy.deepcopy(advanced), allowed)
        # ... but the frozen base pin is not: a different baseRefOid still fails.
        moved_base = copy.deepcopy(advanced)
        moved_base['data']['repository']['pullRequest']['baseRefOid'] = 'e' * 40
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_changed_files(identity, 'fixture', lambda *_a: copy.deepcopy(moved_base), allowed)
        # ... and no live tip is ever accepted as the tree we validate against.
        self.assertNotIn(advanced['data']['repository']['pullRequest']['baseRef']['target']['oid'],
                         (identity.head, identity.workflow_sha))

    def test_owner_may_cover_later_commits_but_only_ones_on_this_branch(self):
        """One authorization survives later pushes, yet no foreign head is accepted.

        The owner cannot sign a SHA that does not exist yet, so the document may list
        a bounded set of later commit OIDs. Each must be an ancestor of the validated
        head, the list must be exact and uniquely typed, and the document may only add
        those two keys -- every denial flag is still compared exactly.
        """
        identity = self.standard
        later = 'f' * 40
        ancestors = (identity.head, later)
        doc = dict(scoped.expected_document(identity), head_ancestors=[identity.head, later])
        def comment(document=doc):
            return {'databaseId': 123, 'author': {'login': scoped.OWNER},
                    'body': scoped.MARKER + '\n' + json.dumps(document)}
        names = ('databaseId', 'author', 'body')
        page = {'data': {'repository': {'pullRequest': dict(
            pr_base_fields(identity), comments={
                'totalCount': 1, 'pageInfo': {'hasNextPage': False, 'endCursor': None},
                'nodes': [comment()]})}}}
        fetch = lambda *_a: copy.deepcopy(page)

        # The real case: the owner authorized an earlier commit X, the agent pushed a
        # later commit Y, and X still covers Y because X is an ancestor of Y.
        earlier = identity.head
        later_identity = scoped.Identity(identity.number, identity.branch, identity.base,
                                         later, identity.workflow_sha, identity.event)
        moved = {'data': {'repository': {'pullRequest': dict(
            pr_base_fields(later_identity), comments={
                'totalCount': 1, 'pageInfo': {'hasNextPage': False, 'endCursor': None},
                'nodes': [comment(dict(doc, head_sha=earlier, head_ancestors=[earlier]))]})}}}
        scoped.collect_comments(later_identity, 'fixture', lambda *_a: copy.deepcopy(moved),
                                (later, earlier))
        # The same authorization, but with no ancestry proof supplied, must not carry.
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(later_identity, 'fixture', lambda *_a: copy.deepcopy(moved), None)
        # Nor when the owner's commit is not on this branch's history at all.
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(later_identity, 'fixture', lambda *_a: copy.deepcopy(moved),
                                    (later,))
        # ... but an authorization for an unrelated commit grants nothing.
        unrelated = {'data': {'repository': {'pullRequest': dict(
            pr_base_fields(later_identity), comments={
                'totalCount': 1, 'pageInfo': {'hasNextPage': False, 'endCursor': None},
                'nodes': [comment(dict(doc, head_sha='e' * 40,
                                       head_ancestors=['e' * 40]))]})}}}
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(later_identity, 'fixture', lambda *_a: copy.deepcopy(unrelated),
                                    (later, earlier))

        bad = [
            dict(doc, head_ancestors=[]),
            dict(doc, head_ancestors=[identity.head] * 3),
            dict(doc, head_ancestors=['not-a-sha']),
            dict(doc, head_ancestors=[identity.head, 'e' * 40]),      # not on this branch
            dict(doc, head_ancestors=identity.head),                  # wrong type
            dict(doc, head_ancestors=[identity.head] * (scoped.MAX_AUTHORIZED_HEADS + 1)),
            dict(doc, youtube_publish_authorized=True),                # denial must stay
            dict(doc, protected_reads_authorized=True),
            dict(doc, history_blob_reads_authorized=True),
            dict(doc, independent_review_claimed=True),
            dict(doc, owner='someone-else'),
            dict(doc, repository='someone/else'),
            dict(doc, branch='arena/other'),
            dict(doc, schema='OTHER_MARKER'),
            {k: v for k, v in doc.items() if k != 'head_ancestors'},
        ]
        for variant in bad:
            item = copy.deepcopy(page)
            item['data']['repository']['pullRequest']['comments']['nodes'] = [comment(variant)]
            with self.subTest(variant=variant), self.assertRaises(scoped.ScopeError):
                scoped.collect_comments(identity, 'fixture', lambda *_a, i=item: copy.deepcopy(i), ancestors)
        # An unlisted, off-branch head is still rejected even when the list is valid.
        foreign_identity = scoped.Identity(identity.number, identity.branch, identity.base,
                                           'e' * 40, identity.workflow_sha, identity.event)
        foreign = {'data': {'repository': {'pullRequest': dict(
            pr_base_fields(foreign_identity),
            comments=copy.deepcopy(page['data']['repository']['pullRequest']['comments']))}}}
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(identity, 'fixture', lambda *_a: copy.deepcopy(foreign), ancestors)
        # Two marked owner comments stay ambiguous and fail closed.
        both = copy.deepcopy(page)
        both['data']['repository']['pullRequest']['comments'].update(
            totalCount=2, nodes=[comment(), comment()])
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_comments(identity, 'fixture', lambda *_a: copy.deepcopy(both), ancestors)
        self.assertEqual(set(names), {'databaseId', 'author', 'body'})

    def test_strict_scope_control_rejects_out_of_scope_excluded_and_control_changes(self):
        identity = self.standard
        allowed = scoped.SCOPED_PATHS - scoped.CONTROL_PATHS
        for path, kind in (('state/restore-receipt.json', 'MODIFIED'), ('unreviewed.txt', 'ADDED'),
                           ('README.md', 'RENAMED'), ('README.md', 'COPIED'),
                           ('scripts/../README.md', 'MODIFIED'), ('.git/config', 'MODIFIED'),
                           ('trading/bot.py', 'ADDED'), ('docs/archive.zip', 'ADDED'),
                           (scoped.WORKFLOW, 'MODIFIED'), (scoped.VERIFIER, 'MODIFIED'),
                           (scoped.SCANNER_REQUIREMENTS, 'MODIFIED')):
            item = files_page(identity, [{'path': path, 'changeType': kind}])
            with self.subTest(path=path, kind=kind), self.assertRaises(scoped.ScopeError):
                scoped.collect_changed_files(identity, 'fixture', lambda *_a: copy.deepcopy(item), allowed)
        # Out-of-scope file hidden on page 2 must fail closed
        page2_bad = {
            None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}],
                             total=2, has_next=True, end_cursor='p1'),
            'p1': files_page(identity, [{'path': 'AGENTS.md', 'changeType': 'MODIFIED'}],
                             total=2, has_next=False, end_cursor='p2'),
        }
        with self.assertRaises(scoped.ScopeError):
            scoped.collect_changed_files(identity, 'fixture',
                                         lambda _p, _t, pl: copy.deepcopy(page2_bad[pl['variables']['after']]),
                                         allowed)
        # Dedicated bootstrap must reject changes outside BOOTSTRAP_ALLOWED_CHANGES
        f_bad = {None: files_page(self.identity, [{'path': 'main.py', 'changeType': 'MODIFIED'}])}
        c_ok = {None: comments_page(self.identity, [owner_comment(self.identity)])}
        h_ok = {None: history_page(self.identity, [self.identity.head, self.identity.base])}
        router = make_router(self.identity, f_bad, c_ok, h_ok, self.head_tree, self.running_tree, self.base_tree)
        with self.assertRaises(scoped.ScopeError):
            scoped.verify_live(self.identity, 'fixture', router)

    def test_test_support_catalog_hash_and_read_only_blobs_are_bound(self):
        scoped.validate_test_support_catalog_tree(self.head_tree)
        changed_catalog = copy.deepcopy(self.head_tree)
        next(row for row in changed_catalog['tree'] if row['path'] == scoped.TEST_SUPPORT_CATALOG)['sha'] = 'f' * 40
        with self.assertRaises(scoped.ScopeError):
            scoped.validate_test_support_catalog_tree(changed_catalog)
        changed_support = copy.deepcopy(self.head_tree)
        support = next(iter(scoped.TEST_SUPPORT_PATHS))
        next(row for row in changed_support['tree'] if row['path'] == support)['sha'] = 'e' * 40
        with self.assertRaises(scoped.ScopeError):
            scoped.validate_bootstrap_base_tree(changed_support, self.base_tree)

    def test_tree_controls_excluded_immutability_and_stop_paths_fail_closed(self):
        tree = copy.deepcopy(self.std_head)
        tree['truncated'] = True
        with self.assertRaises(scoped.ScopeError):
            scoped.validate_tree(tree, self.std_running)
        # Protected blob alias in HEAD
        tree = copy.deepcopy(self.std_head)
        protected = next(row['sha'] for row in tree['tree'] if row['path'] in scoped.EXCLUDED_PATHS)
        next(row for row in tree['tree'] if row['path'] == 'README.md')['sha'] = protected
        with self.assertRaises(scoped.ScopeError):
            scoped.validate_tree(tree, self.std_running)
        # Modified excluded path between base and head fails when check_excluded_unchanged=True
        tree = copy.deepcopy(self.std_head)
        next(row for row in tree['tree'] if row['path'] in scoped.EXCLUDED_PATHS)['sha'] = '9' * 40
        with self.assertRaises(scoped.ScopeError):
            scoped.validate_tree(tree, self.std_base, check_excluded_unchanged=True)
        # Tracked STOP (case-insensitive) in head or reference fails closed
        for stop_name in ('STOP', 'stop', 'STOP/halt'):
            tree = copy.deepcopy(self.std_head)
            tree['tree'].append({'path': stop_name, 'mode': '100644', 'type': 'blob', 'sha': 'c' * 40})
            with self.subTest(stop_name=stop_name), self.assertRaises(scoped.ScopeError):
                scoped.validate_tree(tree, self.std_running)
        # Control blob drift against running or base fails closed
        for control in scoped.CONTROL_PATHS:
            ref = copy.deepcopy(self.std_running)
            next(row for row in ref['tree'] if row['path'] == control)['sha'] = 'e' * 40
            with self.subTest(control=control), self.assertRaises(scoped.ScopeError):
                scoped.validate_tree(self.std_head, ref)

    def test_bootstrap_is_exact_strictly_from_main_and_rejects_pr73_or_target(self):
        for identity in (
            scoped.Identity(scoped.BOOTSTRAP_PR, 'arena/4d8f4850-youtube-uploader',
                            scoped.BOOTSTRAP_BASE, 'a' * 40, 'b' * 40, 'pull_request'),
            scoped.Identity(scoped.BOOTSTRAP_PR, scoped.BOOTSTRAP_BRANCH,
                            'c' * 40, 'a' * 40, 'b' * 40, 'pull_request'),
            scoped.Identity(75, 'arena/other', 'c' * 40, 'a' * 40, 'b' * 40, 'pull_request_target'),
        ):
            with self.subTest(), self.assertRaises(scoped.ScopeError):
                scoped.validate_identity(identity)
        self.assertTrue(scoped.is_bootstrap_identity(self.identity))
        target_bootstrap = scoped.Identity(
            scoped.BOOTSTRAP_PR, scoped.BOOTSTRAP_BRANCH, scoped.BOOTSTRAP_BASE,
            'a' * 40, scoped.BOOTSTRAP_BASE, 'pull_request_target',
        )
        scoped.validate_identity(target_bootstrap)
        self.assertFalse(scoped.is_bootstrap_identity(target_bootstrap))
        # PR #73 is never a bootstrap PR
        pr73 = scoped.Identity(73, 'arena/4d8f4850-youtube-uploader', scoped.BOOTSTRAP_BASE,
                               'a' * 40, 'b' * 40, 'pull_request')
        self.assertFalse(scoped.is_bootstrap_identity(pr73))
        # Exact bootstrap passes with pinned base controls and the separately authorized data catalog.
        expected_changes = frozenset({
            scoped.WORKFLOW,
            scoped.VERIFIER,
            'config/free-tool-pins.json',
            'docs/FREE-TOOL-CHAINS.md',
            'scripts/free_tool_fallback_chains.py',
            'state/free-tool-fallback-chains.json',
            'tests/test_free_tool_fallback_chains.py',
            'scripts/free_llm_adapter.py',
            'tests/test_free_llm_adapter.py',
            'scripts/hf_storage_adapter.py',
            'tests/test_hf_storage_adapter.py',
            'scripts/qwen_local_brain.py',
            'tests/test_qwen_local_brain.py',
            'scripts/brain_chain_proof.py',
            '.github/workflows/brain-chain-proof.yml',
            'scripts/free_llm_adapter.py',
            'tests/test_free_llm_adapter.py',
            'scripts/free_tool_fallback_chains.py',
            'tests/test_free_tool_fallback_chains.py',
            'scripts/empire_clone_to_hf.py',
            'tests/test_empire_clone_to_hf.py',
            '.github/workflows/empire-lifetime-clone.yml',
            'config/pipeline-registry.json',
            'kit-source-v11.23/app/config/pipeline-registry.json',
            'scripts/ch1_script_writer.py',
            'tests/test_ch1_script_writer.py',

            'docs/scoped-pr-validation.md',
            'tests/test_scoped_pr_validation.py',
            'scripts/youtube_unlist_executor.py',
            'tests/test_youtube_unlist_executor.py',
            'scripts/telegram_render_dedup.py',
            'tests/test_cross_channel_quality_and_dedup.py',
            '.github/workflows/unlist-approval.yml',
            '.github/workflows/unlist-lane-doctor.yml',
            'config/pipeline-registry.json',
            'scripts/ch1_youtube_oauth_consent.py',
            'tests/test_ch1_youtube_oauth_consent.py',
            'deployment/ch1_ch2_worker/Dockerfile',
            'deployment/tests/test_ch1_ch2_worker.py',
            'deployment/railway/ch1-ch2-worker.ts',
            'deployment/vps/ch1-ch2-worker.service.example',
            'deployment/ch1_ch2_worker/Dockerfile.one-roof',
            'deployment/ch1_ch2_worker/Dockerfile.one-roof.dockerignore',
            'render.yaml',
            'scripts/one_roof_live_snapshot.py',
            'tests/test_one_roof_live_snapshot.py',
            '.github/workflows/one-roof-live-snapshot.yml',
            'docs/ONE-ROOF-STATUS.md',
            'docs/ONE-ROOF-LIVE.md',
            'state/one-roof-live.json',
            'Dockerfile',
            '.dockerignore',
            'scripts/production_scoreboard.py',
            'tests/test_production_scoreboard.py',
            'docs/SCOREBOARD.md',
            'state/production-readiness.json',
            '.github/workflows/one-roof-live-snapshot.yml',
            'docs/AUDIT-ALL-SURFACES.md',
            'state/youtube-publish-receipts/ch1-2026-12-07-video-ids.json',
            'config/scoped-pr-test-support.json',
            'scripts/ultimate_status.py',
            'tests/test_ultimate_status_safety.py',
            'tests/test_backend_audit_receipt_hook.py',
            'config/canon-execution-lock.json',
            'state/backend-audit-receipt.json',
            'state/safe-mutation-evidence.json',
            'state/security-control-center.json',
            'config/ultimate-master-workboard.json',
            'dashboard/ultimate-workboard.html',
            'kit-source-v11.23/app/config/ultimate-master-workboard.json',
            'kit-source-v11.23/app/config/pipeline-registry.json',
            'tests/test_ch2_master_ingest.py',
            'scripts/ch2_master_ingest.py',
            '.github/workflows/ch2-master-release.yml',
            # PR #467: rename wiring only — identity checks plus the tests pinning them.
            'scripts/ch1_youtube_oauth_consent.py',
            'tests/test_ch1_youtube_oauth_consent.py',
            'scripts/owner_validation_authorization.py',
            'tests/test_owner_validation_authorization.py',
            'tests/test_ci_checkout_scope.py',
            # PR #473: scoring honesty only — the exact detector files whose
            # hand-written False / hard-coded scores were replaced by real
            # evidence, plus the tests that pin the new "a declared render must
            # exist" guard. No scope becomes broader than these named files.
            'scripts/overall_empire_score.py',
            'tests/test_overall_empire_score.py',
            'scripts/instagram_readiness_gate.py',
            'tests/test_instagram_readiness_gate.py',
            'scripts/git_transport_preflight.py',
            'tests/test_git_transport_preflight.py',
            'tests/test_channel_readiness_notifier.py',
            'tests/test_empire_24x7_watchdog.py',
            'tests/test_instagram_cinema_and_resumable.py',
            'instagram/production/first-post-manifest.json',
            'instagram/production/drafts/IG-DAILY-LATEST.json',
            'instagram/production/rendered/IG-DAILY-LATEST.mp4',
            # Control-pinned scripts the batch must correct, named explicitly:
            # these are catalog entries, so CONTROL_PATHS inherits them and only
            # a bootstrap may update them.
            'scripts/ch3_readiness_gate.py',
            'tests/test_ch3_readiness_gate.py',
            'scripts/v1_delete_audit.py',
            'tests/test_v1_delete_audit.py',
            '.gitignore',
            'tests/test_ch3_live_feed_and_publish.py',
        })
        # PR #505 re-pin: the exact files this bootstrap edits, so the pin cannot
        # drift into "whatever the branch happens to touch".
        expected_changes |= {
            '.github/workflows/envcheck.yml',
            'docs/EMPIRE-AUDIT-VERIFIED.md',
            '.github/workflows/ch1-daily-produce.yml',
            '.github/workflows/control-plane.yml',
            'channel-kits/ch2/kit.json',
            'config/operator-command-contract.json',
            'config/owner-voice-theme-preferences.json',
            'config/ultimate-master-workboard.json',
            'dashboard/ultimate-workboard.html',
            'docs/FREE-TOOL-CHAINS.md',
            'docs/scoped-pr-validation.md',
            'kit-source-v11.23/app/config/operator-command-contract.json',
            'kit-source-v11.23/app/config/ultimate-master-workboard.json',
            'scripts/ch1_daily_autopilot.py',
            'scripts/ch1_script_writer.py',
            'scripts/ch1_voiceover.py',
            'scripts/ch1_youtube_publish.py',
            'scripts/ch3_asset_render_engine.py',
            'scripts/empire_studio_assets.py',
            'scripts/overall_empire_score.py',
            'scripts/owner_voice_theme_heal.py',
            'scripts/scoped_pr_validation.py',
            'tests/test_ch1_daily_autopilot.py',
            'tests/test_ch1_owner_receipt_gate.py',
            'tests/test_ch1_script_writer.py',
            'tests/test_ch1_voiceover.py',
            'tests/test_ch1_youtube_publish.py',
            'tests/test_ch3_asset_render_engine.py',
            'tests/test_cross_channel_quality_and_dedup.py',
            'tests/test_kit_v1123_loop.py',
            'tests/test_overall_empire_score.py',
            'tests/test_scoped_pr_validation.py',
        }
        expected_changes |= {
            # PR #505: the owner-facing display rename of the brain proof workflow.
            '.github/workflows/empire-ai-brain-proof.yml',
        }
        expected_changes |= {
            # PR #521: the roof audit compares the CH1 Actions allowlist against
            # every ch1-*.yml actually present, so the two handoff workflows must
            # be registered, their pinned tests updated, and the data-only test
            # support catalog kept in step with the file it materializes.
            'config/channel-kit-registry.json',
            'config/scoped-pr-test-support.json',
            'tests/test_pillar_control_plane_report.py',
            'config/channel-kit-registry.json',
        }
        expected_changes |= {
            # PR #506: CH1 script-stage evidence needs a real CLI entry point and
            # the test that pins it; both are named scoped sources, not catalog.
            'scripts/ch1_workflow_status.py',
            'tests/test_ch1_workflow_status.py',
        }
        expected_changes |= {
            # PR #506: CH2 could not use the keyframes that already existed.
            'scripts/ch2_video_assembler.py',
            'tests/test_ch2_video_assembler.py',
        }
        expected_changes |= {
            # PR #508: CH3's renderer held one flat gradient card per shot, which
            # is the slideshow the owner rejected. It now uses the shared camera
            # engine (eased moves over layered plates) plus a motion regression
            # test that measures real frames from real ffmpeg encodes.
            'scripts/cinematic_scene_engine.py',
            'tests/test_ch3_cinematic_motion.py',
        }
        expected_changes |= {
            # PR #509: CH1's live blocker was a revoked refresh token, but every
            # failure collapsed into one opaque string and the committed state
            # file dropped the provider's reason entirely. Both now carry a
            # secret-redacted diagnostic, so the next failure is one line to read
            # instead of a runner to sit at.
            'scripts/empire_token_lifecycle.py',
            'scripts/empire_analytics_sync.py',
            'tests/test_empire_token_lifecycle.py',
            'tests/test_empire_analytics_sync.py',
        }
        expected_changes |= {
            # PR #510: the owner has no laptop, so the one-time consent could not
            # be run at a desktop. This is the browser-only bridge -- consent in
            # any browser, exchange in Actions -- with the same narrow scopes and
            # the same existing secret writer, plus tests that pin both.
            'scripts/ch1_youtube_consent_handoff.py',
            'tests/test_ch1_consent_handoff.py',
            'scripts/ch1_owner_control_handoff.py',
            'tests/test_ch1_owner_control_handoff.py',
            '.github/workflows/ch1-owner-control-handoff.yml',
            '.github/workflows/ch2-scope-widen.yml',
            '.github/workflows/ch1-consent-handoff.yml',
        }
        expected_changes |= {
            # PR #576: five paths that were refused by this lane with "changed
            # path outside scoped inputs", which is why fixes that made a gate
            # act on its own measurement could be written, tested, and still not
            # land. Registering them adds no permission: the allowlist is still
            # deny-by-default and every excluded path stays excluded.
            #
            #   ch2_render_technical_qc.py    - the picture count every publisher calls
            #   ch2_quality_gate_runner.py    - was pinned to one episode forever
            #   empire_auto_updater.py        - reported a host verdict it then ignored
            'scripts/ch2_render_technical_qc.py',
            'tests/test_ch2_render_technical_qc.py',
            'scripts/ch2_quality_gate_runner.py',
            'scripts/empire_auto_updater.py',
            'tests/test_empire_auto_updater.py',
        }
        expected_changes |= {
            # PR #581: CH3's draft never carried the duration its own premium gate
            # reads, so `length_fit_shorts` was unsatisfiable by construction.
            'scripts/ch3_live_feed.py',
            'tests/test_ch3_live_feed.py',
        }
        expected_changes |= {
            # PR #583: the premium gate graded CH3's base criterion without the
            # voice identity the CLI loads, and read the duration only from
            # extra. Registering the paths does not relax any check.
            'scripts/empire_premium_grade_gate.py',
            'tests/test_empire_premium_grade_gate.py',
            'tests/test_ch3_live_feed_and_publish.py',
        }
        expected_changes |= {
            # The workboard generator wrote only the master board, so the
            # packaged mirror drifted and the auto-update test sweep stayed red.
            'scripts/build_ultimate_workboard.py',
            'tests/test_build_ultimate_workboard.py',
        }
        expected_changes |= {
            'requirements-test.txt',
            '.github/workflows/empire-auto-update.yml',
        }
        expected_changes |= {
            'scripts/offline_backtest_engine.py',
            'tests/test_offline_backtest_engine.py',
        }
        expected_changes |= {
            'scripts/facebook_asset_render_engine.py',
            '.github/workflows/facebook-daily-produce.yml',
            'scripts/facebook_graph_publish.py',
            'tests/test_facebook_graph_publish.py',
            'tests/test_facebook_asset_render_engine.py',
            'tests/test_facebook_asset_render_integration.py',
        }
        expected_changes |= {
            # Nothing published without the owner's GO. Registering the lock, the
            # five publishers it gates, the workflows that read it and the tests
            # for both does not relax any check -- the lock can only remove a
            # refusal, and every lane's own gates still apply behind it.
            'config/owner-publish-lock.json',
            'scripts/owner_publish_lock.py',
            'tests/test_owner_publish_lock.py',
            'docs/OWNER-PUBLISH-LOCK.md',
            'scripts/ch2_youtube_publish.py',
            'scripts/ch3_youtube_publish.py',
            'scripts/instagram_graph_publish.py',
            'tests/test_ch2_youtube_publish.py',
            'tests/test_ch3_youtube_publish.py',
            'tests/test_instagram_graph_publish.py',
            'tests/test_instagram_cinema_and_resumable.py',
            'tests/test_one_roof_wiring_and_publishers.py',
            '.github/workflows/ch1-daily-produce.yml',
            '.github/workflows/ch1-publish-approved.yml',
            '.github/workflows/ch3-daily-produce.yml',
            '.github/workflows/instagram-daily-produce.yml',
            'tests/test_cross_channel_quality_and_dedup.py',
            # The same change lands the CH2 luxury tier on the render QC it runs.
            '.github/workflows/ch2-daily-produce.yml',
            'tests/test_ch2_autonomy_dedup_and_strict_qc.py',
            # The drift audit, and the 24/7 loop that now runs it.
            'scripts/publish_gate_drift_audit.py',
            'tests/test_publish_gate_drift_audit.py',
            'scripts/empire_auto_updater.py',
            # The auto-approve switch must yield to the owner lock, and the
            # exposure record must exist to answer "what went out".
            'scripts/ch1_telegram_publish_gate.py',
            'tests/test_ch1_telegram_publish_gate.py',
            'tests/test_ch1_daily_autopilot.py',
            'scripts/publish_exposure_audit.py',
            'tests/test_publish_exposure_audit.py',
        }
        expected_changes |= {
            # The offline fallback renderer and its regression suite: distinct
            # per-seed scene compositions, registered so the fix lands reviewed.
            'scripts/ch1_video_assembler.py',
            'tests/test_ch1_video_assembler.py',
        }
        expected_changes |= {
            # The dated official-policy receipt this bootstrap produces so the
            # CH2 pre-render policy gate can verify instead of staying pending,
            # plus the gate test that had to become hermetic once it exists.
            'toonbaazi/output/tb-s01e01/evidence/platform-policy-review.json',
            'tests/test_platform_policy_review_gate.py',
        }
        self.assertEqual(scoped.BOOTSTRAP_ALLOWED_CHANGES, expected_changes)
        # GitHub pages changed files at PAGE_SIZE, so a bootstrap over 100 paths must
        # be served in pages here too; a single oversized page is itself refused.
        ordered = sorted(expected_changes)
        f_ok = {}
        cursor = None
        for start in range(0, len(ordered), scoped.PAGE_SIZE):
            chunk = ordered[start:start + scoped.PAGE_SIZE]
            following = start + scoped.PAGE_SIZE
            next_cursor = f'page{start}' if following < len(ordered) else None
            f_ok[cursor] = files_page(
                self.identity,
                [{'path': path, 'changeType': 'MODIFIED'} for path in chunk],
                total=len(ordered), has_next=next_cursor is not None,
                end_cursor=next_cursor,
            )
            cursor = next_cursor
        c_ok = {None: comments_page(self.identity, [owner_comment(self.identity)])}
        h_ok = {None: history_page(self.identity, [self.identity.head, self.identity.base])}
        router = make_router(self.identity, f_ok, c_ok, h_ok, self.head_tree, self.running_tree, self.base_tree)
        scoped.verify_live(self.identity, 'fixture', router)
        # Tampered base control blob on bootstrap fails closed
        bad_base = copy.deepcopy(self.base_tree)
        next(row for row in bad_base['tree'] if row['path'] == scoped.VERIFIER)['sha'] = 'f' * 40
        bad_router = make_router(self.identity, f_ok, c_ok, h_ok, self.head_tree, self.running_tree, bad_base)
        with self.assertRaises(scoped.ScopeError):
            scoped.verify_live(self.identity, 'fixture', bad_router)

    def test_future_pr_control_files_must_match_live_base(self):
        identity = self.standard
        f_ok = {None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}])}
        c_ok = {None: comments_page(identity, [owner_comment(identity)])}
        h_ok = {None: history_page(identity, [identity.head, identity.base])}
        for path in scoped.CONTROL_PATHS:
            bad_base = copy.deepcopy(self.std_base)
            next(row for row in bad_base['tree'] if row['path'] == path)['sha'] = 'e' * 40
            router = make_router(identity, f_ok, c_ok, h_ok, self.std_head, self.std_running, bad_base)
            with self.subTest(path=path), self.assertRaises(scoped.ScopeError):
                scoped.verify_live(identity, 'fixture', router)
        ok_router = make_router(identity, f_ok, c_ok, h_ok, self.std_head, self.std_running, self.std_base)
        scoped.verify_live(identity, 'fixture', ok_router)

    def test_live_check_observes_two_identical_authorization_snapshots(self):
        identity = self.standard
        f_ok = {None: files_page(identity, [{'path': 'README.md', 'changeType': 'MODIFIED'}])}
        c_ok = {None: comments_page(identity, [owner_comment(identity)])}
        h_ok = {None: history_page(identity, [identity.head, identity.base])}
        router = make_router(identity, f_ok, c_ok, h_ok, self.std_head, self.std_running, self.std_base)
        scoped.verify_live(identity, 'fixture', router)
        seen_comment_calls = 0
        def mutating(path, token, payload=None):
            nonlocal seen_comment_calls
            result = router(path, token, payload)
            if path == '/graphql' and 'comments(first:100' in payload['query']:
                seen_comment_calls += 1
                if seen_comment_calls == 2:
                    result['data']['repository']['pullRequest']['comments']['nodes'].append(
                        {'databaseId': 999, 'author': None, 'body': 'added mid-run'}
                    )
                    result['data']['repository']['pullRequest']['comments']['totalCount'] = 2
            return result
        with self.assertRaises(scoped.ScopeError):
            scoped.verify_live(identity, 'fixture', mutating)

    def test_scoped_tests_are_unprivileged_and_fresh_guards_share_trusted_code(self):
        workflow = WORKFLOW.read_text()
        self.assertIn('  pull_request_target:\n', workflow)
        scoped_job = workflow.split('\n  scoped_pr:\n', 1)[1].split('\n  scoped_final:\n', 1)[0]
        final_job = workflow.split('\n  scoped_final:\n', 1)[1].split('\n  target_guard:\n', 1)[0]
        target_job = workflow.split('\n  target_guard:\n', 1)[1].split('\n  scoped_main:\n', 1)[0]
        self.assertIn("github.event_name == 'pull_request'", scoped_job)
        self.assertNotIn("github.event_name == 'pull_request_target'", scoped_job)
        self.assertIn("github.event_name == 'pull_request_target'", target_job)
        self.assertIn('--filter=blob:none --depth=1', scoped_job)
        self.assertIn('unset auth GH_TOKEN', scoped_job)
        self.assertIn('env -i PATH=', scoped_job)
        self.assertNotIn('GH_TOKEN', scoped_job.split('      - name: Run scoped safety regressions', 1)[1])
        self.assertNotRegex(scoped_job + final_job + target_job, r'(?m)^\s*-\s*uses:')
        self.assertIn('needs: [scoped_pr]', final_job)
        self.assertIn('needs.scoped_pr.result', final_job)
        self.assertNotIn('upload-artifact', workflow.lower())
        self.assertIn("SCOPED_TEST_STEP_OUTCOME: ${{ steps.scoped_tests.outcome }}", scoped_job)
        self.assertIn("if os.environ.get('SCOPED_TEST_STEP_OUTCOME') == 'failure':", scoped_job)
        self.assertIn('Sanitized scoped-test summary; full log passed offline secret scan.', scoped_job)
        self.assertIn('::notice title=Scoped test summary::$line', scoped_job)
        self.assertIn(r"re.search(r'\b(test_[A-Za-z0-9_]{1,160})\b', line)", scoped_job)
        self.assertIn(r"re.finditer(r'\bsize=([0-9]{1,6})\b', line)", scoped_job)
        self.assertNotIn('traceback.format_exc', scoped_job)
        embedded = scoped_job.split('          # BEGIN EMBEDDED SCOPED VERIFIER\n', 1)[1]
        embedded = embedded.split('          # This inline copy is validated', 1)[0]
        decoded = '\n'.join(line[10:] for line in embedded.splitlines()).rstrip()
        source = (ROOT / scoped.VERIFIER).read_text().split("\n\nif __name__ == '__main__':", 1)[0].rstrip()
        self.assertEqual(decoded, source)
        def recheck(job):
            return job.split('          # BEGIN CLEAN-RUNNER SCOPED RECHECK\n', 1)[1].split(
                '          # END CLEAN-RUNNER SCOPED RECHECK', 1
            )[0]
        self.assertEqual(recheck(final_job), recheck(target_job))

    def test_precheckout_embedded_code_accepts_only_live_scoped_fixture(self):
        workflow = WORKFLOW.read_text().split('\n  scoped_pr:\n', 1)[1]
        block = workflow.split('      - name: Verify scoped owner authorization before checkout\n', 1)[1].split(
            '\n      - name: Fetch exact scoped checkout', 1
        )[0]
        lines = block.splitlines()
        start = lines.index('        run: |') + 1
        shell = '\n'.join(line[10:] for line in lines[start:])
        identity = self.identity
        f_pages = {
            '': files_page(identity, [{'path': scoped.WORKFLOW, 'changeType': 'MODIFIED'}],
                           total=2, has_next=True, end_cursor='fp1'),
            'fp1': files_page(identity, [{'path': scoped.VERIFIER, 'changeType': 'MODIFIED'}],
                              total=2, has_next=False, end_cursor='fp2'),
        }
        c_pages = {
            '': comments_page(identity, [{'databaseId': 1, 'author': None, 'body': 'first'}],
                              total=2, has_next=True, end_cursor='cp1'),
            'cp1': comments_page(identity, [owner_comment(identity, database_id=2)],
                                 total=2, has_next=False, end_cursor='cp2'),
        }
        h_pages = {
            '': history_page(identity, [identity.head, 'd' * 40], has_next=True, end_cursor='hp1'),
            'hp1': history_page(identity, [identity.base], has_next=False, end_cursor='hp2'),
        }
        with tempfile.TemporaryDirectory(prefix='scoped-precheck-') as tmp:
            root = Path(tmp)
            (root / 'event.json').write_text(json.dumps(event(identity)))
            (root / 'files.json').write_text(json.dumps(f_pages))
            (root / 'comments.json').write_text(json.dumps(c_pages))
            (root / 'history.json').write_text(json.dumps(h_pages))
            (root / 'tree.json').write_text(json.dumps(self.head_tree))
            (root / 'running.json').write_text(json.dumps(self.running_tree))
            (root / 'base.json').write_text(json.dumps(self.base_tree))
            (root / 'output').touch()
            (root / 'sitecustomize.py').write_text(
                'import json, os, urllib.request\nfrom pathlib import Path\n'
                'class Response:\n'
                ' def __init__(self, req): self.req = req; self.status = 200; self.headers = {}\n'
                ' def geturl(self): return self.req.full_url\n'
                ' def read(self, _n):\n'
                '  p = Path(os.environ["FIXTURE_ROOT"]); u = self.req.full_url\n'
                '  if u.endswith("/graphql"):\n'
                '   pl = json.loads(self.req.data.decode()); cur = pl["variables"].get("after") or ""\n'
                '   q = pl["query"]\n'
                '   f = "files.json" if "files(first:100" in q else "comments.json" if "comments(first:100" in q else "history.json"\n'
                '   return json.dumps(json.loads((p / f).read_text())[cur]).encode()\n'
                '  n = "tree.json" if os.environ["PR_HEAD"] in u else "running.json" if os.environ["GITHUB_WORKFLOW_SHA"] in u else "base.json"\n'
                '  return (p / n).read_bytes()\n'
                ' def __enter__(self): return self\n'
                ' def __exit__(self, *args): pass\n'
                'class Opener:\n'
                ' def open(self, req, timeout): return Response(req)\n'
                'urllib.request.build_opener = lambda *args: Opener()\n'
            )
            env = {
                'PATH': '/usr/bin:/bin', 'HOME': tmp, 'PYTHONPATH': tmp, 'FIXTURE_ROOT': tmp,
                'SCOPED_TEST_SUPPORT_CATALOG': str(ROOT / scoped.TEST_SUPPORT_CATALOG),
                'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': scoped.REPOSITORY,
                'GITHUB_EVENT_NAME': identity.event, 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                'GITHUB_WORKFLOW_SHA': identity.workflow_sha, 'GITHUB_OUTPUT': str(root / 'output'),
                'PR_NUMBER': str(identity.number), 'PR_BASE': identity.base, 'PR_HEAD': identity.head,
                'PR_HEAD_REF': identity.branch, 'PR_HEAD_REPOSITORY': scoped.REPOSITORY,
                'GH_TOKEN': 'fixture', 'CONTROL_PLANE_STOP': '',
            }
            def run(extra=None):
                return subprocess.run(['bash', '-c', shell], cwd=root, env={**env, **(extra or {})},
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            output = (root / 'output').read_text()
            self.assertEqual(set(output.splitlines()[1:-1]), {'/' + p for p in scoped.SCOPED_PATHS})
            self.assertNotEqual(run({'CONTROL_PLANE_STOP': ' YeS '}).returncode, 0)
            self.assertNotEqual(run({'PR_NUMBER': '75'}).returncode, 0)
            # Out-of-scope file on page 2 must fail closed
            bad_files = copy.deepcopy(f_pages)
            bad_files['fp1']['data']['repository']['pullRequest']['files']['nodes'][0]['path'] = 'AGENTS.md'
            (root / 'files.json').write_text(json.dumps(bad_files))
            self.assertNotEqual(run().returncode, 0)
            (root / 'files.json').write_text(json.dumps(f_pages))
            # Bad author on page 2 comment must fail closed
            bad_comments = copy.deepcopy(c_pages)
            bad_comments['cp1']['data']['repository']['pullRequest']['comments']['nodes'][0]['author']['login'] = 'other'
            (root / 'comments.json').write_text(json.dumps(bad_comments))
            self.assertNotEqual(run().returncode, 0)
            (root / 'comments.json').write_text(json.dumps(c_pages))
            # Protected blob alias in head tree must fail closed
            bad_tree = copy.deepcopy(self.head_tree)
            protected = next(r['sha'] for r in bad_tree['tree'] if r['path'] in scoped.EXCLUDED_PATHS)
            next(r for r in bad_tree['tree'] if r['path'] == 'README.md')['sha'] = protected
            (root / 'tree.json').write_text(json.dumps(bad_tree))
            self.assertNotEqual(run().returncode, 0)

    def test_clean_runner_recheck_binds_fetched_code_and_owner_metadata(self):
        job = WORKFLOW.read_text().split('\n  scoped_final:\n', 1)[1].split('\n  target_guard:\n', 1)[0]
        inline = job.split('          # BEGIN CLEAN-RUNNER SCOPED RECHECK\n', 1)[1]
        inline = inline.split('          # END CLEAN-RUNNER SCOPED RECHECK', 1)[0]
        code = '\n'.join(line[10:] if line else '' for line in inline.splitlines())
        source = (ROOT / scoped.VERIFIER).read_bytes()
        oid = hashlib.sha1(b'blob ' + str(len(source)).encode() + b'\0' + source).hexdigest()
        metadata = {
            'type': 'file', 'path': scoped.VERIFIER, 'encoding': 'base64',
            'size': len(source), 'sha': oid, 'content': base64.b64encode(source).decode(),
        }
        identity = self.identity
        f_pages = {'': files_page(identity, [{'path': scoped.VERIFIER, 'changeType': 'MODIFIED'}])}
        c_pages = {'': comments_page(identity, [owner_comment(identity)])}
        h_pages = {'': history_page(identity, [identity.head, identity.base])}
        with tempfile.TemporaryDirectory(prefix='fresh-scoped-check-') as tmp:
            root = Path(tmp)
            for name, value in (('event', event(identity)), ('files', f_pages), ('comments', c_pages),
                                ('history', h_pages), ('tree', self.head_tree), ('running', self.running_tree),
                                ('base', self.base_tree), ('source', metadata)):
                (root / (name + '.json')).write_text(json.dumps(value))
            (root / 'sitecustomize.py').write_text(
                'import json, os, urllib.request\nfrom pathlib import Path\n'
                'class Response:\n'
                ' def __init__(self, req): self.req = req; self.status = 200; self.headers = {}\n'
                ' def geturl(self): return self.req.full_url\n'
                ' def read(self, _n):\n'
                '  u = self.req.full_url; p = Path(os.environ["FIXTURE_ROOT"])\n'
                '  if "/contents/" in u: return (p / "source.json").read_bytes()\n'
                '  if u.endswith("/graphql"):\n'
                '   pl = json.loads(self.req.data.decode()); cur = pl["variables"].get("after") or ""\n'
                '   q = pl["query"]\n'
                '   f = "files.json" if "files(first:100" in q else "comments.json" if "comments(first:100" in q else "history.json"\n'
                '   return json.dumps(json.loads((p / f).read_text())[cur]).encode()\n'
                '  n = "tree.json" if os.environ["PR_HEAD"] in u else "running.json" if os.environ["GITHUB_WORKFLOW_SHA"] in u else "base.json"\n'
                '  return (p / n).read_bytes()\n'
                ' def __enter__(self): return self\n'
                ' def __exit__(self, *args): pass\n'
                'class Opener:\n'
                ' def open(self, req, timeout): return Response(req)\n'
                'urllib.request.build_opener = lambda *args: Opener()\n'
            )
            env = {
                'PATH': '/usr/bin:/bin', 'HOME': tmp, 'PYTHONPATH': tmp, 'FIXTURE_ROOT': tmp,
                'SCOPED_TEST_SUPPORT_CATALOG': str(ROOT / scoped.TEST_SUPPORT_CATALOG),
                'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': scoped.REPOSITORY,
                'GITHUB_EVENT_NAME': identity.event, 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                'GITHUB_WORKFLOW_SHA': identity.workflow_sha, 'PR_NUMBER': str(identity.number),
                'PR_BASE': identity.base, 'PR_HEAD': identity.head,
                'PR_HEAD_REF': identity.branch, 'PR_HEAD_REPOSITORY': scoped.REPOSITORY,
                'GH_TOKEN': 'fixture', 'CONTROL_PLANE_STOP': '',
            }
            def run():
                return subprocess.run([sys.executable, '-c', code], cwd=root, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            self.assertEqual(run().returncode, 0)
            tampered = dict(metadata, sha='f' * 40)
            (root / 'source.json').write_text(json.dumps(tampered))
            self.assertNotEqual(run().returncode, 0)
            (root / 'source.json').write_text(json.dumps(metadata))
            invalid = copy.deepcopy(c_pages)
            invalid['']['data']['repository']['pullRequest']['comments']['nodes'][0]['author']['login'] = 'not-owner'
            (root / 'comments.json').write_text(json.dumps(invalid))
            self.assertNotEqual(run().returncode, 0)


class SyntheticSparseCheckoutTests(unittest.TestCase):
    def git(self, root, *args, input=None):
        env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(root),
               'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
               'GIT_TERMINAL_PROMPT': '0'}
        return subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', *args], cwd=root, env=env,
                              input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout.decode().strip()

    def test_filtered_shallow_sparse_fixture_and_source_tampering(self):
        with tempfile.TemporaryDirectory(prefix='scoped-git-fixture-') as tmp:
            root = Path(tmp)
            source = root / 'source'
            source.mkdir()
            self.git(source, 'init', '-q')
            self.git(source, 'config', 'uploadpack.allowFilter', 'true')
            for i, path in enumerate(sorted(scoped.SCOPED_PATHS | scoped.EXCLUDED_PATHS)):
                file = source / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(f'synthetic fixture {i}\n')
            self.git(source, 'add', '.')
            self.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                     '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
            head = self.git(source, 'rev-parse', 'HEAD')
            target = root / 'checkout'
            target.mkdir()
            bindir = root / 'bin'
            bindir.mkdir()
            wrapper = bindir / 'git'
            wrapper.write_text(
                '#!/bin/sh\nif [ "$1" = remote ] && [ "$2" = add ] && [ "$3" = origin ]; then\n'
                '  exec /usr/bin/git remote add origin "$FIXTURE_ORIGIN"\nfi\nexec /usr/bin/git "$@"\n'
            )
            wrapper.chmod(0o755)
            block = WORKFLOW.read_text().split(
                '      - name: Fetch exact scoped checkout without persisted credentials\n', 1
            )[1].split('\n      - name: Bind scoped checkout', 1)[0]
            lines = block.splitlines()
            start = lines.index('        run: |') + 1
            shell = '\n'.join(line[10:] for line in lines[start:])
            patterns = '\n' + '\n'.join('/' + p for p in sorted(scoped.SCOPED_PATHS)) + '\n'
            env = {
                'PATH': str(bindir) + ':/usr/bin:/bin', 'HOME': tmp, 'FIXTURE_ORIGIN': source.as_uri(),
                'GITHUB_WORKSPACE': str(target), 'GITHUB_REPOSITORY': scoped.REPOSITORY,
                'GH_TOKEN': 'synthetic-fixture-token', 'PR_HEAD': head, 'SCOPED_PATTERNS': patterns.strip(),
                'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                'GIT_ALLOW_PROTOCOL': 'file', 'GIT_TERMINAL_PROMPT': '0',
            }
            result = subprocess.run(['bash', '-c', shell], cwd=target, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertNotIn(b'synthetic-fixture-token', result.stdout + result.stderr)
            self.assertNotIn('synthetic-fixture-token', (target / '.git/config').read_text())
            identity = scoped.Identity(
                scoped.BOOTSTRAP_PR, scoped.BOOTSTRAP_BRANCH, scoped.BOOTSTRAP_BASE,
                head, 'b' * 40, 'pull_request',
            )
            scoped.verify_checkout(target, identity)
            self.assertFalse(any((target / p).exists() for p in scoped.EXCLUDED_PATHS))
            # Persisted extraheader must fail closed
            self.git(target, 'config', '--local', 'http.https://github.com/.extraheader', 'AUTHORIZATION: basic x')
            with self.assertRaises(scoped.ScopeError):
                scoped.verify_checkout(target, identity)
            self.git(target, 'config', '--local', '--unset-all', 'http.https://github.com/.extraheader')
            # Cone mode must fail closed
            self.git(target, 'config', 'core.sparseCheckoutCone', 'true')
            with self.assertRaises(scoped.ScopeError):
                scoped.verify_checkout(target, identity)
            self.git(target, 'config', '--unset', 'core.sparseCheckoutCone')
            # Tampered sparse patterns must fail closed
            sparse = target / '.git/info/sparse-checkout'
            sparse.write_text('\n' + patterns)
            with self.assertRaises(scoped.ScopeError):
                scoped.verify_checkout(target, identity)
            sparse.write_text(patterns)
            # Tampered file bytes must fail closed
            file = target / 'README.md'
            original = file.read_text()
            file.write_text('tampered')
            with self.assertRaises(scoped.ScopeError):
                scoped.verify_checkout(target, identity)
            file.write_text(original)
            # Unexpected untracked file must fail closed
            (target / 'unexpected.txt').write_text('synthetic')
            with self.assertRaises(scoped.ScopeError):
                scoped.verify_checkout(target, identity)


if __name__ == '__main__':
    unittest.main()
