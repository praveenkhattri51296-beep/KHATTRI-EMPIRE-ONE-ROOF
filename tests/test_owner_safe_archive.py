"""Synthetic archive checks; protected historical artifacts remain unread."""
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / 'owner-safe-archive'
spec = importlib.util.spec_from_file_location('owner_safe_archive_synthetic_builder', HERE / 'build_archive.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class OwnerSafeArchiveTests(unittest.TestCase):
    def synthetic_payload(self):
        payload = {}
        for name in builder.EXPECTED_NAMES:
            if name.endswith('.zip'):
                nested = io.BytesIO()
                with zipfile.ZipFile(nested, 'w') as archive:
                    archive.writestr('SYNTHETIC.txt', 'fabricated fixture only')
                payload[name] = nested.getvalue()
            else:
                payload[name] = ('fabricated fixture ' + name).encode()
        return payload

    def test_synthetic_archive_keeps_three_separate_packages_without_launcher(self):
        _, data, _ = builder.build_bytes(self.synthetic_payload())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), 5)
            self.assertTrue(any(name.endswith('/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip') for name in names))
            self.assertTrue(any(name.endswith('/Owner-Guardian-v4.zip') for name in names))
            self.assertTrue(any(name.endswith('/Owner-Secure-Vault-v2.zip') for name in names))
            self.assertFalse(any(name.lower().endswith(('.cmd', '.ps1', '.exe', '.bat')) for name in names))
            for name in names:
                if name.endswith('.zip'):
                    with zipfile.ZipFile(io.BytesIO(archive.read(name))) as nested:
                        self.assertEqual(nested.namelist(), ['SYNTHETIC.txt'])
            manifest_name = next(name for name in names if name.endswith('/ARCHIVE-MANIFEST-SHA256.json'))
            manifest = json.loads(archive.read(manifest_name))
        self.assertEqual(manifest['archive_type'], 'storage_only_no_launcher')
        self.assertTrue(manifest['packages_remain_separate'])
        self.assertFalse(manifest['contains_secrets'])

    def test_synthetic_manifest_binds_fabricated_sources_and_is_deterministic(self):
        payload = self.synthetic_payload()
        first = builder.build_bytes(payload)
        self.assertEqual(first, builder.build_bytes(payload))
        manifest = json.loads(first[0])
        for name, data in payload.items():
            self.assertEqual(manifest['files'][name]['bytes'], len(data))
            self.assertEqual(manifest['files'][name]['sha256'], hashlib.sha256(data).hexdigest())
        self.assertEqual(first[2].decode().split()[0], hashlib.sha256(first[1]).hexdigest())

    def test_historical_verification_blocks_before_reads_or_preflight(self):
        with patch.object(builder, 'ROOT', builder.SOURCE_ROOT), \
             patch.object(builder, 'snapshot_preflight') as preflight, \
             patch.object(builder, 'bounded_read') as read, \
             patch.object(builder, 'build_bytes') as build:
            with self.assertRaisesRegex(ValueError, 'protected-scope hold'):
                builder.verify()
            preflight.assert_not_called()
            read.assert_not_called()
            build.assert_not_called()
        with patch.object(builder, 'ROOT', builder.SOURCE_ROOT), patch.object(builder.os, 'open') as opened:
            with self.assertRaisesRegex(ValueError, 'protected-scope hold'):
                builder.bounded_read(builder.SOURCE_ROOT / 'unused-synthetic-path', 100)
            opened.assert_not_called()
        with tempfile.TemporaryDirectory(prefix='synthetic-root-alias-') as temp:
            alias = Path(temp) / 'source-root-alias'
            alias.symlink_to(builder.SOURCE_ROOT, target_is_directory=True)
            with patch.object(builder, 'ROOT', alias), patch.object(builder, 'bounded_read') as read:
                with self.assertRaisesRegex(ValueError, 'protected-scope hold'):
                    builder.verify()
                read.assert_not_called()

    def test_readme_rejects_stale_combined_installer_and_secret_storage(self):
        readme = (HERE / 'README.md').read_text(encoding='utf-8')
        self.assertIn('not an installer', readme)
        self.assertIn('V1.9 is intentionally excluded', readme)
        self.assertIn('must never be placed in this archive', readme)
        self.assertIn('must not be retried unchanged', readme)


if __name__ == '__main__':
    unittest.main()
