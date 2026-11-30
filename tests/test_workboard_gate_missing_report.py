import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import ultimate_workboard_gate


class MissingWorkboardReportTests(unittest.TestCase):
    def test_missing_ignored_report_returns_structured_block_without_regeneration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = io.StringIO()
            with patch.object(ultimate_workboard_gate, "ROOT", root), \
                    patch.object(ultimate_workboard_gate, "P", root / "config/ultimate-master-workboard.json"), \
                    contextlib.redirect_stdout(output):
                result = ultimate_workboard_gate.main()
            self.assertFalse((root / "reports/ultimate-status.json").exists())
        report = json.loads(output.getvalue())
        self.assertEqual(result, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["failures"], ["current ultimate-status report is missing, unsafe, oversized, or invalid"])
        self.assertIn("without regenerating reports", report["truth"])
        self.assertNotIn(temp, output.getvalue())

    def test_board_loader_preserves_extensions_and_rejects_inexact_score_domains(self):
        import copy
        original = json.loads(ultimate_workboard_gate.P.read_text())
        original['fixture_extension'] = {'text': 'नमस्ते', 'enabled': False, 'nullable': None}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'board.json'
            path.write_text(json.dumps(original))
            with patch.object(ultimate_workboard_gate, 'P', path):
                self.assertEqual(ultimate_workboard_gate._load_board(), original)
                for key, value in (('earned', True), ('earned', 1.0), ('earned', -1),
                                   ('earned', 101), ('possible', False), ('possible', 0),
                                   ('possible', '100')):
                    changed = copy.deepcopy(original); changed['score_lines'][0][key] = value
                    raw = json.dumps(changed); path.write_text(raw)
                    with self.subTest(key=key, value=value):
                        with self.assertRaises(ValueError): ultimate_workboard_gate._load_board()
                        self.assertEqual(path.read_text(), raw)

    def test_invalid_board_blocks_before_dependent_receipt_inspection(self):
        import copy
        from scripts import ch1_owner_receipt_gate
        board = json.loads(ultimate_workboard_gate.P.read_text())
        variants = []
        duplicate = copy.deepcopy(board)
        duplicate['score_lines'].append(copy.deepcopy(duplicate['score_lines'][0]))
        variants.append(json.dumps(duplicate))
        for value in (None, {}, [None], [{'name': []}], []):
            changed = copy.deepcopy(board); changed['score_lines'] = value
            variants.append(json.dumps(changed))
        variants += ['{"score_lines":[],"score_lines":[]}', '{"extension":NaN}', '[]']
        for index, raw in enumerate(variants):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'board.json'; path.write_text(raw)
                output = io.StringIO()
                with patch.object(ultimate_workboard_gate, 'P', path), \
                     patch.object(ultimate_workboard_gate, '_load_status_report', return_value={
                         'mission_completion_score': 0, 'system_integrity_score': 0,
                         'mission_breakdown': {name: {'earned': 0, 'possible': 100}
                                               for name in ('ch1', 'toonbaazi', 'recovery')}}), \
                     patch.object(ch1_owner_receipt_gate, 'evaluate', side_effect=AssertionError('dependent inspection')) as inspect, \
                     contextlib.redirect_stdout(output):
                    self.assertEqual(ultimate_workboard_gate.main(), 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])
                self.assertNotIn(directory, output.getvalue())
                self.assertEqual(path.read_text(), raw)
                inspect.assert_not_called()

    def test_percentage_rows_cannot_pass_with_changed_denominators(self):
        import copy
        from scripts import ch1_owner_receipt_gate
        board = json.loads(ultimate_workboard_gate.P.read_text())
        rows = {row['name']: row for row in board['score_lines']}
        status = {'mission_completion_score': rows['Overall mission completion']['earned'],
                  'system_integrity_score': rows['Backend integrity']['earned'],
                  'mission_breakdown': {}}
        for key, name in (('ch1', 'CH1 Unfortunately Human readiness'),
                          ('toonbaazi', 'CH2 Toonbaazi mission readiness'),
                          ('recovery', 'Recovery scoped readiness')):
            earned, possible = map(int, rows[name]['weighted_points'].split('/'))
            status['mission_breakdown'][key] = {'earned': earned, 'possible': possible}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'board.json'
            for name in [None, *rows]:
                changed = copy.deepcopy(board)
                if name is not None:
                    next(row for row in changed['score_lines'] if row['name'] == name)['possible'] = 200
                path.write_text(json.dumps(changed))
                before = path.read_bytes(); output = io.StringIO()
                with self.subTest(name=name), patch.object(ultimate_workboard_gate, 'P', path), \
                     patch.object(ultimate_workboard_gate, '_load_status_report', return_value=status), \
                     patch.object(ch1_owner_receipt_gate, 'evaluate', return_value=({}, [])), \
                     contextlib.redirect_stdout(output):
                    result = ultimate_workboard_gate.main()
                    self.assertEqual(result, 0 if name is None else 1)
                    self.assertEqual(json.loads(output.getvalue())['ok'], name is None)
                    self.assertEqual(path.read_bytes(), before)

    def test_incomplete_or_invalid_score_evidence_is_not_current_status(self):
        import copy
        clean = {'mission_completion_score': 35, 'system_integrity_score': 83,
                 'mission_breakdown': {name: {'earned': 1, 'possible': 10}
                                       for name in ('ch1', 'toonbaazi', 'recovery')}}
        variants = [{}, {'mission_breakdown': None}]
        for key in ('mission_completion_score', 'system_integrity_score'):
            for value in (True, -1, 101, '35', None):
                doc = copy.deepcopy(clean); doc[key] = value; variants.append(doc)
        for value in (None, [], {}, {'earned': 1, 'possible': 0},
                      {'earned': True, 'possible': 10}, {'earned': 11, 'possible': 10}):
            doc = copy.deepcopy(clean); doc['mission_breakdown']['ch1'] = value; variants.append(doc)
        for index, doc in enumerate(variants):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as temp:
                root = Path(temp); (root / 'reports').mkdir()
                path = root / 'reports/ultimate-status.json'; path.write_text(json.dumps(doc))
                before = path.read_bytes(); output = io.StringIO()
                with patch.object(ultimate_workboard_gate, 'ROOT', root), contextlib.redirect_stdout(output):
                    self.assertIsNone(ultimate_workboard_gate._load_status_report())
                    self.assertEqual(ultimate_workboard_gate.main(), 1)
                self.assertFalse(json.loads(output.getvalue())['ok'])
                self.assertEqual(path.read_bytes(), before)

    def test_valid_score_read_preserves_extensions_and_does_not_regenerate(self):
        doc = {'mission_completion_score': 0, 'system_integrity_score': 100,
               'mission_breakdown': {name: {'earned': 0, 'possible': 10}
                                     for name in ('ch1', 'toonbaazi', 'recovery')},
               'extension': {'text': 'नमस्ते', 'nullable': None, 'enabled': False}}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'reports').mkdir()
            path = root / 'reports/ultimate-status.json'; path.write_text(json.dumps(doc))
            before = path.read_bytes()
            with patch.object(ultimate_workboard_gate, 'ROOT', root):
                self.assertEqual(ultimate_workboard_gate._load_status_report(), doc)
            self.assertEqual(path.read_bytes(), before)

    def test_score_evidence_refuses_duplicate_and_nonfinite_json(self):
        doc = {'mission_completion_score': 35, 'system_integrity_score': 83,
               'mission_breakdown': {name: {'earned': 1, 'possible': 10}
                                     for name in ('ch1', 'toonbaazi', 'recovery')}}
        raw = json.dumps(doc)
        variants = [raw.replace('"mission_completion_score": 35',
                               '"mission_completion_score": 100, "mission_completion_score": 35')]
        variants += [raw[:-1] + ', "extension": ' + token + '}'
                     for token in ('NaN', 'Infinity', '-Infinity', '1e9999')]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'reports').mkdir()
            path = root / 'reports/ultimate-status.json'
            for index, value in enumerate(variants):
                path.write_text(value)
                with self.subTest(index=index), patch.object(ultimate_workboard_gate, 'ROOT', root):
                    self.assertIsNone(ultimate_workboard_gate._load_status_report())
                self.assertEqual(path.read_text(), value)

    def test_score_evidence_refuses_hardlinks_and_linked_ancestors(self):
        import os
        doc = {'mission_completion_score': 35, 'system_integrity_score': 83,
               'mission_breakdown': {name: {'earned': 1, 'possible': 10}
                                     for name in ('ch1', 'toonbaazi', 'recovery')}}
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp); root = base / 'real'; (root / 'reports').mkdir(parents=True)
            path = root / 'reports/ultimate-status.json'; path.write_text(json.dumps(doc))
            before = path.read_bytes()
            os.link(path, base / 'hardlink.json')
            with patch.object(ultimate_workboard_gate, 'ROOT', root):
                self.assertIsNone(ultimate_workboard_gate._load_status_report())
            (base / 'hardlink.json').unlink()
            alias = base / 'alias'; alias.symlink_to(root, target_is_directory=True)
            with patch.object(ultimate_workboard_gate, 'ROOT', alias):
                self.assertIsNone(ultimate_workboard_gate._load_status_report())
            self.assertEqual(path.read_bytes(), before)

    def test_score_evidence_growth_is_bounded_before_json_admission(self):
        import os
        from scripts import v1_release_evidence as evidence
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'reports').mkdir()
            path = root / 'reports/ultimate-status.json'; path.write_bytes(b'{}')
            real_fdopen = os.fdopen
            counts = []
            class GrowingReader:
                def __init__(self, stream): self.stream = stream
                def __enter__(self): return self
                def __exit__(self, *args): return self.stream.__exit__(*args)
                def fileno(self): return self.stream.fileno()
                def read(self, count):
                    counts.append(count)
                    path.write_bytes(b'{}' + b' ' * 100)
                    return self.stream.read(count)
            with patch.object(ultimate_workboard_gate, 'ROOT', root), \
                 patch.object(ultimate_workboard_gate, 'STATUS_MAX_BYTES', 32), \
                 patch.object(evidence.os, 'fdopen', side_effect=lambda *a, **kw: GrowingReader(real_fdopen(*a, **kw))), \
                 patch.object(ultimate_workboard_gate, '_object') as parse:
                self.assertIsNone(ultimate_workboard_gate._load_status_report())
                parse.assert_not_called()
            self.assertEqual(counts, [33])
            self.assertEqual(path.stat().st_size, 102)

    def test_malformed_or_symlink_status_fails_closed(self):
        for mode in ("malformed", "symlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                report_dir = root / "reports"
                report_dir.mkdir()
                status = report_dir / "ultimate-status.json"
                if mode == "malformed":
                    status.write_text("{invalid", encoding="utf-8")
                else:
                    target = report_dir / "target.json"
                    target.write_text("{}", encoding="utf-8")
                    try:
                        status.symlink_to(target)
                    except (OSError, NotImplementedError):
                        self.skipTest("symlinks unavailable on this platform")
                output = io.StringIO()
                with patch.object(ultimate_workboard_gate, "ROOT", root), \
                        patch.object(ultimate_workboard_gate, "P", root / "config/ultimate-master-workboard.json"), \
                        contextlib.redirect_stdout(output):
                    result = ultimate_workboard_gate.main()
                self.assertEqual(result, 1)
                self.assertFalse(json.loads(output.getvalue())["ok"])


if __name__ == "__main__":
    unittest.main()
