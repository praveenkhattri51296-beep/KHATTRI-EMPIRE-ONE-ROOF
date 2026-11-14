import io
import os
import tempfile
import zipfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import secret_review_scope as scope


class SecretReviewScopeTests(unittest.TestCase):
    def test_exact_approval_is_mandatory_and_deny_overrides_allow(self):
        good = 'project/review.txt'
        self.assertEqual(scope.authorize_file(good, frozenset({good})), scope.AUTHORIZED)
        self.assertEqual(scope.authorize_file('project/not-reviewed.txt', frozenset({good})), scope.BLOCKED)
        for path in ('../review.txt', '/project/review.txt', 'project//review.txt',
                     'project/./review.txt', 'project/%2e%2e/review.txt', r'project\review.txt',
                     'project/finance.txt', 'project/MONEY.txt', 'project/trading.txt',
                     'JARVIS-PATCH/example.txt', 'project/financials.txt', 'project/bank.txt',
                     'project/naïve.txt', 'project/review.txt\n'):
            with self.subTest(path=path):
                self.assertEqual(scope.authorize_file(path, frozenset({path})), scope.BLOCKED)
        self.assertEqual(scope.authorize_file(good, frozenset()), scope.BLOCKED)
        self.assertEqual(scope.authorize_file(good, {good}), scope.BLOCKED)
        self.assertEqual(scope.authorize_file(good, frozenset({good, 'finance/ignored.txt'})), scope.BLOCKED)

    def test_archives_require_each_exact_member_chain(self):
        archive = 'approved/project.zip'; chain = (archive, 'one.zip', 'source.txt')
        approved = frozenset({chain})
        self.assertEqual(scope.authorize_archive_chain(archive, chain[1:], approved), scope.AUTHORIZED)
        for members in [('one.zip', 'other.txt'), ('../secret.txt',), ('finance/item.txt',),
                        ('JARVIS-PATCH/file.txt',), ('one.zip',), (), ('a', 'b', 'c', 'd', 'e')]:
            with self.subTest(members=members):
                self.assertEqual(scope.authorize_archive_chain(archive, members, approved), scope.BLOCKED)
        self.assertEqual(scope.authorize_archive_chain('unapproved.zip', chain[1:], approved), scope.BLOCKED)
        self.assertEqual(scope.authorize_archive_chain(archive, list(chain[1:]), approved), scope.BLOCKED)

    def test_archive_reader_never_opens_unapproved_member_or_extracts(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); archive = root / 'project.zip'
            nested = io.BytesIO()
            with zipfile.ZipFile(nested, 'w') as z: z.writestr('approved.txt', 'example')
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('nested.zip', nested.getvalue())
                z.writestr('finance/secret.txt', 'do not read')
            paths = frozenset({'project.zip'}); chains = frozenset({('project.zip', 'nested.zip', 'approved.txt')})
            self.assertEqual(scope.read_approved_archive_member(root, 'project.zip', ('nested.zip', 'approved.txt'), paths, chains), b'example')
            with patch.object(scope, 'read_approved', side_effect=AssertionError('unauthorized open')):
                for member in [('finance/secret.txt',), ('nested.zip', 'other.txt'), ('nested.zip', '../secret.txt')]:
                    with self.subTest(member=member), self.assertRaises(PermissionError):
                        scope.read_approved_archive_member(root, 'project.zip', member, paths, chains)
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['project.zip'])

    def test_archive_rejects_duplicate_and_symlink_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); archive = root / 'project.zip'; paths = frozenset({'project.zip'})
            chains = frozenset({('project.zip', 'approved.txt')})
            info = zipfile.ZipInfo('approved.txt'); info.create_system = 3; info.external_attr = (0o120777 << 16)
            with zipfile.ZipFile(archive, 'w') as z: z.writestr(info, 'target')
            with self.assertRaises(PermissionError): scope.read_approved_archive_member(root, 'project.zip', ('approved.txt',), paths, chains)
            with zipfile.ZipFile(archive, 'w') as z:
                z.writestr('approved.txt', 'one')
                import warnings
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore', UserWarning)
                    z.writestr('approved.txt', 'two')
            with self.assertRaises(PermissionError): scope.read_approved_archive_member(root, 'project.zip', ('approved.txt',), paths, chains)

    def test_filesystem_read_never_opens_unapproved_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'project').mkdir(); p = root / 'project/data.txt'; p.write_text('example')
            approved = frozenset({'project/data.txt'})
            self.assertEqual(scope.read_approved(root, 'project/data.txt', approved), b'example')
            with patch.object(scope.os, 'open', side_effect=AssertionError('unauthorized open')):
                with self.assertRaises(PermissionError): scope.read_approved(root, 'project/other.txt', approved)
            with self.assertRaises(PermissionError): scope.read_approved(root, 'project/data.txt', approved, 2)
            p.unlink(); p.symlink_to(root / 'other.txt')
            (root / 'other.txt').write_text('preserve')
            with self.assertRaises(PermissionError): scope.read_approved(root, 'project/data.txt', approved)
            self.assertEqual((root / 'other.txt').read_text(), 'preserve')

    def test_rejects_symlink_parent_hardlink_and_non_regular(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'project').mkdir(); outside = root / 'outside'; outside.mkdir()
            target = outside / 'data.txt'; target.write_text('preserve')
            (root / 'project/link').symlink_to(outside, target_is_directory=True)
            with self.assertRaises(PermissionError):
                scope.read_approved(root, 'project/link/data.txt', frozenset({'project/link/data.txt'}))
            linked = root / 'project/hard.txt'; os.link(target, linked)
            with self.assertRaises(PermissionError): scope.read_approved(root, 'project/hard.txt', frozenset({'project/hard.txt'}))
            os.mkfifo(root / 'project/pipe')
            with self.assertRaises(PermissionError): scope.read_approved(root, 'project/pipe', frozenset({'project/pipe'}))
            self.assertEqual(target.read_text(), 'preserve')


if __name__ == '__main__': unittest.main()
