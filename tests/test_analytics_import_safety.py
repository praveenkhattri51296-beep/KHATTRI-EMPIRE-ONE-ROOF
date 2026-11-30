import contextlib
import csv
import io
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

    def test_ambiguous_or_truncated_exports_are_refused(self):
        for data in (b'title,ctr\nExample,12\n',
                     b'video_id,title,impressions\nabc,Example\n',
                     b'video_id,title\nabc,"unfinished\n',
                     b'video_id,title\nabc,"title"trailing\n',
                     b'video_id,ctr\nabc,12\n abc ,13\n'):
            with self.subTest(data=data), self.assertRaises((ValueError, csv.Error)):
                importer.parse_csv(data, 'synthetic.csv')

    def test_repeated_cli_import_preserves_first_evidence_and_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / 'state').mkdir()
            source = root / 'synthetic.csv'
            raw = b'video_id,returning_viewers\nfixture-a,2\nfixture-b,3\n'
            source.write_bytes(raw)
            # Isolated fixture reservation only; production gate is unchanged.
            with patch.object(importer, 'ROOT', root), \
                 patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, [])), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                # create_output's default root is bound at definition time;
                # bind only this synthetic CLI invocation to the fixture.
                create = importer.create_output
                with patch.object(importer, 'create_output', side_effect=lambda payload: create(payload, root)):
                    self.assertEqual(importer.main([str(source)]), 0)
                    output = root / 'state/analytics.json'; first = output.read_bytes()
                    self.assertEqual(importer.main([str(source)]), 1)
            self.assertEqual(output.read_bytes(), first)
            self.assertEqual(source.read_bytes(), raw)
            self.assertEqual(sum(row['returning_viewers'] for row in json.loads(first)['videos']), 5)
            self.assertEqual(list((root / 'state').iterdir()), [output])

    def test_blank_cells_and_summary_rows_remain_supported(self):
        data = b'video_id,title,impressions\n,Total,12\nabc,,\ndef,Other,4\n'
        result = json.loads(importer.parse_csv(data, 'synthetic.csv'))
        self.assertEqual([row['video_id'] for row in result['videos']], ['abc', 'def'])
        self.assertEqual(result['videos'][0]['impressions'], 0)

    def test_duplicate_later_row_never_publishes_partial_import(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'synthetic.csv'
            path.write_bytes(b'video_id,title\nabc,private-fixture-title\nabc,Other\n')
            diagnostics = io.StringIO()
            with patch.object(importer, 'create_output') as create, contextlib.redirect_stderr(diagnostics):
                self.assertEqual(importer.main([str(path)]), 1)
            create.assert_not_called()
            self.assertNotIn('private-fixture-title', diagnostics.getvalue())

    def test_count_fields_reject_negative_fractional_and_inexact_values(self):
        for field in ('impressions', 'returning_viewers'):
            for value in ('-1', '1.5', 'NaN', 'Infinity', '9007199254740993',
                          '9007199254740991.1', '1e999999'):
                data = f'video_id,{field}\nabc,{value}\n'.encode()
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    importer.parse_csv(data, 'synthetic.csv')

    def test_malformed_numeric_punctuation_is_not_silently_repaired(self):
        for field, values in (
                ('ctr', ('1%2', '%%12', '12%%', '1,,2', '1_2', '1,2', '%')),
                ('impressions', ('1,,2', '1,2', ',12', '12,', '1_2', '1,2345'))):
            for value in values:
                data = f'video_id,{field}\nabc,"{value}"\n'.encode()
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    importer.parse_csv(data, 'synthetic.csv')

    def test_import_rejects_aggregate_returning_count_unusable_by_summary(self):
        # Each row can be valid while the downstream JSON-safe sum is not.
        maximum = 2**53 - 1
        for first, second in ((maximum, 1), (maximum - 1, 2)):
            raw = f'video_id,returning_viewers\nfirst,{first}\nsecond,{second}\n'.encode()
            with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                importer.parse_csv(raw, 'synthetic.csv')

    def test_import_summary_count_boundary_round_trips_without_output_writes(self):
        maximum = 2**53 - 1
        raw = f'video_id,returning_viewers\nfirst,{maximum - 1}\nsecond,1\n'.encode()
        payload = json.loads(importer.parse_csv(raw, 'synthetic.csv'))
        from autopilot import operations
        with tempfile.TemporaryDirectory() as td, \
             patch.object(operations, '_quality_json', return_value=payload), \
             patch.object(operations, 'atomic_json') as write:
            result = operations.analytics_summary(Path(td))
        self.assertEqual(result['returning_viewers'], maximum)
        self.assertEqual(result['videos'], 2)
        write.assert_called_once()

    def test_json_expansion_cannot_create_evidence_larger_than_summary_reader(self):
        title = '\u0915' * 100
        raw = ('video_id,title\n' + ''.join(f'fixture-{i},{title}\n' for i in range(3000))).encode('utf-8')
        self.assertLess(len(raw), importer.MAX_INPUT)
        with self.assertRaises(ValueError):
            importer.parse_csv(raw, 'synthetic.csv')

    def test_output_over_reader_limit_is_refused_before_reservation_or_creation(self):
        from scripts.ci_artifact_secret_gate import MAX_FILE
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / 'state').mkdir()
            with patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, [])) as budget:
                with self.assertRaises(ValueError):
                    importer.create_output(b' ' * (MAX_FILE + 1), root)
            budget.assert_not_called()
            self.assertEqual(list((root / 'state').iterdir()), [])

    def test_exact_shared_byte_limit_publishes_and_summarizes_in_temporary_root(self):
        from scripts.ci_artifact_secret_gate import MAX_FILE
        from autopilot.operations import analytics_summary
        payload = importer.parse_csv(b'video_id,ctr,returning_viewers\nfirst,12,2\nsecond,18,3\n', 'synthetic.csv')
        payload += b' ' * (MAX_FILE - len(payload))
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / 'state').mkdir()
            with patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, [])):
                importer.create_output(payload, root)
            summary = analytics_summary(root)
            self.assertEqual(summary['videos'], 2)
            self.assertEqual(summary['avg_ctr'], 15)
            self.assertEqual(summary['returning_viewers'], 5)
            self.assertEqual((root / 'state/analytics.json').stat().st_size, MAX_FILE)
            self.assertEqual((root / 'state/analytics.json').stat().st_nlink, 1)
            self.assertEqual(json.loads((root / 'reports/analytics-summary.json').read_bytes()), summary)

    def test_valid_numeric_formats_remain_supported(self):
        for field, value, expected in (('ctr', '12%', 12), ('ctr', '1.2e1', 12),
                                       ('ctr', '.5', .5), ('impressions', '1,234', 1234),
                                       ('impressions', '1,234.0', 1234)):
            data = f'video_id,{field}\nabc,"{value}"\n'.encode()
            with self.subTest(field=field, value=value):
                row = json.loads(importer.parse_csv(data, 'synthetic.csv'))['videos'][0]
                self.assertEqual(row[field], expected)

    def test_count_fields_preserve_exact_domain_and_blank_compatibility(self):
        for value, expected in (('', 0), ('0', 0), ('12.0', 12), ('1e3', 1000),
                                ('"1,234"', 1234), ('9007199254740991', 9007199254740991)):
            with self.subTest(value=value):
                data = f'video_id,impressions,returning_viewers\nabc,{value},{value}\n'.encode()
                row = json.loads(importer.parse_csv(data, 'synthetic.csv'))['videos'][0]
                self.assertEqual(row['impressions'], expected)
                self.assertEqual(row['returning_viewers'], expected)
                self.assertIs(type(row['impressions']), int)

    def test_invalid_count_in_later_row_never_publishes_partial_import(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'synthetic.csv'
            raw = b'video_id,title,impressions\nfirst,private-fixture-title,12\nsecond,private-fixture-title,-1\n'
            path.write_bytes(raw)
            diagnostics = io.StringIO()
            with patch.object(importer, 'create_output') as create, contextlib.redirect_stderr(diagnostics):
                self.assertEqual(importer.main([str(path)]), 1)
            create.assert_not_called()
            self.assertEqual(path.read_bytes(), raw)
            self.assertNotIn('private-fixture-title', diagnostics.getvalue())

    def test_source_replacement_during_read_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'synthetic.csv'
            replacement = Path(td) / 'replacement.csv'
            raw = b'video_id,title\nabc,Fixture\n'
            path.write_bytes(raw); replacement.write_bytes(raw)
            real_fdopen = os.fdopen
            class ReplacingReader:
                def __init__(self, stream): self.stream = stream
                def __enter__(self): return self
                def __exit__(self, *args): return self.stream.__exit__(*args)
                def fileno(self): return self.stream.fileno()
                def read(self, count):
                    data = self.stream.read(count)
                    replacement.replace(path)
                    return data
            with patch.object(importer.os, 'fdopen', side_effect=lambda *a, **kw: ReplacingReader(real_fdopen(*a, **kw))):
                with self.assertRaises(ValueError):
                    importer.read_source(path)
            self.assertEqual(path.read_bytes(), raw)

    def test_source_mutation_during_read_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / 'synthetic.csv'; path.write_bytes(b'video_id\nabc\n')
            real_fstat = os.fstat
            calls = []
            def mutate_after_observation(fd):
                info = real_fstat(fd); calls.append(True)
                if len(calls) == 1:
                    path.write_bytes(b'video_id\nchanged-longer\n')
                return info
            with patch.object(importer.os, 'fstat', side_effect=mutate_after_observation):
                with self.assertRaises(ValueError):
                    importer.read_source(path)

    def test_hardlinked_export_is_not_read_as_independent_source(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / 'synthetic.csv'; raw = b'video_id,title\nfixture,Fixture\n'
            source.write_bytes(raw)
            alias = Path(td) / 'alias.csv'; os.link(source, alias)
            for path in (source, alias):
                with self.subTest(path=path.name), self.assertRaises(ValueError):
                    importer.read_source(path)
            self.assertEqual(source.read_bytes(), raw)
            self.assertEqual(alias.read_bytes(), raw)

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

    def test_stop_blocks_import_before_reading_source(self):
        with patch.object(importer, 'stop_requested', return_value=(True, 'fixture'), create=True), \
                patch.object(importer, 'read_source') as read, \
                patch.object(importer, 'create_output') as create, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(importer.main(['not-read.csv']), 1)
        read.assert_not_called()
        create.assert_not_called()

    def test_stop_blocks_output_and_late_stop_cleans_unpublished_temporary(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td); (root / 'state').mkdir()
            output = root / 'state/analytics.json'
            marker = root / 'STOP'; marker.mkdir()
            with patch.object(importer.snapshot_budget_gate, 'evaluate') as budget:
                with self.assertRaises(ValueError):
                    importer.create_output(b'new', root)
            budget.assert_not_called()
            marker.rmdir()
            original_fsync = os.fsync
            def stopped_fsync(fd):
                original_fsync(fd)
                marker.mkdir()
            with patch.object(importer.snapshot_budget_gate, 'evaluate', return_value=({}, [])), \
                    patch.object(importer.os, 'fsync', side_effect=stopped_fsync):
                with self.assertRaises(ValueError):
                    importer.create_output(b'new', root)
            self.assertFalse(output.exists())
            self.assertEqual(list(output.parent.iterdir()), [])
            self.assertTrue(marker.is_dir())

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
