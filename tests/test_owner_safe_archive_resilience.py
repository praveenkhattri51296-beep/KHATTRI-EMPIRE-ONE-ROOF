import hashlib
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('owner_safe_archive_builder', ROOT / 'owner-safe-archive/build_archive.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class OwnerArchiveResilienceTests(unittest.TestCase):
    def fingerprints(self):
        return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (builder.OUT, builder.MANIFEST, builder.CHECKSUM)}

    def test_budget_blocks_before_source_read_or_generation(self):
        before = self.fingerprints()
        with patch.object(builder, 'snapshot_preflight', return_value=({}, ['over budget'])), \
             patch.object(builder, 'bounded_read') as read, patch.object(builder, 'build_bytes') as build:
            with self.assertRaisesRegex(ValueError, 'reservation'):
                builder.verify()
        read.assert_not_called(); build.assert_not_called(); self.assertEqual(before, self.fingerprints())

    def test_wrong_nesting_duplicate_manifest_and_oversized_inputs_fail(self):
        payload = {name: b'content' for name in builder.EXPECTED_NAMES}
        with self.assertRaises(ValueError): builder.build_bytes({**payload, 'accidental.zip': b'archive'})
        with self.assertRaises(ValueError): builder.build_bytes({**payload, builder.MANIFEST.name: b'duplicate'})
        with patch.object(builder, 'MAX_INPUT_BYTES', 10):
            with self.assertRaisesRegex(ValueError, 'budget'): builder.build_bytes(payload)
        with patch.object(builder, 'MAX_ARCHIVE_BYTES', 10):
            with self.assertRaisesRegex(ValueError, 'budget'): builder.build_bytes(payload)

    def test_stale_manifest_or_archive_blocks_without_replacing_outputs(self):
        before = self.fingerprints(); real_read = builder.bounded_read
        for target in (builder.MANIFEST, builder.OUT, builder.CHECKSUM):
            with self.subTest(target=target), patch.object(builder, 'snapshot_preflight', return_value=({}, [])), \
                 patch.object(builder, 'bounded_read', side_effect=lambda path, limit: b'stale' if path == target else real_read(path, limit)):
                with self.assertRaisesRegex(ValueError, 'mismatch'): builder.verify()
                self.assertEqual(before, self.fingerprints())

    def test_interrupted_generation_does_not_modify_historical_artifacts(self):
        before = self.fingerprints()
        with patch.object(builder, 'snapshot_preflight', return_value=({}, [])), \
             patch.object(builder, 'build_bytes', side_effect=InterruptedError('interrupted')):
            with self.assertRaises(InterruptedError): builder.verify()
        self.assertEqual(before, self.fingerprints())

    def test_unsafe_and_oversized_paths_are_never_followed_or_deleted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); protected = root / 'protected'; protected.write_bytes(b'owner data')
            link = root / 'link'; link.symlink_to(protected)
            directory = root / 'outside'; directory.mkdir(); (directory / 'data').write_bytes(b'abc')
            parent = root / 'linked-parent'; parent.symlink_to(directory, target_is_directory=True)
            fifo = root / 'pipe'; os.mkfifo(fifo)
            with patch.object(builder, 'ROOT', root):
                for path in (link, parent / 'data'):
                    with self.subTest(path=path), self.assertRaises(ValueError): builder.bounded_read(path, 100)
                with self.assertRaises(ValueError): builder.bounded_read(protected, 2)
                with self.assertRaises(ValueError): builder.bounded_read(fifo, 100)
            self.assertEqual(protected.read_bytes(), b'owner data'); self.assertTrue(link.is_symlink()); self.assertTrue(fifo.exists())


if __name__ == '__main__': unittest.main()
