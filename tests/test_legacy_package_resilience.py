"""Exercise package verification only on fabricated, disposable inputs."""
import copy
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import legacy_package_verifier as packages


class LegacyPackageResilienceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='synthetic-packages-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        # Create synthetic source text only; never copy historical package bytes.
        for spec in packages.SPECS.values():
            for rel in spec['sources']:
                path = self.root / rel
                if path.suffix.lower() == '.zip':
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(('synthetic source: ' + path.name + '\n').encode())
        # The spec order places nested synthetic packages before the synthetic
        # control-center bundle that refers to them.
        for spec in packages.SPECS.values():
            payload = {Path(rel).name: (self.root / rel).read_bytes() for rel in spec['sources']}
            data, manifest_name, manifest = packages.build(spec, payload)
            base = self.root / spec['directory']
            base.mkdir(parents=True, exist_ok=True)
            archive = base / (spec['prefix'] + '.zip')
            archive.write_bytes(data)
            (base / 'PACKAGE-SHA256.txt').write_text(
                f'{hashlib.sha256(data).hexdigest()}  {archive.name}\n', encoding='utf-8')
            if manifest_name:
                (base / manifest_name).write_bytes(manifest)

    def artifacts(self, name):
        spec = packages.SPECS[name]
        base = self.root / spec['directory']
        paths = [base / (spec['prefix'] + '.zip'), base / 'PACKAGE-SHA256.txt']
        if spec['manifest'] == 'sums':
            paths.append(base / 'SHA256SUMS.txt')
        if spec['manifest'] == 'json':
            paths.append(base / 'PACKAGE-CONTENTS-SHA256.json')
        return {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}

    def test_historical_entrypoints_block_before_preflight_or_reads(self):
        with patch.object(packages, 'ROOT', packages.SOURCE_ROOT), \
             patch.object(packages, 'snapshot_preflight') as preflight, \
             patch.object(packages, 'read_bounded') as read, \
             patch.object(packages, 'build') as build:
            for name in packages.SPECS:
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'protected-scope hold'):
                    packages.verify(name)
            preflight.assert_not_called()
            read.assert_not_called()
            build.assert_not_called()
        with patch.object(packages, 'ROOT', packages.SOURCE_ROOT), patch.object(packages.os, 'open') as opened:
            with self.assertRaisesRegex(ValueError, 'protected-scope hold'):
                packages.read_bounded(packages.SOURCE_ROOT / 'unused-synthetic-path', 100)
            opened.assert_not_called()
        alias = self.root / 'source-root-alias'
        alias.symlink_to(packages.SOURCE_ROOT, target_is_directory=True)
        with patch.object(packages, 'ROOT', alias), patch.object(packages, 'read_bounded') as read:
            with self.assertRaisesRegex(ValueError, 'protected-scope hold'):
                packages.verify('owner-vault')
            read.assert_not_called()

    def test_all_six_synthetic_packages_reproduce_without_writes(self):
        with patch.object(packages, 'ROOT', self.root), \
             patch.object(packages, 'snapshot_preflight', return_value=({}, [])):
            for name in packages.SPECS:
                with self.subTest(name=name):
                    before = self.artifacts(name)
                    self.assertEqual(len(packages.verify(name)), 64)
                    self.assertEqual(before, self.artifacts(name))

    def test_budget_failure_happens_before_reads_or_generation(self):
        before = self.artifacts('owner-control-center')
        with patch.object(packages, 'ROOT', self.root), \
             patch.object(packages, 'snapshot_preflight', return_value=({}, ['over budget'])), \
             patch.object(packages, 'read_bounded') as read, patch.object(packages, 'build') as build:
            with self.assertRaisesRegex(ValueError, 'preflight'):
                packages.verify('owner-control-center')
        read.assert_not_called()
        build.assert_not_called()
        self.assertEqual(before, self.artifacts('owner-control-center'))

    def test_extra_or_duplicate_members_and_oversize_are_blocked(self):
        spec = copy.deepcopy(packages.SPECS['ch1-policy-diagnostic'])
        names = [Path(x).name for x in spec['sources']]
        payload = {name: b'a' for name in names}
        duplicate = copy.deepcopy(spec)
        duplicate['sources'] += (spec['sources'][0],)
        with self.assertRaises(ValueError):
            packages.build(duplicate, payload)
        extra = copy.deepcopy(spec)
        extra['sources'] += ('other/unexpected.zip',)
        with self.assertRaisesRegex(ValueError, 'nested'):
            packages.build(extra, {**payload, 'unexpected.zip': b'x'})
        with self.assertRaises(ValueError):
            packages.build(spec, {**payload, 'SHA256SUMS.txt': b'duplicate'})
        with patch.object(packages, 'MAX_INPUT', 1):
            with self.assertRaisesRegex(ValueError, 'budget'):
                packages.build(spec, payload)
        with patch.object(packages, 'MAX_ZIP', 1):
            with self.assertRaisesRegex(ValueError, 'budget'):
                packages.build(spec, payload)

    def test_stale_artifact_or_interruption_leaves_synthetic_fixtures_intact(self):
        with patch.object(packages, 'ROOT', self.root), \
             patch.object(packages, 'snapshot_preflight', return_value=({}, [])):
            for name, spec in packages.SPECS.items():
                before = self.artifacts(name)
                real = packages.read_bounded
                archive = self.root / spec['directory'] / (spec['prefix'] + '.zip')
                with self.subTest(name=name), \
                     patch.object(packages, 'read_bounded', side_effect=lambda path, limit: b'stale' if path == archive else real(path, limit)):
                    with self.assertRaisesRegex(ValueError, 'differs'):
                        packages.verify(name)
                    self.assertEqual(before, self.artifacts(name))
            before = self.artifacts('owner-guardian')
            with patch.object(packages, 'build', side_effect=InterruptedError('interruption')):
                with self.assertRaises(InterruptedError):
                    packages.verify('owner-guardian')
            self.assertEqual(before, self.artifacts('owner-guardian'))

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO fixture requires POSIX')
    def test_symlinks_fifos_and_parent_traversal_fail_without_cleanup(self):
        root = self.root / 'paths'
        root.mkdir()
        owner = root / 'owner'
        owner.write_bytes(b'synthetic owner content')
        link = root / 'link'
        link.symlink_to(owner)
        target = root / 'target'
        target.mkdir()
        (target / 'file').write_bytes(b'x')
        parent = root / 'parent'
        parent.symlink_to(target, target_is_directory=True)
        fifo = root / 'fifo'
        os.mkfifo(fifo)
        with patch.object(packages, 'ROOT', root):
            for path in (link, parent / 'file', fifo, root / '..' / 'outside'):
                with self.subTest(path=path), self.assertRaises((ValueError, OSError)):
                    packages.read_bounded(path, 100)
        self.assertEqual(owner.read_bytes(), b'synthetic owner content')
        self.assertTrue(link.is_symlink())
        self.assertTrue(fifo.exists())


if __name__ == '__main__':
    unittest.main()
