import hashlib
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import git_transport_preflight as transport
from scripts import pr_change_metadata as metadata
from scripts import protected_checkout_scope as scope
from scripts import reviewed_checkout as reviewed


# Payloads and identities are derived only from a tracked non-protected source.
FIXTURE_SOURCE = Path(__file__).resolve().parents[1] / 'scripts/resume_ledger_gate.py'


def fixture_payload(label):
    digest = hashlib.sha256(b'transport-fixture/v1\0' + FIXTURE_SOURCE.read_bytes()
                            + b'\0' + str(label).encode('ascii')).hexdigest()
    return ('# disposable source-derived fixture ' + digest + '\n').encode('ascii')


def packet(payload):
    return f'{len(payload) + 4:04x}'.encode('ascii') + payload


def advertisement(fetch=b'shallow filter'):
    return packet(b'version 2\n') + packet(b'fetch=' + fetch + b'\n') + packet(b'object-format=sha1\n') + b'0000'


class TransportCapabilityTests(unittest.TestCase):
    def test_v2_shallow_filter_is_necessary_not_checkout_authorization(self):
        raw = advertisement()
        for data in (raw, packet(b'# service=git-upload-pack\n') + b'0000' + raw):
            with self.subTest():
                result = transport.parse_capability_advertisement(data)
                self.assertTrue(result.protocol_v2)
                self.assertTrue(result.filter_advertised)
                self.assertTrue(result.shallow_advertised)
                self.assertFalse(result.checkout_authorized)
                self.assertEqual(transport.read_v2_advertisement(io.BytesIO(data)), data)

    def test_missing_capabilities_or_unknown_ref_packets_fail_closed(self):
        bad = (advertisement(b'shallow'), advertisement(b'filter'),
               packet(b'version 1\n') + b'0000',
               packet(b'version 2\n') + packet(b'fetch=shallow filter\n')
               + packet(b'fixture-ref value\n') + b'0000',
               packet(b'version 2\n') + packet(b'fetch=shallow filter\n')
               + packet(b'fetch=shallow filter\n') + b'0000',
               packet(b'version 2\n') + packet(b'fetch=shallow filter\n')
               + packet(b'object-format=sha256\n') + b'0000')
        for raw in bad:
            with self.subTest(), self.assertRaises(transport.TransportError):
                transport.parse_capability_advertisement(raw)

    def test_malformed_truncated_and_oversized_packets_fail(self):
        good = advertisement()
        for raw in (good[:-1], b'zzzz', b'0001', b'0003', b'ffffx',
                    packet(b'version 2\n') + packet(b'fetch=shallow filter\n') + b'0000extra',
                    fixture_payload('oversize') * (transport.MAX_CAPABILITY_BYTES // len(fixture_payload('oversize')) + 1)):
            with self.subTest(), self.assertRaises(transport.TransportError):
                transport.parse_capability_advertisement(raw)

    def test_fragmented_transport_reads_preserve_exact_capability_bytes(self):
        class Fragmented(io.BytesIO):
            def read(self, count=-1):
                return super().read(min(count, 2))
        raw = packet(b'# service=git-upload-pack\n') + b'0000' + advertisement()
        stream = Fragmented(raw)
        self.assertEqual(transport.read_v2_advertisement(stream), raw)
        self.assertFalse(transport.parse_capability_advertisement(raw).checkout_authorized)
        for end in (1, 3, len(raw) - 1):
            with self.subTest(end=end), self.assertRaises(transport.TransportError):
                transport.read_v2_advertisement(Fragmented(raw[:end]))

    def test_fragmentation_never_causes_v1_reference_payload_to_be_read(self):
        class Fragmented(io.BytesIO):
            def read(self, count=-1):
                return super().read(min(count, 1))
        service = packet(b'# service=git-upload-pack\n') + b'0000'
        stream = Fragmented(service + packet(fixture_payload('fragmented-reference')) + b'0000')
        with self.assertRaises(transport.TransportError):
            transport.read_v2_advertisement(stream)
        self.assertEqual(stream.tell(), len(service) + 4)

    def test_stream_reader_enforces_budget_before_reading_final_header(self):
        for raw in (advertisement(), packet(b'# service=git-upload-pack\n') + b'0000' + advertisement()):
            for budget in range(len(raw)):
                stream = io.BytesIO(raw)
                with self.subTest(budget=budget, length=len(raw)), patch.object(transport, 'MAX_CAPABILITY_BYTES', budget):
                    with self.assertRaises(transport.TransportError):
                        transport.read_v2_advertisement(stream)
                    self.assertLessEqual(stream.tell(), budget)
            with patch.object(transport, 'MAX_CAPABILITY_BYTES', len(raw)):
                self.assertEqual(transport.read_v2_advertisement(io.BytesIO(raw)), raw)

    def test_v1_reference_payload_is_not_read(self):
        service = packet(b'# service=git-upload-pack\n') + b'0000'
        ref_payload = fixture_payload('synthetic-reference')
        stream = io.BytesIO(service + packet(ref_payload) + b'0000')
        with self.assertRaises(transport.TransportError):
            transport.read_v2_advertisement(stream)
        self.assertEqual(stream.tell(), len(service) + 4)


class SyntheticShallowCheckoutTests(unittest.TestCase):
    def git(self, root, *args, data=None, extra_env=None, check=True):
        env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR') if key in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0',
                   GIT_ALLOW_PROTOCOL='file', GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0', LC_ALL='C')
        if extra_env:
            env.update(extra_env)
        command = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'gc.auto=0',
                   '-c', 'maintenance.auto=false', '-c', 'commit.gpgsign=false', *args]
        result = subprocess.run(command, cwd=root, env=env, input=data, capture_output=True, timeout=30)
        if check and result.returncode:
            raise AssertionError('synthetic Git command failed')
        return result

    def objects(self, root):
        raw = self.git(root, 'cat-file', '--batch-all-objects', '--batch-check=%(objectname) %(objecttype)').stdout
        return {tuple(row.decode('ascii').split()) for row in raw.splitlines()}

    def test_filter_capability_then_depth_one_sparse_checkout_never_materializes_fixture_private_blobs(self):
        temp_root = Path(tempfile.gettempdir()).resolve()
        repository = Path(__file__).resolve().parents[1]
        if temp_root == repository or repository in temp_root.parents:
            self.fail('synthetic checkout root must be outside the repository')
        with tempfile.TemporaryDirectory(prefix='shallow-checkout-fixture-', dir=temp_root) as directory:
            base = Path(directory); origin = base / 'origin'; origin.mkdir()
            self.git(origin, 'init', '-q')
            self.git(origin, 'config', 'user.name', 'Synthetic Fixture')
            self.git(origin, 'config', 'user.email', 'fixture@example.invalid')
            source = origin / 'src/allowed.py'; source.parent.mkdir(); source.write_bytes(fixture_payload('source-old'))
            private = origin / 'fixture-private/data.bin'; private.parent.mkdir(); private.write_bytes(fixture_payload('private-old'))
            paths = ('src/allowed.py', 'fixture-private/data.bin')
            self.git(origin, 'add', '--', *paths)
            old_tree = self.git(origin, 'write-tree').stdout.decode().strip()
            old_commit = self.git(origin, 'commit-tree', old_tree, '-m', 'fixture one').stdout.decode().strip()
            self.git(origin, 'update-ref', '--no-deref', 'HEAD', old_commit)
            old_blob = self.git(origin, 'rev-parse', 'HEAD:fixture-private/data.bin').stdout.decode().strip()
            private.write_bytes(fixture_payload('private-current'))
            self.git(origin, 'add', '--', 'fixture-private/data.bin')
            base_tree = self.git(origin, 'write-tree').stdout.decode().strip()
            pr_base = self.git(origin, 'commit-tree', base_tree, '-p', old_commit, '-m', 'fixture base').stdout.decode().strip()
            self.git(origin, 'update-ref', '--no-deref', 'HEAD', pr_base)
            source.write_bytes(fixture_payload('source-current'))
            self.git(origin, 'add', '--', 'src/allowed.py')
            new_tree = self.git(origin, 'write-tree').stdout.decode().strip()
            head = self.git(origin, 'commit-tree', new_tree, '-p', pr_base, '-m', 'fixture head').stdout.decode().strip()
            self.git(origin, 'update-ref', '--no-deref', 'HEAD', head)
            new_blob = self.git(origin, 'rev-parse', 'HEAD:fixture-private/data.bin').stdout.decode().strip()
            self.assertNotEqual(old_blob, new_blob)
            self.assertFalse(self.git(origin, 'for-each-ref', '--format=%(refname)').stdout.strip())

            # If filtering is not advertised, no clone is attempted.
            self.git(origin, 'config', 'uploadpack.allowFilter', 'false')
            unavailable = self.git(base, 'upload-pack', '--stateless-rpc', '--advertise-refs', str(origin),
                                   extra_env={'GIT_PROTOCOL': 'version=2'}).stdout
            with self.assertRaises(transport.TransportError):
                transport.parse_capability_advertisement(unavailable)
            self.assertFalse((base / 'blocked-checkout').exists())

            self.git(origin, 'config', 'uploadpack.allowFilter', 'true')
            available = self.git(base, 'upload-pack', '--stateless-rpc', '--advertise-refs', str(origin),
                                 extra_env={'GIT_PROTOCOL': 'version=2'}).stdout
            self.assertTrue(transport.parse_capability_advertisement(available).filter_advertised)
            checkout = base / 'bounded-checkout'
            result = self.git(base, 'clone', '--no-local', '--filter=blob:none', '--depth=1', '--no-checkout',
                              '--no-tags', origin.as_uri(), str(checkout))
            self.assertNotIn(b'filtering not recognized', result.stderr.lower())
            initial = self.objects(checkout)
            self.assertTrue(all(kind != 'blob' for _, kind in initial))
            self.assertNotIn((old_commit, 'commit'), initial)
            self.assertNotIn((pr_base, 'commit'), initial)
            self.assertNotIn((old_tree, 'tree'), initial)
            self.assertNotIn((old_blob, 'blob'), initial)
            self.assertNotIn((new_blob, 'blob'), initial)
            self.git(checkout, 'sparse-checkout', 'init', '--no-cone')
            self.git(checkout, 'sparse-checkout', 'set', '--no-cone', '--stdin', data=b'/src/allowed.py\n')
            self.git(checkout, 'checkout', '-q')
            after = self.objects(checkout)
            self.assertNotIn((old_commit, 'commit'), after)
            self.assertNotIn((pr_base, 'commit'), after)
            self.assertNotIn((old_blob, 'blob'), after)
            self.assertNotIn((new_blob, 'blob'), after)
            self.assertTrue((checkout / 'src/allowed.py').is_file())
            self.assertFalse((checkout / 'fixture-private/data.bin').exists())

            # Verify the exact fixture HEAD and reviewed source without any
            # protected fixture blob becoming present in the object store.
            identity = metadata.PRIdentity('fixture-owner/repo', 7, pr_base, head)
            response = {'data': {'repository': {'pullRequest': {
                'number': 7, 'state': 'OPEN', 'isCrossRepository': False,
                'baseRefOid': pr_base, 'headRefOid': head,
                                       'baseRef': {'target': {'__typename': 'Commit', 'oid': pr_base}},
                                       'headRef': {'target': {'__typename': 'Commit', 'oid': head}},
                'baseRepository': {'nameWithOwner': identity.repository},
                'headRepository': {'nameWithOwner': identity.repository}, 'changedFiles': 1,
                'files': {'totalCount': 1, 'nodes': [{'path': 'src/allowed.py', 'changeType': 'MODIFIED'}],
                          'pageInfo': {'hasNextPage': False, 'endCursor': None}},
            }}}}
            payload = fixture_payload('source-current')
            pin = reviewed.SourcePin(
                git_oid=hashlib.sha1(b'blob ' + str(len(payload)).encode() + b'\0' + payload).hexdigest(),
                sha256=hashlib.sha256(payload).hexdigest(), mode='100644')
            with patch.object(scope, 'EXCLUDED_PATHS', frozenset({'fixture-private/data.bin'})):
                with self.assertRaises(reviewed.CheckoutError):
                    reviewed.verify_exact_head_checkout(checkout, identity, lambda _cursor: response, frozenset({'src/allowed.py'}), {'src/allowed.py': pin})
                metadata.verify_checked_out_head(checkout, identity)
                reviewed.verify_reviewed_worktree(checkout, {'src/allowed.py': pin}, {'src/allowed.py': (pin).mode})
                (checkout / 'src/allowed.py').write_bytes(fixture_payload('tampered-source'))
                with self.assertRaises(reviewed.CheckoutError):
                    reviewed.verify_reviewed_worktree(checkout, {'src/allowed.py': pin}, {'src/allowed.py': (pin).mode})
            final = self.objects(checkout)
            self.assertNotIn((old_blob, 'blob'), final)
            self.assertNotIn((new_blob, 'blob'), final)


class TransportProbeVerdictTests(unittest.TestCase):
    """The scheduler must always get a verdict, never a silent blank.

    Before this, `python3 scripts/git_transport_preflight.py` printed nothing
    and exited 0, so any caller that checked for `ok` recorded a defect and any
    caller that only checked the exit code recorded a pass. Both were wrong.
    """

    def test_unobservable_capabilities_report_a_blocking_verdict(self):
        with patch.object(transport, 'github_capabilities',
                          side_effect=transport.TransportError('Git capability metadata unavailable')):
            report = transport.probe('owner/repo', 'token')
        self.assertFalse(report['ok'])
        self.assertEqual(report['state'], 'CAPABILITIES_NOT_OBSERVABLE')
        self.assertFalse(report['checkout_authorized'])

    def test_proven_capabilities_still_never_authorize_a_checkout(self):
        caps = transport.TransportCapabilities()
        with patch.object(transport, 'github_capabilities', return_value=caps):
            report = transport.probe('owner/repo', 'token')
        self.assertTrue(report['ok'])
        self.assertEqual(report['state'], 'V2_SHALLOW_FILTER_PROVEN')
        # The pre-existing boundary: advertised filtering is not checkout
        # authorization, and this probe must not weaken it.
        self.assertFalse(report['checkout_authorized'])

    def test_cli_without_a_token_fails_closed_not_silently(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('GITHUB_TOKEN', None)
            os.environ.pop('GH_TOKEN', None)
            code = transport.main([])
        self.assertEqual(code, 1)


if __name__ == '__main__':
    unittest.main()
