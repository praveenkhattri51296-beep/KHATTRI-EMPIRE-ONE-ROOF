"""Failure-path verification using exclusively fabricated archive fixtures."""
import hashlib
import importlib.util
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('owner_safe_archive_builder', ROOT / 'owner-safe-archive/build_archive.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class OwnerArchiveResilienceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='synthetic-owner-archive-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        inputs = self.root / 'inputs'
        inputs.mkdir()
        sources = {}
        for name in builder.EXPECTED_NAMES:
            path = inputs / name
            if name.endswith('.zip'):
                nested = io.BytesIO()
                with zipfile.ZipFile(nested, 'w') as archive:
                    archive.writestr('SYNTHETIC.txt', 'fabricated fixture only')
                path.write_bytes(nested.getvalue())
            else:
                path.write_bytes(('fabricated input ' + name).encode())
            sources[name] = path
        outdir = self.root / 'outputs'
        outdir.mkdir()
        self.out = outdir / 'Owner-Safe-Archive-v1.zip'
        self.manifest = outdir / 'ARCHIVE-MANIFEST-SHA256.json'
        self.checksum = outdir / 'PACKAGE-SHA256.txt'
        self.overrides = patch.multiple(builder, ROOT=self.root, SOURCES=sources,
                                        OUT=self.out, MANIFEST=self.manifest, CHECKSUM=self.checksum)
        self.overrides.start()
        self.addCleanup(self.overrides.stop)
        payload = {name: path.read_bytes() for name, path in sources.items()}
        manifest, archive, checksum = builder.build_bytes(payload)
        self.manifest.write_bytes(manifest)
        self.out.write_bytes(archive)
        self.checksum.write_bytes(checksum)

    def fingerprints(self):
        return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.out, self.manifest, self.checksum)}

    def test_synthetic_fixture_reproduces_without_modifying_any_artifact(self):
        before = self.fingerprints()
        with patch.object(builder, 'snapshot_preflight', return_value=({}, [])):
            self.assertEqual(len(builder.verify()), 64)
        self.assertEqual(before, self.fingerprints())

    def test_budget_blocks_before_source_read_or_generation(self):
        before = self.fingerprints()
        with patch.object(builder, 'snapshot_preflight', return_value=({}, ['over budget'])), \
             patch.object(builder, 'bounded_read') as read, patch.object(builder, 'build_bytes') as build:
            with self.assertRaisesRegex(ValueError, 'reservation'):
                builder.verify()
        read.assert_not_called()
        build.assert_not_called()
        self.assertEqual(before, self.fingerprints())

    def test_wrong_nesting_duplicate_manifest_and_oversized_inputs_fail(self):
        payload = {name: b'fabricated content' for name in builder.EXPECTED_NAMES}
        with self.assertRaises(ValueError):
            builder.build_bytes({**payload, 'accidental.zip': b'archive'})
        with self.assertRaises(ValueError):
            builder.build_bytes({**payload, builder.MANIFEST.name: b'duplicate'})
        with patch.object(builder, 'MAX_INPUT_BYTES', 10):
            with self.assertRaisesRegex(ValueError, 'budget'):
                builder.build_bytes(payload)
        with patch.object(builder, 'MAX_ARCHIVE_BYTES', 10):
            with self.assertRaisesRegex(ValueError, 'budget'):
                builder.build_bytes(payload)

    def test_stale_manifest_or_archive_blocks_without_replacing_fixtures(self):
        before = self.fingerprints()
        real_read = builder.bounded_read
        for target in (self.manifest, self.out, self.checksum):
            with self.subTest(target=target), patch.object(builder, 'snapshot_preflight', return_value=({}, [])), \
                 patch.object(builder, 'bounded_read', side_effect=lambda path, limit: b'stale' if path == target else real_read(path, limit)):
                with self.assertRaisesRegex(ValueError, 'mismatch'):
                    builder.verify()
                self.assertEqual(before, self.fingerprints())

    def test_interrupted_generation_does_not_modify_synthetic_artifacts(self):
        before = self.fingerprints()
        with patch.object(builder, 'snapshot_preflight', return_value=({}, [])), \
             patch.object(builder, 'build_bytes', side_effect=InterruptedError('interrupted')):
            with self.assertRaises(InterruptedError):
                builder.verify()
        self.assertEqual(before, self.fingerprints())

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO fixture requires POSIX')
    def test_unsafe_and_oversized_paths_are_never_followed_or_deleted(self):
        root = self.root / 'paths'
        root.mkdir()
        owner = root / 'owner'
        owner.write_bytes(b'synthetic owner data')
        link = root / 'link'
        link.symlink_to(owner)
        directory = root / 'outside'
        directory.mkdir()
        (directory / 'data').write_bytes(b'abc')
        parent = root / 'linked-parent'
        parent.symlink_to(directory, target_is_directory=True)
        fifo = root / 'pipe'
        os.mkfifo(fifo)
        for path in (link, parent / 'data'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                builder.bounded_read(path, 100)
        with self.assertRaises(ValueError):
            builder.bounded_read(owner, 2)
        with self.assertRaises(ValueError):
            builder.bounded_read(fifo, 100)
        self.assertEqual(owner.read_bytes(), b'synthetic owner data')
        self.assertTrue(link.is_symlink())
        self.assertTrue(fifo.exists())


if __name__ == '__main__':
    unittest.main()
