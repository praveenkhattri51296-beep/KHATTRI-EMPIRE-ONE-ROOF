import copy
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import legacy_package_verifier as packages


class LegacyPackageResilienceTests(unittest.TestCase):
    def artifacts(self, name):
        spec = packages.SPECS[name]; base = packages.ROOT / spec['directory']
        paths = [base / (spec['prefix'] + '.zip'), base / 'PACKAGE-SHA256.txt']
        if spec['manifest'] == 'sums': paths.append(base / 'SHA256SUMS.txt')
        if spec['manifest'] == 'json': paths.append(base / 'PACKAGE-CONTENTS-SHA256.json')
        return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}

    def test_all_six_exact_legacy_packages_reproduce_without_writes(self):
        for name in packages.SPECS:
            with self.subTest(name=name):
                before = self.artifacts(name); self.assertEqual(len(packages.verify(name)), 64)
                self.assertEqual(before, self.artifacts(name))

    def test_budget_failure_happens_before_reads_or_generation(self):
        before = self.artifacts('owner-control-center')
        with patch.object(packages, 'snapshot_preflight', return_value=({}, ['over budget'])), \
             patch.object(packages, 'read_bounded') as read, patch.object(packages, 'build') as build:
            with self.assertRaisesRegex(ValueError, 'preflight'): packages.verify('owner-control-center')
        read.assert_not_called(); build.assert_not_called(); self.assertEqual(before, self.artifacts('owner-control-center'))

    def test_extra_or_duplicate_members_and_oversize_are_blocked(self):
        spec = copy.deepcopy(packages.SPECS['ch1-policy-diagnostic'])
        names = [Path(x).name for x in spec['sources']]; payload = {name: b'a' for name in names}
        duplicate = copy.deepcopy(spec); duplicate['sources'] += (spec['sources'][0],)
        with self.assertRaises(ValueError): packages.build(duplicate, payload)
        extra = copy.deepcopy(spec); extra['sources'] += ('other/unexpected.zip',)
        with self.assertRaisesRegex(ValueError, 'nested'): packages.build(extra, {**payload, 'unexpected.zip': b'x'})
        with self.assertRaises(ValueError): packages.build(spec, {**payload, 'SHA256SUMS.txt': b'duplicate'})
        with patch.object(packages, 'MAX_INPUT', 1):
            with self.assertRaisesRegex(ValueError, 'budget'): packages.build(spec, payload)
        with patch.object(packages, 'MAX_ZIP', 1):
            with self.assertRaisesRegex(ValueError, 'budget'): packages.build(spec, payload)

    def test_stale_artifact_or_interruption_leaves_everything_intact(self):
        for name in packages.SPECS:
            spec = packages.SPECS[name]; before = self.artifacts(name); real = packages.read_bounded
            archive = packages.ROOT / spec['directory'] / (spec['prefix'] + '.zip')
            with self.subTest(name=name), patch.object(packages, 'snapshot_preflight', return_value=({}, [])), \
                 patch.object(packages, 'read_bounded', side_effect=lambda path, limit: b'stale' if path == archive else real(path, limit)):
                with self.assertRaisesRegex(ValueError, 'differs'): packages.verify(name)
                self.assertEqual(before, self.artifacts(name))
        before = self.artifacts('owner-guardian')
        with patch.object(packages, 'snapshot_preflight', return_value=({}, [])), \
             patch.object(packages, 'build', side_effect=InterruptedError('interruption')):
            with self.assertRaises(InterruptedError): packages.verify('owner-guardian')
        self.assertEqual(before, self.artifacts('owner-guardian'))

    def test_symlinks_fifos_and_parent_traversal_fail_without_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); owner = root / 'owner'; owner.write_bytes(b'owner content')
            link = root / 'link'; link.symlink_to(owner)
            target = root / 'target'; target.mkdir(); (target / 'file').write_bytes(b'x')
            parent = root / 'parent'; parent.symlink_to(target, target_is_directory=True)
            fifo = root / 'fifo'; os.mkfifo(fifo)
            with patch.object(packages, 'ROOT', root):
                for path in (link, parent / 'file', fifo, root / '..' / 'outside'):
                    with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                        packages.read_bounded(path, 100)
            self.assertEqual(owner.read_bytes(), b'owner content'); self.assertTrue(link.is_symlink()); self.assertTrue(fifo.exists())


if __name__ == '__main__': unittest.main()
