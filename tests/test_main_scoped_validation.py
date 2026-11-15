"""Non-sensitive synthetic tests for the main current-tree audit lane."""
import base64
import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import main_scoped_validation as audit
from scripts import protected_checkout_scope as protected

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / '.github/workflows/control-plane.yml'


def event_fixture(name='push', ref='refs/heads/main'):
    head = 'a' * 40
    env = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': audit.REPOSITORY,
           'GITHUB_EVENT_NAME': name, 'GITHUB_REF': ref, 'GITHUB_SHA': head,
           'GITHUB_WORKFLOW_SHA': head,
           'GITHUB_WORKFLOW_REF': audit.REPOSITORY + '/' + audit.WORKFLOW + '@' + ref,
           'CONTROL_PLANE_STOP': ''}
    event = {'repository': {'full_name': audit.REPOSITORY}}
    if name == 'push':
        event.update(ref=ref, after=head, deleted=False, forced=False)
    elif name == 'schedule':
        event['schedule'] = audit.CRON
    elif name == 'workflow_dispatch':
        event.update(ref=ref, sender={'login': audit.OWNER})
    return env, event


def blob_oid(content):
    return hashlib.sha1(b'blob ' + str(len(content)).encode() + b'\0' + content).hexdigest()


def sources_fixture():
    contents = {path: ('synthetic selected ' + path + '\n').encode() for path in audit.SCOPED_PATHS}
    excluded = {path: ('synthetic protected ' + path + '\n').encode() for path in audit.EXCLUDED_PATHS}
    tree = {'truncated': False, 'tree': [
        {'path': path, 'mode': '100644', 'type': 'blob', 'sha': blob_oid(content)}
        for path, content in sorted({**contents, **excluded}.items())]}
    blobs = {blob_oid(content): {'sha': blob_oid(content), 'size': len(content), 'encoding': 'base64',
                                 'content': base64.b64encode(content).decode()}
             for content in contents.values()}
    return contents, excluded, tree, blobs


class MainScopedIdentityTests(unittest.TestCase):
    def test_supported_main_events_and_owner_dispatch_preview_are_explicit(self):
        for event, ref, scope in (('push', 'refs/heads/main', 'main'),
                                  ('schedule', 'refs/heads/main', 'main'),
                                  ('workflow_dispatch', 'refs/heads/main', 'main'),
                                  ('workflow_dispatch', 'refs/heads/arena/synthetic-test', 'candidate-preview')):
            with self.subTest(event=event, ref=ref):
                env, payload = event_fixture(event, ref)
                identity = audit.identity_from_event(env, payload)
                self.assertEqual(identity.scope, scope)
                self.assertEqual(identity.head, env['GITHUB_SHA'])

    def test_stale_context_unauthorized_event_and_stop_fail_closed(self):
        env, event = event_fixture()
        env_variants = [dict(env, GITHUB_ACTIONS='false'), dict(env, GITHUB_REPOSITORY='foreign/repo'),
                        dict(env, GITHUB_SHA='bad'), dict(env, GITHUB_WORKFLOW_SHA='b' * 40),
                        dict(env, GITHUB_WORKFLOW_REF='wrong'), dict(env, CONTROL_PLANE_STOP='  YeS  '),
                        dict(env, GITHUB_EVENT_NAME='pull_request')]
        for candidate in env_variants:
            with self.subTest(env=candidate), self.assertRaises(audit.AuditError):
                audit.identity_from_event(candidate, event)
        for key, value in (('after', 'b' * 40), ('ref', 'refs/heads/other'), ('deleted', True),
                           ('forced', True), ('forced', None)):
            candidate = dict(event, **{key: value})
            with self.subTest(field=key), self.assertRaises(audit.AuditError):
                audit.identity_from_event(env, candidate)
        for name, ref, edit in (('push', 'refs/heads/arena/other', {}),
                                ('schedule', 'refs/heads/main', {'schedule': '0 0 * * *'}),
                                ('workflow_dispatch', 'refs/heads/arena/other', {'sender': {'login': 'not-owner'}}),
                                ('workflow_dispatch', 'refs/heads/other', {})):
            candidate_env, payload = event_fixture(name, ref)
            payload.update(edit)
            with self.subTest(name=name, ref=ref), self.assertRaises(audit.AuditError):
                audit.identity_from_event(candidate_env, payload)

    def test_stop_only_accepts_explicit_clear_values(self):
        for value in ('', '  ', '0', 'false', 'FALSE', 'no', 'off'):
            with self.subTest(value=value):
                self.assertFalse(audit.stop_requested({'CONTROL_PLANE_STOP': value}))
        for value in ('1', 'true', 'YES', 'stop', 'unexpected', None, False):
            with self.subTest(value=value):
                self.assertTrue(audit.stop_requested({'CONTROL_PLANE_STOP': value}))
        self.assertTrue(audit.stop_requested(None))

    def test_cli_never_echoes_unrecognized_error_text(self):
        stderr = io.StringIO()
        with patch.object(audit.sys, 'argv', ['main_scoped_validation.py']), \
             patch.object(audit, 'read_event', side_effect=audit.AuditError('synthetic-private-value')), \
             patch.object(audit.sys, 'stderr', stderr):
            self.assertEqual(audit.main(), 1)
        self.assertIn('unspecified error', stderr.getvalue())
        self.assertNotIn('synthetic-private-value', stderr.getvalue())

    def test_event_file_is_bounded_unambiguous_and_not_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            event = root / 'event.json'
            event.write_bytes(b'{"ref":"x"}')
            self.assertEqual(audit.read_event(str(event)), {'ref': 'x'})
            event.write_bytes(b'{"ref":"x","ref":"y"}')
            with self.assertRaises(audit.AuditError): audit.read_event(str(event))
            event.write_bytes(b'{"number":NaN}')
            with self.assertRaises(audit.AuditError): audit.read_event(str(event))
            event.write_bytes(b'x' * (audit.MAX_METADATA + 1))
            with self.assertRaises(audit.AuditError): audit.read_event(str(event))
            event.unlink()
            target = root / 'target'; target.write_bytes(b'{}')
            event.symlink_to(target)
            with self.assertRaises(audit.AuditError): audit.read_event(str(event))
            event.unlink(); os.link(target, event)
            with self.assertRaises(audit.AuditError): audit.read_event(str(event))


class MainScopedSourceTests(unittest.TestCase):
    def setUp(self):
        env, event = event_fixture()
        self.identity = audit.identity_from_event(env, event)
        self.contents, self.excluded, self.tree, self.blobs = sources_fixture()
        self.ref = {'ref': self.identity.ref, 'object': {'type': 'commit', 'sha': self.identity.head}}
        self.calls = []

    def fetcher(self, stale_after=False, tree=None, blobs=None):
        tree = self.tree if tree is None else tree
        blobs = self.blobs if blobs is None else blobs
        refs = 0
        def fetch(path, token):
            nonlocal refs
            self.assertEqual(token, 'synthetic-token')
            self.calls.append(path)
            if '/git/ref/' in path:
                refs += 1
                response = copy.deepcopy(self.ref)
                if stale_after and refs > 1:
                    response['object']['sha'] = 'b' * 40
                return response
            if '/git/trees/' in path:
                return tree
            if '/git/blobs/' in path:
                oid = path.rsplit('/', 1)[-1]
                self.assertNotIn(oid, {blob_oid(data) for data in self.excluded.values()})
                return blobs[oid]
            self.fail('unexpected API path')
        return fetch

    def test_selected_blobs_only_are_verified_between_live_ref_reads(self):
        self.assertEqual(audit.EXCLUDED_PATHS, protected.EXCLUDED_PATHS)
        self.assertTrue(audit.SCOPED_PATHS.isdisjoint(audit.EXCLUDED_PATHS))
        actual = audit.fetch_sources(self.identity, 'synthetic-token', self.fetcher())
        self.assertEqual(actual, self.contents)
        self.assertEqual(len([p for p in self.calls if '/git/ref/' in p]), 2)
        self.assertEqual(len([p for p in self.calls if '/git/trees/' in p]), 1)
        self.assertEqual(len([p for p in self.calls if '/git/blobs/' in p]), len(audit.SCOPED_PATHS))
        self.assertNotIn('history', ' '.join(self.calls))

    def test_changed_ref_is_not_accepted_before_or_after_fetch(self):
        with self.assertRaises(audit.AuditError):
            audit.fetch_sources(self.identity, 'synthetic-token', self.fetcher(stale_after=True))
        self.ref['object']['sha'] = 'b' * 40
        self.calls.clear()
        with self.assertRaises(audit.AuditError):
            audit.fetch_sources(self.identity, 'synthetic-token', self.fetcher())
        self.assertEqual(len(self.calls), 1)
        with self.assertRaises(audit.AuditError):
            audit.fetch_sources(self.identity, '', self.fetcher())

    def test_unsafe_or_incomplete_tree_rejected_before_blob_reads(self):
        trees = []
        tree = copy.deepcopy(self.tree); tree['truncated'] = True; trees.append(tree)
        tree = copy.deepcopy(self.tree); tree['tree'] = tree['tree'][:-1]; trees.append(tree)
        tree = copy.deepcopy(self.tree); tree['tree'].append({'path': 'STOP', 'mode': '100644', 'type': 'blob', 'sha': 'c' * 40}); trees.append(tree)
        tree = copy.deepcopy(self.tree); tree['tree'].append(copy.deepcopy(tree['tree'][0])); trees.append(tree)
        tree = copy.deepcopy(self.tree); tree['tree'].append(dict(tree['tree'][0], path=tree['tree'][0]['path'].upper())); trees.append(tree)
        tree = copy.deepcopy(self.tree); next(row for row in tree['tree'] if row['path'] == 'scripts/owner_doctor.py')['mode'] = '120000'; trees.append(tree)
        tree = copy.deepcopy(self.tree)
        protected_sha = next(row['sha'] for row in tree['tree'] if row['path'] in audit.EXCLUDED_PATHS)
        next(row for row in tree['tree'] if row['path'] == 'scripts/owner_doctor.py')['sha'] = protected_sha
        trees.append(tree)
        tree = copy.deepcopy(self.tree); next(row for row in tree['tree'] if row['path'] in audit.EXCLUDED_PATHS)['type'] = 'tree'; trees.append(tree)
        for invalid in trees:
            self.calls.clear()
            with self.subTest(), self.assertRaises(audit.AuditError):
                audit.fetch_sources(self.identity, 'synthetic-token', self.fetcher(tree=invalid))
            self.assertFalse(any('/git/blobs/' in path for path in self.calls))

    def test_blob_integrity_type_and_bounds_are_enforced(self):
        path = sorted(audit.SCOPED_PATHS)[0]
        oid = blob_oid(self.contents[path])
        valid = self.blobs[oid]
        for changed in (dict(valid, sha='b' * 40), dict(valid, size=True), dict(valid, size=200_001),
                        dict(valid, content='%%%'), dict(valid, content=base64.b64encode(b'changed').decode()),
                        dict(valid, encoding='plain')):
            with self.subTest(), self.assertRaises(audit.AuditError):
                audit.decode_blob(changed, oid)
        self.assertEqual(audit.decode_blob(valid, oid), self.contents[path])

    def test_clean_final_check_requires_two_live_refs_only(self):
        audit.verify_live_ref(self.identity, 'synthetic-token', self.fetcher())
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(all('/git/ref/' in path for path in self.calls))
        self.calls.clear()
        with self.assertRaises(audit.AuditError):
            audit.verify_live_ref(self.identity, 'synthetic-token', self.fetcher(stale_after=True))

    def test_materialization_is_new_bounded_and_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = audit.materialize(root, self.contents)
            files = {p.relative_to(result).as_posix() for p in result.rglob('*') if p.is_file()}
            self.assertEqual(files, audit.SCOPED_PATHS)
            for name, content in self.contents.items():
                self.assertEqual((result / name).read_bytes(), content)
            self.assertFalse(any((result / name).exists() for name in audit.EXCLUDED_PATHS))
            with self.assertRaises(audit.AuditError): audit.materialize(root, self.contents)
            with self.assertRaises(audit.AuditError): audit.materialize(root, {})
            alias = root / 'linked'; alias.symlink_to(root, target_is_directory=True)
            with self.assertRaises(audit.AuditError): audit.materialize(alias, self.contents)

    def test_api_origin_and_path_are_fixed_before_network(self):
        bad = ('https://example.invalid/', '/repos/other/repo/git/blobs/' + 'a'*40,
               '/repos/' + audit.REPOSITORY + '/git/ref/heads/../../private',
               '/repos/' + audit.REPOSITORY + '/git/blobs/' + 'z'*40)
        with patch.object(audit.urllib.request, 'build_opener', side_effect=AssertionError('no network')):
            for path in bad:
                with self.subTest(path=path), self.assertRaises(audit.AuditError):
                    audit.github_json(path, 'synthetic-token')


class MainScopedWorkflowTests(unittest.TestCase):
    def test_embedded_initial_and_clean_runner_controls_match_source_exactly(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        source = (ROOT / 'scripts/main_scoped_validation.py').read_text(encoding='utf-8')
        begin = '          # BEGIN MAIN SCOPED VERIFIER\n'
        end = '          # END MAIN SCOPED VERIFIER\n'
        self.assertEqual(workflow.count(begin), 2)
        self.assertEqual(workflow.count(end), 2)
        pieces = workflow.split(begin)[1:]
        for piece in pieces:
            embedded = piece.split(end, 1)[0]
            self.assertEqual(textwrap.dedent(embedded), source)

    def test_actual_embedded_shell_accepts_only_synthetic_api_and_live_ref(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        def shell_after(name, next_name=None):
            block = workflow.split('      - name: ' + name + '\n', 1)[1]
            if next_name:
                block = block.split('      - name: ' + next_name + '\n', 1)[0]
            lines = block.splitlines()
            start = lines.index('        run: |') + 1
            return '\n'.join(line[10:] if line.startswith('          ') else line for line in lines[start:])
        initial = shell_after('Verify live scope and materialize selected current-tree sources',
                              'Run bounded main scoped regressions')
        final = shell_after('Revalidate live ref on a clean runner')
        env, payload = event_fixture()
        contents, _, tree, blobs = sources_fixture()
        with tempfile.TemporaryDirectory(prefix='main-audit-fixture-') as tmp:
            root = Path(tmp)
            fixtures = root / 'fixtures'; fixtures.mkdir()
            event_path = root / 'event.json'; event_path.write_text(json.dumps(payload))
            (fixtures / 'tree.json').write_text(json.dumps(tree))
            ref = {'ref': env['GITHUB_REF'], 'object': {'type': 'commit', 'sha': env['GITHUB_SHA']}}
            (fixtures / 'ref.json').write_text(json.dumps(ref))
            for oid, blob in blobs.items():
                (fixtures / (oid + '.json')).write_text(json.dumps(blob))
            # The workflow itself uses -I. Only this disposable fixture removes
            # it so sitecustomize can replace the fixed-origin API with local data.
            (fixtures / 'sitecustomize.py').write_text('''import os, urllib.request\nfrom pathlib import Path\nclass Response:\n def __init__(self, req): self.req=req; self.status=200\n def geturl(self): return self.req.full_url\n def read(self, n):\n  u=self.req.full_url; p=Path(os.environ["FIXTURE_API"])\n  if not u.startswith("https://api.github.com/repos/" + os.environ["GITHUB_REPOSITORY"] + "/git/"): raise ValueError("origin")\n  name=("ref.json" if "/git/ref/" in u else "tree.json" if "/git/trees/" in u else u.rsplit("/",1)[-1] + ".json")\n  return (p/name).read_bytes()[:n]\n def __enter__(self): return self\n def __exit__(self,*args): pass\nclass Opener:\n def open(self,req,timeout): return Response(req)\nurllib.request.build_opener=lambda *args: Opener()\n''')
            bindir = root / 'bin'; bindir.mkdir()
            wrapper = bindir / 'python3'
            wrapper.write_text('#!/bin/sh\nif [ "$1" = "-I" ]; then shift; fi\nexec ' + sys.executable + ' "$@"\n')
            wrapper.chmod(0o755)
            run_env = {**env, 'PATH': str(bindir) + ':/usr/bin:/bin', 'HOME': tmp,
                       'PYTHONPATH': str(fixtures), 'FIXTURE_API': str(fixtures),
                       'GITHUB_EVENT_PATH': str(event_path), 'RUNNER_TEMP': tmp,
                       'GH_TOKEN': 'synthetic-token', 'SCOPED_RESULT': 'success'}
            def run(shell, **changes):
                return subprocess.run(['bash', '-c', shell], cwd=root, env={**run_env, **changes},
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            result = run(initial)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertNotIn(b'synthetic-token', result.stdout + result.stderr)
            staged = root / 'main-scoped-src'
            self.assertEqual((staged / 'scripts/owner_doctor.py').read_bytes(), contents['scripts/owner_doctor.py'])
            self.assertEqual(run(final).returncode, 0)
            self.assertNotEqual(run(final, SCOPED_RESULT='failure').returncode, 0)
            self.assertNotEqual(run(final, CONTROL_PLANE_STOP='yes').returncode, 0)
            ref['object']['sha'] = 'b' * 40
            (fixtures / 'ref.json').write_text(json.dumps(ref))
            self.assertNotEqual(run(final).returncode, 0)

    def test_actual_regression_step_strips_token_and_fails_on_error_or_log_overflow(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        job = workflow.split('\n  main_scoped_audit:\n', 1)[1].split('\n  main_scoped_final:\n', 1)[0]
        block = job.split('      - name: Run bounded main scoped regressions\n', 1)[1]
        lines = block.splitlines()
        shell = '\n'.join(line[10:] if line.startswith('          ') else line
                          for line in lines[lines.index('        run: |') + 1:])
        with tempfile.TemporaryDirectory(prefix='main-test-step-') as tmp:
            root = Path(tmp)
            (root / 'main-scoped-src').mkdir()
            bindir = root / 'bin'; bindir.mkdir()
            mode = bindir / 'mode'
            wrapper = bindir / 'python3'
            wrapper.write_text('''#!/bin/sh
if [ -n "${GH_TOKEN+x}" ] || [ -n "${GITHUB_TOKEN+x}" ] || [ -n "${GITHUB_EVENT_PATH+x}" ]; then
  echo 'unexpected runner environment'; exit 12
fi
case "$(cat "$(dirname "$0")/mode")" in
  pass) echo 'synthetic tests passed' ;;
  fail) echo 'private synthetic diagnostic'; exit 3 ;;
  overflow) head -c 2000001 /dev/zero ;;
  *) exit 13 ;;
esac
''')
            wrapper.chmod(0o755)
            env = {'PATH': str(bindir) + ':/usr/bin:/bin', 'HOME': tmp, 'RUNNER_TEMP': tmp,
                   'GH_TOKEN': 'synthetic-secret', 'GITHUB_TOKEN': 'synthetic-secret',
                   'GITHUB_EVENT_PATH': 'synthetic-event'}
            for case, expected in (('pass', 0), ('fail', 1), ('overflow', 1)):
                with self.subTest(case=case):
                    mode.write_text(case)
                    result = subprocess.run(['bash', '-c', shell], cwd=root, env=env,
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
                    self.assertEqual(result.returncode, expected, result.stderr.decode())
                    self.assertNotIn(b'synthetic-secret', result.stdout + result.stderr)
                    self.assertNotIn(b'private synthetic diagnostic', result.stdout + result.stderr)
                    self.assertLessEqual((root / 'main-scoped-tests.log').stat().st_size, 2000001)

    def test_main_lane_runs_bounded_synthetic_tests_without_post_test_token(self):
        workflow = WORKFLOW.read_text(encoding='utf-8')
        self.assertIn("if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}", workflow)
        job = workflow.split('\n  main_scoped_audit:\n', 1)[1].split('\n  main_scoped_final:\n', 1)[0]
        final = workflow.split('\n  main_scoped_final:\n', 1)[1]
        for fragment in ('timeout-minutes: 10', 'id: main_scoped_source', 'env -i PATH=',
                         'test_main_scoped_validation test_owner_doctor',
                         'test_ultimate_status test_ultimate_status_safety', 'timeout 180s',
                         'head -c 2000001', '${PIPESTATUS[@]}', '-gt 2000000', 'main-scoped-tests.log'):
            self.assertIn(fragment, job)
        self.assertNotIn('GH_TOKEN', job.split('      - name: Run bounded main scoped regressions\n', 1)[1])
        self.assertNotIn('uses:', job + final)
        self.assertNotIn('upload-artifact', workflow.casefold())
        self.assertIn('needs: [main_scoped_audit]', final)
        self.assertIn('SCOPED_RESULT: ${{ needs.main_scoped_audit.result }}', final)
        self.assertIn('python3 -I - --final', final)


if __name__ == '__main__':
    unittest.main()
