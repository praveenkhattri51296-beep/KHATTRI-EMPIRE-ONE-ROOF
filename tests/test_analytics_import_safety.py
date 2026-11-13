import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import analytics_import as importer


class AnalyticsImportSafetyTests(unittest.TestCase):
    def test_valid_and_duplicate_headers(self):
        data = b'video id,title,ctr,impressions\nabc,Example,50,12\n'
        result = json.loads(importer.parse_csv(data, 'export.csv'))
        self.assertEqual(result['videos'][0]['ctr'], 50)
        for bad in (b'video id,video_id\na,b\n', b'video id,ctr\na,nan\n', b'video id,ctr\na,101\n', b'video id\na,extra\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                importer.parse_csv(bad, 'export.csv')

    def test_input_limits_and_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / 'data.csv'; file.write_bytes(b'a\n')
            link = root / 'link'; link.symlink_to(file)
            with self.assertRaises(ValueError): importer.read_source(link)
            with patch.object(importer, 'MAX_INPUT', 1):
                with self.assertRaises(ValueError): importer.read_source(file)
                with self.assertRaises(ValueError): importer.parse_csv(b'aa', 'x')
            with patch.object(importer, 'MAX_ROWS', 1):
                with self.assertRaises(ValueError): importer.parse_csv(b'video_id\na\nb\n', 'x')

    def test_atomic_private_creation_never_overwrites_existing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'state').mkdir()
            path = root / 'state/analytics.json'
            with patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, [])):
                importer.create_output(b'first', root)
                self.assertEqual(path.read_bytes(), b'first')
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with self.assertRaises(FileExistsError): importer.create_output(b'second', root)
            self.assertEqual(path.read_bytes(), b'first')
            self.assertEqual([p.name for p in path.parent.iterdir()], ['analytics.json'])

    def test_reservation_symlink_and_interruption_block_without_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'state').mkdir()
            path = root / 'state/analytics.json'
            with patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, ['blocked'])):
                with self.assertRaises(ValueError): importer.create_output(b'data', root)
            self.assertFalse(path.exists())
            with patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, [])), patch.object(importer.os, 'link', side_effect=OSError('interrupted')):
                with self.assertRaises(OSError): importer.create_output(b'data', root)
            self.assertEqual(list(path.parent.iterdir()), [])
            target = root / 'owner.txt'; target.write_text('preserve')
            path.symlink_to(target)
            with self.assertRaises(ValueError): importer.create_output(b'data', root)
            self.assertEqual(target.read_text(), 'preserve')


if __name__ == '__main__':
    unittest.main()
