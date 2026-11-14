import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import protected_checkout_scope as scope
from scripts import reviewed_checkout as checkout


# Fixture values are generated from tracked, non-protected source only.
FIXTURE_SOURCE = Path(__file__).resolve().parents[1] / 'scripts/resume_ledger_gate.py'


def fixture_payload(label):
    digest = hashlib.sha256(b'reviewed-checkout-fixture/v1\0' + FIXTURE_SOURCE.read_bytes()
                            + b'\0' + str(label).encode('ascii')).hexdigest()
    return ('# source-derived fixture ' + digest + '\n').encode('ascii')


def pin_for(data):
    return checkout.SourcePin(git_oid=hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest(),
                              sha256=hashlib.sha256(data).hexdigest(), mode='100644')


def disposable_directory(prefix):
    temp_root = Path(tempfile.gettempdir()).resolve()
    repository = Path(__file__).resolve().parents[1]
    if temp_root == repository or repository in temp_root.parents:
        raise AssertionError('synthetic checkout root must be outside the repository')
    return tempfile.TemporaryDirectory(prefix=prefix, dir=temp_root)


class ReviewedCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.path = 'fixture/source.py'
        self.payload = fixture_payload('source')
        self.pin = pin_for(self.payload)
        self.reviewed = {self.path: self.pin}
        self.entries = {p: ('100644', pin_for(fixture_payload(i)).git_oid)
                        for i, p in enumerate(sorted(scope.EXCLUDED_PATHS))}
        self.entries[self.path] = ('100644', self.pin.git_oid)

    def policy(self):
        return {'schema_version': 1, 'scope': 'SYNTHETIC_REGRESSION_INPUTS_ONLY',
                'complete_for_full_validation': False, 'checkout_authorized': False,
                'historical_aliases_checked': False, 'separate_binding_verified': False,
                'separately_bound_paths': ['.github/workflows/control-plane.yml',
                                           'config/reviewed-source-allowlist.json'],
                'sources': [{'path': self.path, 'git_oid': self.pin.git_oid,
                             'sha256': self.pin.sha256, 'mode': self.pin.mode}]}

    def test_externally_pinned_policy_detects_tamper_and_remains_incomplete(self):
        raw = json.dumps(self.policy(), sort_keys=True).encode()
        digest = hashlib.sha256(raw).hexdigest()
        policy = checkout.parse_reviewed_policy(raw, digest)
        self.assertEqual(len(policy.sources), 1)
        self.assertFalse(policy.complete_for_full_validation)
        self.assertFalse(policy.checkout_authorized)
        self.assertFalse(policy.historical_aliases_checked)
        self.assertNotIn(self.path, repr(policy))
        self.assertNotIn(self.pin.sha256, repr(policy))
        with self.assertRaises(TypeError):
            policy.sources[self.path] = self.pin
        with self.assertRaises(checkout.CheckoutError):
            checkout.parse_reviewed_policy(raw + b' ', digest)
        with self.assertRaises(checkout.CheckoutError):
            checkout.parse_reviewed_policy(raw, hashlib.sha256(fixture_payload('wrong-anchor')).hexdigest())
        elevated = self.policy(); elevated['checkout_authorized'] = True
        changed = json.dumps(elevated, sort_keys=True).encode()
        with self.assertRaises(checkout.CheckoutError):
            checkout.parse_reviewed_policy(changed, hashlib.sha256(changed).hexdigest())
        self.assertFalse(bool(policy))
        with self.assertRaises(TypeError):
            checkout.ReviewedPolicy(sources={}, separately_bound_paths=frozenset(), checkout_authorized=True)

    def test_exact_current_metadata_and_pins_pass_without_authorizing_checkout(self):
        modes = checkout.inspect_current_tree(self.entries, self.reviewed)
        self.assertEqual(modes, {self.path: '100644'})
        summary = checkout.CheckoutSummary(changed_path_count=1, reviewed_source_count=1)
        self.assertFalse(summary.checkout_authorized)
        self.assertFalse(summary.historical_aliases_checked)
        self.assertFalse(summary.protected_backup_verified)
        self.assertNotIn(self.path, repr(summary))
        self.assertFalse(summary.exact_base_head_comparison_verified)
        self.assertFalse(summary.upstream_changed_paths_complete)
        self.assertFalse(bool(summary))
        with self.assertRaises(TypeError):
            checkout.CheckoutSummary(changed_path_count=0, reviewed_source_count=0, checkout_authorized=True)

    def test_missing_excluded_path_or_wrong_pin_blocks(self):
        excluded = next(iter(scope.EXCLUDED_PATHS))
        del self.entries[excluded]
        with self.assertRaises(checkout.CheckoutError):
            checkout.inspect_current_tree(self.entries, self.reviewed)
        self.entries[excluded] = ('100644', pin_for(fixture_payload('excluded')).git_oid)
        self.entries[self.path] = ('100644', pin_for(fixture_payload('different-source')).git_oid)
        with self.assertRaises(checkout.CheckoutError):
            checkout.inspect_current_tree(self.entries, self.reviewed)

    def test_current_tree_alias_to_excluded_blob_blocks(self):
        for excluded in (next(iter(scope.PROTECTED_PATHS)), next(iter(scope.UNVERIFIED_PACKAGE_PATHS))):
            with self.subTest():
                original = self.entries[excluded]
                self.entries[excluded] = ('100644', self.pin.git_oid)
                with self.assertRaises(checkout.CheckoutError):
                    checkout.inspect_current_tree(self.entries, self.reviewed)
                self.entries[excluded] = original

    def test_ambiguous_metadata_and_unreviewed_policy_block(self):
        for path, item in (('fixture/../bad.py', ('100644', self.pin.git_oid)),
                           ('fixture/unknown.py', ('120000', self.pin.git_oid)),
                           ('fixture/source.py', ('100755', self.pin.git_oid)),
                           ('FIXTURE/source.py', ('100644', self.pin.git_oid))):
            with self.subTest():
                entries = dict(self.entries); entries[path] = item
                with self.assertRaises(checkout.CheckoutError):
                    checkout.inspect_current_tree(entries, self.reviewed)
        for policy in ({'fixture/*.py': self.pin},
                       {next(iter(scope.EXCLUDED_PATHS)): self.pin},
                       {self.path: checkout.SourcePin(self.pin.git_oid, 'f' * 63, '100644')}):
            with self.subTest(), self.assertRaises(checkout.CheckoutError):
                checkout.inspect_current_tree(self.entries, policy)

    def test_reviewed_file_hashes_match_both_git_oid_and_sha256(self):
        with disposable_directory('reviewed-source-fixture-') as directory:
            root = Path(directory); target = root / self.path; target.parent.mkdir()
            target.write_bytes(self.payload); target.chmod(0o644)
            checkout.verify_reviewed_worktree(root, self.reviewed, {self.path: '100644'})
            target.write_bytes(fixture_payload('changed'))
            with self.assertRaises(checkout.CheckoutError):
                checkout.verify_reviewed_worktree(root, self.reviewed, {self.path: '100644'})
            target.write_bytes(self.payload)
            wrong_sha = checkout.SourcePin(self.pin.git_oid, hashlib.sha256(fixture_payload('wrong-sha')).hexdigest(), '100644')
            with self.assertRaises(checkout.CheckoutError):
                checkout.verify_reviewed_worktree(root, {self.path: wrong_sha}, {self.path: '100644'})

    def test_unapproved_materialized_name_blocks_before_any_source_read(self):
        with disposable_directory('unapproved-source-fixture-') as directory:
            root = Path(directory); target = root / self.path; target.parent.mkdir()
            target.write_bytes(self.payload); target.chmod(0o644)
            unexpected = root / 'fixture-private/data.bin'; unexpected.parent.mkdir()
            unexpected.write_bytes(fixture_payload('private-fixture'))
            with patch.object(checkout, '_hash_source_beneath') as reader:
                with self.assertRaises(checkout.CheckoutError):
                    checkout.verify_reviewed_worktree(root, self.reviewed, {self.path: '100644'})
            reader.assert_not_called()

    def test_symlink_and_mode_drift_block(self):
        with disposable_directory('symlink-source-fixture-') as directory:
            root = Path(directory); target = root / self.path; target.parent.mkdir()
            target.write_bytes(self.payload); target.chmod(0o755)
            with self.assertRaises(checkout.CheckoutError):
                checkout.verify_reviewed_worktree(root, self.reviewed, {self.path: '100644'})
            target.unlink(); target.symlink_to('missing-fixture')
            with patch.object(checkout, '_hash_source_beneath') as reader:
                with self.assertRaises(checkout.CheckoutError):
                    checkout.verify_reviewed_worktree(root, self.reviewed, {self.path: '100644'})
            reader.assert_not_called()

    def test_unproven_metadata_blocks_before_tree_or_source_reads(self):
        summary = checkout.metadata.MetadataSummary(changed_count=0)
        with patch.object(checkout.metadata, 'verify_exact_head_metadata', return_value=summary), \
             patch.object(checkout.scope, '_git_metadata') as tree_reader, \
             patch.object(checkout, 'verify_reviewed_worktree') as source_reader:
            with self.assertRaises(checkout.CheckoutError):
                checkout.verify_exact_head_checkout(None, None, None, None, None)
            tree_reader.assert_not_called()
            source_reader.assert_not_called()


if __name__ == '__main__':
    unittest.main()
