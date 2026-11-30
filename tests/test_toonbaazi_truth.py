import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ToonbaaziTruthTests(unittest.TestCase):
    def test_one_source_truth_verifies_in_under_one_second(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/toonbaazi_truth.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertLess(report["elapsed_seconds"], 1.0)
        self.assertEqual(report["source_of_truth"], "repository")
        self.assertEqual(report["series_blueprint"], "Series Canon")
        self.assertEqual(report["active_script"], "Selected Version B")
        self.assertIsNone(report["active_revision_score"])
        self.assertEqual(report["active_revision_page_score"], 84)
        self.assertFalse(report["proven"])
        self.assertFalse(report["release_ready"])
        self.assertEqual(report["freeze"], "OPEN")

    def test_active_score_summary_matches_existing_exact_candidate_receipt(self):
        truth = json.loads((ROOT / 'toonbaazi/truth.json').read_bytes())
        receipt = json.loads((ROOT / 'toonbaazi/production/episodes/tb-s01e01/ep01-exact-page-score.json').read_bytes())
        card = next(row for row in receipt['scorecards'] if row['scorecard_id'] == 'script_100')
        summary = next(row for row in truth['scores'] if row['id'] == 'active_script_exact_page_review')
        self.assertEqual(summary['raw_value'], card['raw_score'])
        self.assertEqual(summary['evidence_cap'], card['evidence_cap'])
        self.assertEqual(summary['value'], card['reported_score'])
        self.assertEqual(receipt['candidate_sha256'], json.loads((ROOT / truth['active_episode']['selection_path']).read_bytes())['active_script_sha256'])

    def test_verifier_rejects_stale_missing_duplicate_or_inexact_summary(self):
        import copy
        from unittest.mock import patch
        from scripts import toonbaazi_truth as gate
        original_load = gate.load
        original = original_load(gate.TRUTH)
        for change in ('old-raw', 'cap', 'value', 'float', 'missing', 'duplicate'):
            with self.subTest(change=change):
                truth = copy.deepcopy(original)
                row = next(item for item in truth['scores'] if item['id'] == 'active_script_exact_page_review')
                if change == 'old-raw': row['raw_value'] = 89
                if change == 'cap': row['evidence_cap'] = 100
                if change == 'value': row['value'] = 100
                if change == 'float': row['raw_value'] = 93.0
                if change == 'missing': truth['scores'].remove(row)
                if change == 'duplicate': truth['scores'].append(copy.deepcopy(row))
                with patch.object(gate, 'load', side_effect=lambda path: truth if path == gate.TRUTH else original_load(path)):
                    result = gate.verify()
                self.assertFalse(result['ok'])
                self.assertIn('active page score summary drift', result['failures'])
                self.assertIs(result['proven'], False)
                self.assertIs(result['release_ready'], False)

    def test_external_receipt_counts_require_exact_integers(self):
        import copy
        from unittest.mock import patch
        from scripts import toonbaazi_truth as gate
        original_load = gate.load; original = original_load(gate.TRUTH)
        for field, value in (('verified_external_receipts', False), ('verified_external_receipts', 0.0),
                             ('required_external_receipts', 6.0)):
            truth = copy.deepcopy(original); truth['state'][field] = value
            with self.subTest(field=field, value=value), patch.object(
                    gate, 'load', side_effect=lambda p: truth if p == gate.TRUTH else original_load(p)):
                report = gate.verify()
                self.assertFalse(report['ok'])
                self.assertIs(report['release_ready'], False)

    def test_truth_reader_rejects_ambiguous_nonfinite_and_aliased_inputs(self):
        import os
        import tempfile
        from scripts import toonbaazi_truth as gate
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'fixture.json'
            for raw in (b'{"score":1,"score":100}', b'{"score":NaN}',
                        b'{"score":1e9999}', b'[]'):
                with self.subTest(raw=raw):
                    source.write_bytes(raw)
                    with self.assertRaises(ValueError): gate.load(source)
                    self.assertEqual(source.read_bytes(), raw)
            source.write_bytes(b'{"score":84}')
            self.assertEqual(gate.load(source), {'score': 84})
            shared = root / 'shared.json'; os.link(source, shared)
            alias = root / 'alias.json'; alias.symlink_to(source)
            for path in (shared, alias):
                for reader in (gate.load, gate.sha256):
                    with self.subTest(path=path.name, reader=reader.__name__):
                        with self.assertRaises((OSError, ValueError)): reader(path)
            self.assertEqual(source.read_bytes(), b'{"score":84}')

    def test_truth_cli_returns_sanitized_hold_on_unusable_inputs(self):
        import contextlib
        import io
        from unittest.mock import patch
        from scripts import toonbaazi_truth as gate
        for error in (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
            with self.subTest(error=error.__name__), patch('sys.argv', ['truth', '--verify']), \
                 patch.object(gate, 'verify', side_effect=error('private-fixture-marker')), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                report = json.loads(output.getvalue())
                self.assertIs(report['ok'], False)
                self.assertIs(report['proven'], False)
                self.assertIs(report['release_ready'], False)
                self.assertNotIn('private-fixture-marker', output.getvalue())

    def test_truth_has_one_active_script_and_commands_for_every_score(self):
        truth = json.loads((ROOT / "toonbaazi/truth.json").read_text())
        self.assertTrue((ROOT / truth["active_episode"]["script_path"]).is_file())
        self.assertFalse((ROOT / truth["forbidden_duplicate_active_script"]).exists())
        self.assertTrue(all(row.get("command") for row in truth["scores"]))
        self.assertEqual(truth["active_episode"]["creative_identity"], "Selected Version B")
        self.assertIsNone(truth["active_episode"]["active_revision_quality_score"])


if __name__ == "__main__":
    unittest.main()
