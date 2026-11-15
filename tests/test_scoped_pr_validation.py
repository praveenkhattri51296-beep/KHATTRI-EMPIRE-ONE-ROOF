"""Synthetic fixtures for the separate, non-protected PR validation lane."""
import base64
import copy
import hashlib
import json
import os
import re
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


def fixture_identity():
    return scoped.Identity(66, scoped.BOOTSTRAP_BRANCH, scoped.BOOTSTRAP_BASE, 'a' * 40, 'b' * 40, 'pull_request')


def snapshot(identity):
    comment = scoped.MARKER + '\n' + json.dumps(scoped.expected_document(identity), sort_keys=True)
    pr = {
        'number': identity.number, 'state': 'OPEN', 'isCrossRepository': False,
        'baseRefOid': identity.base, 'headRefOid': identity.head,
        'baseRefName': 'main', 'headRefName': identity.branch,
        'baseRepository': {'nameWithOwner': scoped.REPOSITORY},
        'headRepository': {'nameWithOwner': scoped.REPOSITORY},
        'baseRef': {'target': {'__typename': 'Commit', 'oid': identity.base}},
        'headRef': {'target': {'__typename': 'Commit', 'oid': identity.head}},
        'changedFiles': 1,
        'files': {'totalCount': 1, 'pageInfo': {'hasNextPage': False},
                  'nodes': [{'path': 'README.md', 'changeType': 'MODIFIED'}]},
        'comments': {'totalCount': 1, 'pageInfo': {'hasNextPage': False},
                     'nodes': [{'databaseId': 123, 'author': {'login': scoped.OWNER}, 'body': comment}]},
    }
    return {'data': {'repository': {'pullRequest': pr, 'object': {
        '__typename': 'Commit', 'oid': identity.head,
        'history': {'nodes': [{'oid': identity.head}, {'oid': identity.base}]},
    }}}}


def trees():
    entries = [{'path': path, 'mode': '100644', 'type': 'blob',
                'sha': hashlib.sha1(path.encode()).hexdigest()}
               for path in sorted(scoped.SCOPED_PATHS | scoped.EXCLUDED_PATHS)]
    return {'truncated': False, 'tree': entries}, {'truncated': False, 'tree': copy.deepcopy(entries)}


def event(identity):
    return {'number': identity.number, 'repository': {'full_name': scoped.REPOSITORY},
            'pull_request': {'number': identity.number, 'state': 'open',
                             'head': {'sha': identity.head, 'ref': identity.branch,
                                      'repo': {'full_name': scoped.REPOSITORY}},
                             'base': {'sha': identity.base, 'ref': 'main',
                                      'repo': {'full_name': scoped.REPOSITORY}}}}


class ScopedMetadataTests(unittest.TestCase):
    def setUp(self):
        self.identity = fixture_identity()
        self.snapshot = snapshot(self.identity)
        self.tree, self.running = trees()

    def test_valid_exact_head_is_scoped_and_excludes_protected_paths(self):
        scoped.validate_snapshot(self.snapshot, self.identity)
        scoped.validate_tree(self.tree, self.running)
        self.assertEqual(scoped.EXCLUDED_PATHS, scope.EXCLUDED_PATHS)
        self.assertTrue(scoped.SCOPED_PATHS.isdisjoint(scoped.EXCLUDED_PATHS))
        self.assertFalse(scoped.expected_document(self.identity)['protected_reads_authorized'])
        self.assertFalse(scoped.expected_document(self.identity)['history_blob_reads_authorized'])
        self.assertFalse(scoped.expected_document(self.identity)['youtube_publish_authorized'])
        with patch.dict(os.environ, {'OWNER_VALIDATION_CONTEXT': 'owner-scoped-pr',
                                     'OWNER_VALIDATION_REPOSITORY': scoped.REPOSITORY,
                                     'OWNER_VALIDATION_PR': '66', 'GH_TOKEN': 'fixture'}, clear=True):
            self.assertFalse(full_auth.runtime_authorized(ROOT))

    def test_stale_head_base_branch_fork_and_ancestry_block(self):
        variants = []
        for key, value in (('number', 67), ('state', 'CLOSED'), ('isCrossRepository', True),
                           ('baseRefOid', 'f' * 40), ('headRefOid', 'f' * 40),
                           ('baseRefName', 'not-main'), ('headRefName', 'other')):
            item = copy.deepcopy(self.snapshot); item['data']['repository']['pullRequest'][key] = value; variants.append(item)
        item = copy.deepcopy(self.snapshot)
        item['data']['repository']['pullRequest']['headRepository']['nameWithOwner'] = 'foreign/repo'; variants.append(item)
        item = copy.deepcopy(self.snapshot)
        item['data']['repository']['object']['history']['nodes'] = [{'oid': self.identity.head}, {'oid': 'f' * 40}]; variants.append(item)
        item = copy.deepcopy(self.snapshot)
        item['data']['repository']['pullRequest']['baseRef']['target']['oid'] = 'f' * 40; variants.append(item)
        for item in variants:
            with self.subTest(), self.assertRaises(scoped.ScopeError):
                scoped.validate_snapshot(item, self.identity)

    def test_owner_comment_must_be_unique_exact_and_unambiguous(self):
        variants = []
        for value in (None, {'login': 'another-user'}):
            item = copy.deepcopy(self.snapshot); item['data']['repository']['pullRequest']['comments']['nodes'][0]['author'] = value; variants.append(item)
        for field, value in (('head_sha', 'f' * 40), ('base_sha', 'f' * 40),
                             ('protected_reads_authorized', True), ('history_blob_reads_authorized', True),
                             ('youtube_publish_authorized', True), ('pull_request', '66')):
            item = copy.deepcopy(self.snapshot); document = scoped.expected_document(self.identity); document[field] = value
            item['data']['repository']['pullRequest']['comments']['nodes'][0]['body'] = scoped.MARKER + '\n' + json.dumps(document)
            variants.append(item)
        item = copy.deepcopy(self.snapshot)
        body = item['data']['repository']['pullRequest']['comments']['nodes'][0]['body']
        item['data']['repository']['pullRequest']['comments']['nodes'][0]['body'] = body.replace('"pull_request": 66', '"pull_request": 66, "pull_request": 66')
        variants.append(item)
        item = copy.deepcopy(self.snapshot); conn = item['data']['repository']['pullRequest']['comments']
        conn['nodes'].append(copy.deepcopy(conn['nodes'][0])); conn['totalCount'] = 2; variants.append(item)
        item = copy.deepcopy(self.snapshot); item['data']['repository']['pullRequest']['comments']['pageInfo']['hasNextPage'] = True; variants.append(item)
        for item in variants:
            with self.subTest(), self.assertRaises(scoped.ScopeError):
                scoped.validate_snapshot(item, self.identity)

    def test_changed_path_and_tree_controls_fail_closed(self):
        for path, kind in (('state/restore-receipt.json', 'MODIFIED'), ('unreviewed.txt', 'ADDED'),
                           ('README.md', 'RENAMED'), ('README.md', 'COPIED')):
            item = copy.deepcopy(self.snapshot)
            item['data']['repository']['pullRequest']['files']['nodes'][0] = {'path': path, 'changeType': kind}
            with self.subTest(path=path, kind=kind), self.assertRaises(scoped.ScopeError):
                scoped.validate_snapshot(item, self.identity)
        tree = copy.deepcopy(self.tree); tree['truncated'] = True
        with self.assertRaises(scoped.ScopeError): scoped.validate_tree(tree, self.running)
        tree = copy.deepcopy(self.tree)
        protected = next(row['sha'] for row in tree['tree'] if row['path'] in scoped.EXCLUDED_PATHS)
        next(row for row in tree['tree'] if row['path'] == 'README.md')['sha'] = protected
        with self.assertRaises(scoped.ScopeError): scoped.validate_tree(tree, self.running)
        tree = copy.deepcopy(self.tree); tree['tree'].append({'path': 'STOP', 'mode': '100644', 'type': 'blob', 'sha': 'c' * 40})
        with self.assertRaises(scoped.ScopeError): scoped.validate_tree(tree, self.running)
        running = copy.deepcopy(self.running)
        next(row for row in running['tree'] if row['path'] == scoped.VERIFIER)['sha'] = 'e' * 40
        with self.assertRaises(scoped.ScopeError): scoped.validate_tree(self.tree, running)
        running = copy.deepcopy(self.running)
        next(row for row in running['tree'] if row['path'] == scoped.WORKFLOW)['sha'] = 'e' * 40
        with self.assertRaises(scoped.ScopeError): scoped.validate_tree(self.tree, running)

    def test_bootstrap_is_exact_and_future_metadata_runs_only_from_live_base(self):
        for identity in (scoped.Identity(66, 'arena/other', scoped.BOOTSTRAP_BASE, 'a'*40, 'b'*40, 'pull_request'),
                         scoped.Identity(66, scoped.BOOTSTRAP_BRANCH, 'c'*40, 'a'*40, 'b'*40, 'pull_request'),
                         scoped.Identity(66, scoped.BOOTSTRAP_BRANCH, scoped.BOOTSTRAP_BASE, 'a'*40, scoped.BOOTSTRAP_BASE, 'pull_request_target'),
                         scoped.Identity(67, 'arena/other', 'c'*40, 'a'*40, 'b'*40, 'pull_request_target')):
            with self.subTest(), self.assertRaises(scoped.ScopeError): scoped.validate_identity(identity)
        scoped.validate_identity(scoped.Identity(67, 'arena/other', 'c'*40, 'a'*40, 'b'*40, 'pull_request'))
        scoped.validate_identity(scoped.Identity(67, 'arena/other', 'c'*40, 'a'*40, 'c'*40, 'pull_request_target'))

    def test_future_pr_control_files_must_match_live_base(self):
        identity = scoped.Identity(67, 'arena/other', 'c'*40, 'a'*40, 'b'*40, 'pull_request')
        current = snapshot(identity)
        for path in (scoped.WORKFLOW, scoped.VERIFIER, scoped.SCANNER_REQUIREMENTS):
            base = copy.deepcopy(self.running)
            next(row for row in base['tree'] if row['path'] == path)['sha'] = 'e' * 40
            responses = iter([current, self.tree, self.running, base])
            with self.subTest(path=path), self.assertRaises(scoped.ScopeError):
                scoped.verify_live(identity, 'fixture', lambda *_args: next(responses))
        responses = iter([current, self.tree, self.running, self.running, current])
        scoped.verify_live(identity, 'fixture', lambda *_args: next(responses))

    def test_live_check_observes_two_identical_authorization_snapshots(self):
        results = iter([self.snapshot, self.tree, self.running, self.snapshot])
        scoped.verify_live(self.identity, 'fixture', lambda *_args: next(results))
        altered = copy.deepcopy(self.snapshot)
        altered['data']['repository']['pullRequest']['comments']['nodes'][0]['body'] += ' '
        results = iter([self.snapshot, self.tree, self.running, altered])
        with self.assertRaises(scoped.ScopeError):
            scoped.verify_live(self.identity, 'fixture', lambda *_args: next(results))

    def test_scoped_tests_are_unprivileged_and_fresh_guards_share_trusted_code(self):
        workflow = WORKFLOW.read_text()
        self.assertIn('  pull_request_target:\n', workflow)
        scoped_job = workflow.split('\n  scoped_pr:\n', 1)[1].split('\n  scoped_final:\n', 1)[0]
        final_job = workflow.split('\n  scoped_final:\n', 1)[1].split('\n  target_guard:\n', 1)[0]
        target_job = workflow.split('\n  target_guard:\n', 1)[1]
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
        embedded = scoped_job.split('          # BEGIN EMBEDDED SCOPED VERIFIER\n', 1)[1]
        embedded = embedded.split('          # This inline copy is validated', 1)[0]
        decoded = '\n'.join(line[10:] for line in embedded.splitlines()).rstrip()
        source = (ROOT / scoped.VERIFIER).read_text().split("\n\nif __name__ == '__main__':", 1)[0].rstrip()
        self.assertEqual(decoded, source)
        def recheck(job):
            return job.split('          # BEGIN CLEAN-RUNNER SCOPED RECHECK\n', 1)[1].split('          # END CLEAN-RUNNER SCOPED RECHECK', 1)[0]
        self.assertEqual(recheck(final_job), recheck(target_job))

    def test_precheckout_embedded_code_accepts_only_live_scoped_fixture(self):
        workflow = WORKFLOW.read_text().split('\n  scoped_pr:\n', 1)[1]
        block = workflow.split('      - name: Verify scoped owner authorization before checkout\n', 1)[1].split('\n      - name: Fetch exact scoped checkout', 1)[0]
        lines = block.splitlines(); start = lines.index('        run: |') + 1
        shell = '\n'.join(line[10:] for line in lines[start:])
        with tempfile.TemporaryDirectory(prefix='scoped-precheck-') as tmp:
            root = Path(tmp)
            (root / 'event.json').write_text(json.dumps(event(self.identity)))
            (root / 'snapshot.json').write_text(json.dumps(self.snapshot))
            (root / 'tree.json').write_text(json.dumps(self.tree))
            (root / 'running.json').write_text(json.dumps(self.running))
            (root / 'output').touch()
            # Intercept fixed-origin HTTP in this synthetic subprocess only.
            (root / 'sitecustomize.py').write_text('''import json, os, urllib.request\nfrom pathlib import Path\nclass Response:\n def __init__(self,req):\n  self.req=req; self.status=200\n def geturl(self): return self.req.full_url\n def read(self,_n):\n  p=Path(os.environ["FIXTURE_ROOT"]); u=self.req.full_url\n  n=("snapshot.json" if u.endswith("/graphql") else "tree.json" if os.environ["PR_HEAD"] in u else "running.json")\n  return (p/n).read_bytes()\n def __enter__(self): return self\n def __exit__(self,*args): pass\nclass Opener:\n def open(self,req,timeout): return Response(req)\nurllib.request.build_opener=lambda *args: Opener()\n''')
            env = {'PATH': '/usr/bin:/bin', 'HOME': tmp, 'PYTHONPATH': tmp, 'FIXTURE_ROOT': tmp,
                   'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': scoped.REPOSITORY,
                   'GITHUB_EVENT_NAME': self.identity.event, 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                   'GITHUB_WORKFLOW_SHA': self.identity.workflow_sha, 'GITHUB_OUTPUT': str(root / 'output'),
                   'PR_NUMBER': '66', 'PR_BASE': self.identity.base, 'PR_HEAD': self.identity.head,
                   'PR_HEAD_REF': self.identity.branch, 'PR_HEAD_REPOSITORY': scoped.REPOSITORY,
                   'GH_TOKEN': 'fixture', 'CONTROL_PLANE_STOP': ''}
            def run(extra=None):
                return subprocess.run(['bash', '-c', shell], cwd=root, env={**env, **(extra or {})},
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            result = run()
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            output = (root / 'output').read_text()
            self.assertEqual(set(output.splitlines()[1:-1]), {'/' + p for p in scoped.SCOPED_PATHS})
            self.assertNotEqual(run({'CONTROL_PLANE_STOP': ' YeS '}).returncode, 0)
            self.assertNotEqual(run({'PR_NUMBER': '67'}).returncode, 0)
            bad = copy.deepcopy(self.snapshot); bad['data']['repository']['pullRequest']['comments']['nodes'][0]['author']['login'] = 'not-owner'
            (root / 'snapshot.json').write_text(json.dumps(bad))
            self.assertNotEqual(run().returncode, 0)
            (root / 'snapshot.json').write_text(json.dumps(self.snapshot))
            bad_tree = copy.deepcopy(self.tree)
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
        metadata = {'type': 'file', 'path': scoped.VERIFIER, 'encoding': 'base64',
                    'size': len(source), 'sha': oid, 'content': base64.b64encode(source).decode()}
        with tempfile.TemporaryDirectory(prefix='fresh-scoped-check-') as tmp:
            root = Path(tmp)
            for name, value in (('event', event(self.identity)), ('snapshot', self.snapshot),
                                ('tree', self.tree), ('running', self.running), ('source', metadata)):
                (root / (name + '.json')).write_text(json.dumps(value))
            # The real workflow uses -I on an empty runner; only this synthetic
            # subprocess injects a fixed-origin API fixture via sitecustomize.
            (root / 'sitecustomize.py').write_text('''import os, urllib.request\nfrom pathlib import Path\nclass Response:\n def __init__(self,req): self.req=req; self.status=200\n def geturl(self): return self.req.full_url\n def read(self,_n):\n  u=self.req.full_url; p=Path(os.environ["FIXTURE_ROOT"])\n  n=("source.json" if "/contents/" in u else "snapshot.json" if u.endswith("/graphql") else "tree.json" if os.environ["PR_HEAD"] in u else "running.json")\n  return (p/n).read_bytes()\n def __enter__(self): return self\n def __exit__(self,*args): pass\nclass Opener:\n def open(self,req,timeout): return Response(req)\nurllib.request.build_opener=lambda *args: Opener()\n''')
            env = {'PATH': '/usr/bin:/bin', 'HOME': tmp, 'PYTHONPATH': tmp, 'FIXTURE_ROOT': tmp,
                   'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': scoped.REPOSITORY,
                   'GITHUB_EVENT_NAME': self.identity.event, 'GITHUB_EVENT_PATH': str(root / 'event.json'),
                   'GITHUB_WORKFLOW_SHA': self.identity.workflow_sha, 'PR_NUMBER': '66',
                   'PR_BASE': self.identity.base, 'PR_HEAD': self.identity.head,
                   'PR_HEAD_REF': self.identity.branch, 'PR_HEAD_REPOSITORY': scoped.REPOSITORY,
                   'GH_TOKEN': 'fixture', 'CONTROL_PLANE_STOP': ''}
            def run():
                return subprocess.run([sys.executable, '-c', code], cwd=root, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            self.assertEqual(run().returncode, 0)
            tampered = dict(metadata, sha='f'*40)
            (root / 'source.json').write_text(json.dumps(tampered))
            self.assertNotEqual(run().returncode, 0)
            (root / 'source.json').write_text(json.dumps(metadata))
            invalid = copy.deepcopy(self.snapshot)
            invalid['data']['repository']['pullRequest']['comments']['nodes'][0]['author']['login'] = 'not-owner'
            (root / 'snapshot.json').write_text(json.dumps(invalid))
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
            root = Path(tmp); source = root / 'source'; source.mkdir()
            self.git(source, 'init', '-q')
            self.git(source, 'config', 'uploadpack.allowFilter', 'true')
            for i, path in enumerate(sorted(scoped.SCOPED_PATHS | scoped.EXCLUDED_PATHS)):
                file = source / path; file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(f'synthetic fixture {i}\n')
            self.git(source, 'add', '.')
            self.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                     '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
            head = self.git(source, 'rev-parse', 'HEAD')
            # Execute the actual workflow checkout shell against a synthetic
            # file-only Git origin. A wrapper substitutes the fixed HTTPS
            # origin for this fixture; no live repo or token is used.
            target = root / 'checkout'; target.mkdir()
            bindir = root / 'bin'; bindir.mkdir()
            wrapper = bindir / 'git'
            wrapper.write_text('#!/bin/sh\nif [ "$1" = remote ] && [ "$2" = add ] && [ "$3" = origin ]; then\n'
                               '  exec /usr/bin/git remote add origin "$FIXTURE_ORIGIN"\nfi\nexec /usr/bin/git "$@"\n')
            wrapper.chmod(0o755)
            block = WORKFLOW.read_text().split('      - name: Fetch exact scoped checkout without persisted credentials\n', 1)[1]
            block = block.split('\n      - name: Bind scoped checkout', 1)[0]
            lines = block.splitlines(); start = lines.index('        run: |') + 1
            shell = '\n'.join(line[10:] for line in lines[start:])
            patterns = '\n' + '\n'.join('/' + p for p in sorted(scoped.SCOPED_PATHS)) + '\n'
            env = {'PATH': str(bindir) + ':/usr/bin:/bin', 'HOME': tmp, 'FIXTURE_ORIGIN': source.as_uri(),
                   'GITHUB_WORKSPACE': str(target), 'GITHUB_REPOSITORY': scoped.REPOSITORY,
                   'GH_TOKEN': 'synthetic-fixture-token', 'PR_HEAD': head, 'SCOPED_PATTERNS': patterns.strip(),
                   'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                   'GIT_ALLOW_PROTOCOL': 'file', 'GIT_TERMINAL_PROMPT': '0'}
            result = subprocess.run(['bash', '-c', shell], cwd=target, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertNotIn(b'synthetic-fixture-token', result.stdout + result.stderr)
            self.assertNotIn('synthetic-fixture-token', (target / '.git/config').read_text())
            identity = scoped.Identity(66, scoped.BOOTSTRAP_BRANCH, scoped.BOOTSTRAP_BASE, head, 'b'*40, 'pull_request')
            scoped.verify_checkout(target, identity)
            self.assertFalse(any((target / p).exists() for p in scoped.EXCLUDED_PATHS))
            self.git(target, 'config', 'core.sparseCheckoutCone', 'true')
            with self.assertRaises(scoped.ScopeError): scoped.verify_checkout(target, identity)
            self.git(target, 'config', '--unset', 'core.sparseCheckoutCone')
            sparse = target / '.git/info/sparse-checkout'; sparse.write_text('\n' + patterns)
            with self.assertRaises(scoped.ScopeError): scoped.verify_checkout(target, identity)
            sparse.write_text(patterns)
            file = target / 'README.md'; original = file.read_text(); file.write_text('tampered')
            with self.assertRaises(scoped.ScopeError): scoped.verify_checkout(target, identity)
            file.write_text(original)
            (target / 'unexpected.txt').write_text('synthetic')
            with self.assertRaises(scoped.ScopeError): scoped.verify_checkout(target, identity)


if __name__ == '__main__':
    unittest.main()
