import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import protected_checkout_scope as scope


# All synthetic blob payloads and object IDs are derived from this tracked,
# non-protected source file, never from any protected or unverified file.
FIXTURE_SOURCE = Path(__file__).resolve().parents[1] / 'scripts/resume_ledger_gate.py'


def fixture_payload(slot):
    digest = hashlib.sha256(b'checkout-fixture/v1\0' + FIXTURE_SOURCE.read_bytes()
                            + b'\0' + str(slot).encode('ascii')).hexdigest()
    return ('# disposable source-derived fixture ' + digest + '\n').encode('ascii')


def fixture_oid(slot):
    payload = fixture_payload(slot)
    return hashlib.sha1(b'blob ' + str(len(payload)).encode('ascii') + b'\0' + payload).hexdigest()


class ProtectedCheckoutScopeTests(unittest.TestCase):
    def setUp(self):
        paths = set(scope.EXCLUDED_PATHS)
        paths |= {'scripts/protected_checkout_scope.py', 'tests/test_protected_checkout_scope.py', 'scripts/fixture.py'}
        self.entries = {p: ('100644', fixture_oid(i)) for i, p in enumerate(sorted(paths))}
        self.commitment = scope.path_set_commitment(set(self.entries))

    def evaluate(self):
        return scope.inspect_current_entries(self.entries, self.commitment)

    def test_exact_boundary_excludes_protected_and_unverified_paths(self):
        result = set(self.evaluate())
        self.assertEqual(result, set(self.entries) - scope.EXCLUDED_PATHS)
        self.assertIn('channel1-dark-v3/branding/unfortunately-human-branding-pack.zip', scope.PROTECTED_PATHS)
        self.assertIn('channel1-dark-v3/branding/SHA256SUMS.txt', scope.PROTECTED_PATHS)
        self.assertEqual(len(scope.PROTECTED_PATHS), 13)
        self.assertEqual(len(scope.UNVERIFIED_PACKAGE_PATHS), 9)
        self.assertEqual(len(scope.EXPECTED_ARCHIVES), 8)
        self.assertTrue(scope.PROTECTED_PATHS.isdisjoint(scope.UNVERIFIED_PACKAGE_PATHS))
        self.assertTrue(scope.EXCLUDED_PATHS.isdisjoint(result))
        self.assertTrue(all(not scope.FORBIDDEN_NAMES.search(path) for path in scope.EXCLUDED_PATHS))

    def test_missing_excluded_or_unknown_path_fails_closed(self):
        for path in (next(iter(scope.PROTECTED_PATHS)), next(iter(scope.UNVERIFIED_PACKAGE_PATHS))):
            with self.subTest():
                entry = self.entries.pop(path)
                with self.assertRaises(scope.ScopeError):
                    self.evaluate()
                self.entries[path] = entry
        self.entries['unreviewed/fixture.py'] = ('100644', fixture_oid('new-path'))
        with self.assertRaises(scope.ScopeError):
            self.evaluate()

    def test_unknown_archive_is_not_silently_excluded(self):
        self.entries['unreviewed/fixture.zip'] = ('100644', fixture_oid('new-archive'))
        # Even a newly supplied path-set commitment does not approve an archive.
        with self.assertRaises(scope.ScopeError):
            scope.inspect_current_entries(self.entries, scope.path_set_commitment(set(self.entries)))

    def test_trading_and_finance_names_block_instead_of_being_excluded(self):
        for path in ('trading/fixture.py', 'finance/fixture.py'):
            with self.subTest():
                self.entries[path] = ('100644', fixture_oid('forbidden-path'))
                with self.assertRaises(scope.ScopeError):
                    scope.inspect_current_entries(self.entries, scope.path_set_commitment(set(self.entries)))
                del self.entries[path]

    def test_unverified_package_alias_blocks_without_reading_the_package(self):
        unverified = next(iter(scope.UNVERIFIED_PACKAGE_PATHS))
        self.entries['scripts/fixture.py'] = ('100644', self.entries[unverified][1])
        with self.assertRaises(scope.ScopeError):
            self.evaluate()

    def test_branding_zip_and_manifest_aliases_fail_closed(self):
        for protected in ('channel1-dark-v3/branding/unfortunately-human-branding-pack.zip',
                          'channel1-dark-v3/branding/SHA256SUMS.txt'):
            with self.subTest():
                original = self.entries['scripts/fixture.py']
                self.entries['scripts/fixture.py'] = ('100644', self.entries[protected][1])
                with self.assertRaises(scope.ScopeError):
                    self.evaluate()
                self.entries['scripts/fixture.py'] = original

    def test_current_tree_protected_blob_alias_blocks(self):
        protected = next(iter(scope.PROTECTED_PATHS))
        self.entries['scripts/fixture.py'] = ('100644', self.entries[protected][1])
        with self.assertRaises(scope.ScopeError):
            self.evaluate()

    def test_unsafe_modes_or_nonliteral_path_patterns_block(self):
        for path, entry in (('scripts/fixture.py', ('120000', fixture_oid('bad-mode'))),
                            ('unknown/*.py', ('100644', fixture_oid('bad-glob'))),
                            ('unknown/../fixture.py', ('100644', fixture_oid('bad-parent')))):
            with self.subTest():
                original = dict(self.entries)
                self.entries[path] = entry
                with self.assertRaises(scope.ScopeError):
                    scope.inspect_current_entries(self.entries, scope.path_set_commitment(set(self.entries)))
                self.entries = original

    def test_case_insensitive_path_collisions_block(self):
        self.entries['SCRIPTS/fixture.py'] = ('100644', fixture_oid('case-collision'))
        with self.assertRaises(scope.ScopeError):
            scope.inspect_current_entries(self.entries, scope.path_set_commitment(set(self.entries)))

    def test_tree_parser_rejects_duplicate_or_malformed_metadata(self):
        payload = fixture_payload('over-budget')
        with self.assertRaises(scope.ScopeError):
            scope.parse_tree(payload * (scope.MAX_METADATA_BYTES // len(payload) + 1))
        oid = fixture_oid('parser-row').encode('ascii')
        row = b'100644 blob ' + oid + b'\tscripts/example.py\0'
        self.assertEqual(len(scope.parse_tree(row)), 1)
        for raw in (row + row, row + b'\0', row[:-1], b'120000 blob ' + oid + b'\tlink\0',
                    b'100644 blob ' + oid + b'\tunknown/*.py\0'):
            with self.subTest(), self.assertRaises(scope.ScopeError):
                scope.parse_tree(raw)

    def test_promisor_is_blocked_before_current_tree_query(self):
        calls = []
        def fake(_root, *args, **_kwargs):
            calls.append(args)
            return b'remote.origin.promisor true\n' if args[:2] == ('config', '--get-regexp') else b''
        with patch.object(scope, '_git_metadata', side_effect=fake), self.assertRaises(scope.ScopeError):
            scope.current_tree_scope(Path('/synthetic'))
        self.assertFalse(any(args and args[0] == 'ls-tree' for args in calls))

    def test_metadata_query_never_asks_for_history(self):
        calls = []
        def fake(_root, *args, **_kwargs):
            calls.append(args)
            return b''
        with patch.object(scope, '_git_metadata', side_effect=fake), \
             patch.object(scope, 'parse_tree', return_value=self.entries), \
             patch.object(scope, 'inspect_current_entries', return_value=('synthetic/allowed.py',)):
            self.assertEqual(scope.current_tree_scope(Path('/synthetic')), 1)
        self.assertEqual(calls[-1], ('ls-tree', '-r', '-z', 'HEAD'))
        self.assertFalse(any(any(x in ('log', 'show', 'diff', 'fetch', 'clone') for x in args) for args in calls))

    def test_metadata_query_removes_inherited_git_overrides_and_denies_transport(self):
        seen = []
        real_popen = subprocess.Popen
        def capture(*args, **kwargs):
            seen.append(kwargs['env'])
            return real_popen(*args, **kwargs)
        overrides = {'GIT_DIR': '/synthetic/unknown', 'GIT_CONFIG_COUNT': '1',
                     'GIT_ALLOW_PROTOCOL': 'file', 'GITHUB_TOKEN': 'synthetic-credential'}
        with patch.dict(os.environ, overrides), patch.object(scope.subprocess, 'Popen', side_effect=capture):
            self.assertTrue(scope._git_metadata(Path.cwd(), '--version').startswith(b'git version '))
        self.assertEqual(len(seen), 1)
        self.assertNotIn('GIT_DIR', seen[0])
        self.assertNotIn('GIT_CONFIG_COUNT', seen[0])
        self.assertNotIn('GITHUB_TOKEN', seen[0])
        self.assertEqual(seen[0]['GIT_ALLOW_PROTOCOL'], '')
        self.assertEqual(seen[0]['GIT_CONFIG_GLOBAL'], os.devnull)
        self.assertEqual(seen[0]['GIT_NO_REPLACE_OBJECTS'], '1')

    def test_cli_never_claims_checkout_or_restore(self):
        import contextlib
        import io
        import json
        out = io.StringIO()
        with patch.object(scope, 'current_tree_scope', return_value=1), contextlib.redirect_stdout(out):
            self.assertEqual(scope.main(), 0)
        result = json.loads(out.getvalue())
        self.assertTrue(result['ok'])
        self.assertFalse(result['checkout_authorized'])
        self.assertFalse(result['candidate_content_reviewed'])
        self.assertEqual(result['branding_status'], 'PROTECTED_UNVERIFIED')
        self.assertEqual(result['unverified_package_paths'], 9)
        self.assertFalse(result['historical_areas_inspected'])
        self.assertFalse(result['historical_aliases_checked'])
        self.assertFalse(result['protected_blob_contents_read'])
        self.assertNotIn('synthetic/source.py', out.getvalue())

    def test_cli_reports_blocked_without_disclosing_failure_details(self):
        import contextlib
        import io
        import json
        out = io.StringIO()
        with patch.object(scope, 'current_tree_scope', side_effect=scope.ScopeError('synthetic detail')), \
             contextlib.redirect_stdout(out):
            self.assertEqual(scope.main(), 1)
        result = json.loads(out.getvalue())
        self.assertFalse(result['ok'])
        self.assertEqual(result['scope'], 'BLOCKED')
        self.assertFalse(result['checkout_authorized'])
        self.assertFalse(result['historical_aliases_checked'])
        self.assertNotIn('synthetic detail', out.getvalue())


class SyntheticTransferTests(unittest.TestCase):
    def git(self, root, *args, data=None, check=True):
        # Fixture Git must not inherit the real repository, object directories,
        # credentials, hooks, or remote transport from the surrounding process.
        env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR') if key in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='file',
                   GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0', LC_ALL='C')
        command = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'gc.auto=0',
                   '-c', 'maintenance.auto=false', '-c', 'commit.gpgsign=false', *args]
        result = subprocess.run(command, cwd=root, input=data, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=30, env=env)
        if check and result.returncode:
            raise AssertionError('synthetic Git command failed')
        return result

    def objects(self, root):
        out = self.git(root, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)').stdout
        return {tuple(line.decode().split()) for line in out.splitlines()}

    def test_two_independent_tree_filtered_clones_never_fetch_fixture_history(self):
        temp_root = Path(tempfile.gettempdir()).resolve()
        repository = Path(__file__).resolve().parents[1]
        if temp_root == repository or repository in temp_root.parents:
            self.fail('synthetic checkout root must be outside the repository')
        with tempfile.TemporaryDirectory(prefix='synthetic-checkout-', dir=temp_root) as directory:
            base = Path(directory); origin = base / 'origin'; origin.mkdir()
            self.git(origin, 'init', '-q')
            self.git(origin, 'config', 'user.name', 'Synthetic Fixture')
            self.git(origin, 'config', 'user.email', 'fixture@example.invalid')
            self.git(origin, 'config', 'uploadpack.allowFilter', 'true')
            source = origin / 'src/allowed.py'; source.parent.mkdir(); source.write_bytes(fixture_payload('source-old'))
            private = origin / 'fixture-private/data.bin'; private.parent.mkdir(); private.write_bytes(fixture_payload('private-old'))
            paths = ('src/allowed.py', 'fixture-private/data.bin')
            # Detached fixture commits leave no branch in the real or synthetic repository.
            self.git(origin, 'add', '--', *paths)
            old_tree = self.git(origin, 'write-tree').stdout.decode().strip()
            old_commit = self.git(origin, 'commit-tree', old_tree, '-m', 'synthetic one').stdout.decode().strip()
            self.git(origin, 'update-ref', '--no-deref', 'HEAD', old_commit)
            old_blob = self.git(origin, 'rev-parse', 'HEAD:fixture-private/data.bin').stdout.decode().strip()
            source.write_bytes(fixture_payload('source-current')); private.write_bytes(fixture_payload('private-current'))
            self.git(origin, 'add', '--', *paths)
            new_tree = self.git(origin, 'write-tree').stdout.decode().strip()
            new_commit = self.git(origin, 'commit-tree', new_tree, '-p', old_commit, '-m', 'synthetic two').stdout.decode().strip()
            self.git(origin, 'update-ref', '--no-deref', 'HEAD', new_commit)
            new_blob = self.git(origin, 'rev-parse', 'HEAD:fixture-private/data.bin').stdout.decode().strip()
            self.assertFalse(self.git(origin, 'for-each-ref', '--format=%(refname)').stdout.strip())
            with patch.dict(os.environ, {'GIT_DIR': str(base / 'not-a-repository'), 'GIT_ALLOW_PROTOCOL': 'ssh'}):
                self.assertEqual(self.git(origin, 'rev-parse', '--verify', 'HEAD').stdout.decode().strip(), new_commit)
            # Exercise the successful metadata-only path against fixture data,
            # with a fixture-only baseline and exclusion set.
            inspect = scope.inspect_current_entries
            commitment = scope.path_set_commitment(set(paths))
            with patch.object(scope, 'EXCLUDED_PATHS', frozenset({'fixture-private/data.bin'})), \
                 patch.object(scope, 'EXPECTED_ARCHIVES', frozenset()), \
                 patch.object(scope, 'inspect_current_entries', side_effect=lambda entries: inspect(entries, commitment)):
                self.assertEqual(scope.current_tree_scope(origin), 1)
            for name in ('first', 'nested-independent'):
                checkout = base / name
                result = self.git(base, 'clone', '--no-local', '--filter=tree:0', '--no-checkout', origin.as_uri(), str(checkout))
                self.assertNotIn(b'filtering not recognized', result.stderr.lower())
                before_scope = self.objects(checkout)
                self.assertTrue(all(kind == 'commit' for _, kind in before_scope))
                # Do not trigger a missing-tree fetch when a promisor is configured.
                with self.assertRaises(scope.ScopeError):
                    scope.current_tree_scope(checkout)
                self.assertEqual(self.objects(checkout), before_scope)
                # Even if the promisor check were bypassed, the metadata
                # subprocess refuses all Git transports before any transfer.
                with self.assertRaises(scope.ScopeError):
                    scope._git_metadata(checkout, 'ls-tree', '-r', '-z', 'HEAD')
                self.assertEqual(self.objects(checkout), before_scope)
                self.git(checkout, 'ls-tree', '-r', '-z', 'HEAD')
                self.git(checkout, 'sparse-checkout', 'init', '--no-cone')
                self.git(checkout, 'sparse-checkout', 'set', '--no-cone', '--stdin', data=b'/src/allowed.py\n')
                self.git(checkout, 'checkout', '-q')
                for key in ('remote.origin.promisor', 'remote.origin.partialclonefilter', 'extensions.partialClone'):
                    self.git(checkout, 'config', '--local', '--unset-all', key, check=False)
                self.git(checkout, 'config', '--local', 'remote.origin.url', '/dev/null')
                before = self.objects(checkout)
                self.assertNotIn((old_tree, 'tree'), before)
                self.assertNotIn((old_blob, 'blob'), before)
                self.assertNotIn((new_blob, 'blob'), before)
                self.assertFalse((checkout / 'fixture-private/data.bin').exists())
                probe = self.git(checkout, 'show', 'HEAD^:src/allowed.py', check=False)
                self.assertNotEqual(probe.returncode, 0)
                self.assertEqual(self.objects(checkout), before)


if __name__ == '__main__':
    unittest.main()
