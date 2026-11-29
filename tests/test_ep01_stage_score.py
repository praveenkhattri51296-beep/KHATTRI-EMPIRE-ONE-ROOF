import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class EP01StageScoreTests(unittest.TestCase):
    def test_candidate_pointer_cannot_redirect_score_verifier_content_reads(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        inputs = {path: gate.load(path) for path in (gate.SCORE, gate.PIPELINE, gate.EVALUATION)}
        for candidate in ('/outside/fixture.md', '../fixture.md',
                          'toonbaazi/characters.json', '', None, ['fixture.md']):
            score = copy.deepcopy(inputs[gate.SCORE]); score['candidate_path'] = candidate
            with self.subTest(candidate=candidate), \
                 patch.object(gate, 'load', side_effect=lambda p: score if p == gate.SCORE else inputs[p]), \
                 patch.object(Path, 'is_file', return_value=True), \
                 patch.object(Path, 'read_bytes', side_effect=AssertionError('unreviewed candidate read')) as reader:
                result = gate.verify()
                self.assertFalse(result['ok'])
                self.assertIsNone(result['candidate_sha256'])
                self.assertIs(result['release_ready'], False)
                reader.assert_not_called()

    def test_missing_required_receipt_cannot_hide_behind_matching_null_stage_score(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        inputs = {path: gate.load(path) for path in (gate.SCORE, gate.PIPELINE, gate.EVALUATION)}
        expected = (('reference_intake_100', 'owner_direction_and_reference_intake', 0),
                    ('idea_treatment_100', 'idea_tournament', 0),
                    ('script_100', 'script_and_dialogue', 0),
                    ('dialogue_comedy_language_100', 'script_and_dialogue', 1),
                    ('khattri_dignity_and_aura_100', 'script_and_dialogue', 2))
        for card, stage, index in expected:
            for remove_definition in (False, True):
                score = copy.deepcopy(inputs[gate.SCORE]); evaluation = copy.deepcopy(inputs[gate.EVALUATION])
                score['scorecards'] = [row for row in score['scorecards'] if row['scorecard_id'] != card]
                next(row for row in score['pipeline_stages'] if row['id'] == stage)['reported_scores'][index] = None
                if remove_definition:
                    evaluation['separate_scorecards'] = [row for row in evaluation['separate_scorecards'] if row['id'] != card]
                with self.subTest(card=card, remove_definition=remove_definition), patch.object(
                        gate, 'load', side_effect=lambda p: score if p == gate.SCORE else evaluation if p == gate.EVALUATION else inputs[p]):
                    result = gate.verify()
                    self.assertFalse(result['ok'])
                    self.assertIs(result['release_ready'], False)

    def test_stage_number_and_stage_scores_require_exact_integers(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        original_load = gate.load; original = original_load(gate.SCORE)
        variants = []
        score = copy.deepcopy(original); score['current_stage'] = 3.0; variants.append(score)
        for index, row in enumerate(original['pipeline_stages']):
            for position, value in enumerate(row.get('reported_scores', [])):
                score = copy.deepcopy(original)
                score['pipeline_stages'][index]['reported_scores'][position] = float(value)
                variants.append(score)
        for index, score in enumerate(variants):
            with self.subTest(index=index), patch.object(gate, 'load', side_effect=lambda p: score if p == gate.SCORE else original_load(p)):
                self.assertFalse(gate.verify()['ok'])

    def test_evidence_paths_reject_unsafe_or_ambiguous_references_before_probe(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        original_load = gate.load; original = original_load(gate.SCORE)
        for paths in ('README.md', ['/etc/hosts'], ['../fixture.md'], ['C:\\fixture.md'],
                      ['docs/../README.md'], [''], [None], ['README.md', 'README.md']):
            score = copy.deepcopy(original); score['scorecards'][0]['evidence_paths'] = paths
            with self.subTest(paths=paths), patch.object(gate, 'load', side_effect=lambda p: score if p == gate.SCORE else original_load(p)), patch.object(Path, 'is_file', return_value=True):
                self.assertFalse(gate.verify()['ok'])

    def test_duplicate_score_or_stage_identities_cannot_verify(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        original_load = gate.load
        inputs = {path: original_load(path) for path in (gate.SCORE, gate.PIPELINE, gate.EVALUATION)}
        cases = [(gate.SCORE, 'scorecards', index) for index in range(len(inputs[gate.SCORE]['scorecards']))]
        cases += [(gate.SCORE, 'pipeline_stages', 0), (gate.PIPELINE, 'stages', 0),
                  (gate.EVALUATION, 'separate_scorecards', 0)]
        for path, field, index in cases:
            with self.subTest(source=path.name, field=field, index=index):
                changed = copy.deepcopy(inputs[path])
                changed[field].append(copy.deepcopy(changed[field][index]))
                with patch.object(gate, 'load', side_effect=lambda p: changed if p == path else original_load(p)):
                    result = gate.verify()
                self.assertFalse(result['ok'])
                self.assertTrue(any('ambiguous' in item for item in result['failures']))
                self.assertIs(result['release_ready'], False)
                self.assertEqual(result['current_stage'], 3)

    def test_malformed_identity_collections_fail_closed_without_traceback(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        original_load = gate.load
        for path, field in ((gate.SCORE, 'scorecards'), (gate.SCORE, 'pipeline_stages'),
                            (gate.PIPELINE, 'stages'), (gate.EVALUATION, 'separate_scorecards')):
            original = original_load(path)
            for invalid in (None, {}, [], [None], [{'id': [], 'scorecard_id': []}]):
                with self.subTest(source=path.name, field=field, invalid=invalid):
                    changed = copy.deepcopy(original); changed[field] = invalid
                    with patch.object(gate, 'load', side_effect=lambda p: changed if p == path else original_load(p)):
                        result = gate.verify()
                    self.assertFalse(result['ok'])
                    self.assertTrue(any('ambiguous' in item for item in result['failures']))
                    self.assertIs(result['release_ready'], False)

    def test_existing_rubric_dimensions_and_integer_score_bounds_are_enforced(self):
        import copy
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        original_load = gate.load
        original = original_load(gate.SCORE)
        for change in ('compensated-overflow', 'renamed-dimension', 'float-dimension',
                       'float-raw', 'float-cap', 'float-reported'):
            with self.subTest(change=change):
                score = copy.deepcopy(original)
                card = next(row for row in score['scorecards'] if row['scorecard_id'] == 'script_100')
                if change == 'compensated-overflow':
                    card['dimensions']['hook'] += 1
                    card['dimensions']['character_agency'] -= 1
                if change == 'renamed-dimension':
                    card['dimensions']['undefined_rubric_dimension'] = card['dimensions'].pop('hook')
                if change == 'float-dimension': card['dimensions']['hook'] = float(card['dimensions']['hook'])
                if change == 'float-raw': card['raw_score'] = float(card['raw_score'])
                if change == 'float-cap': card['evidence_cap'] = float(card['evidence_cap'])
                if change == 'float-reported': card['reported_score'] = float(card['reported_score'])
                with patch.object(gate, 'load', side_effect=lambda p: score if p == gate.SCORE else original_load(p)):
                    result = gate.verify()
                self.assertFalse(result['ok'])
                self.assertTrue(any('score bounds' in item or 'rubric dimensions' in item for item in result['failures']))
                self.assertIs(result['release_ready'], False)

    def test_score_input_reader_rejects_linked_ambiguous_and_nonfinite_files(self):
        import os
        import tempfile
        from scripts import ep01_stage_score as gate
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'score.json'
            for raw in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e9999}', b'[]'):
                with self.subTest(raw=raw):
                    source.write_bytes(raw)
                    with self.assertRaises(ValueError): gate.load(source)
                    self.assertEqual(source.read_bytes(), raw)
            source.write_bytes(b'{"x":1}')
            shared = root / 'shared.json'; os.link(source, shared)
            with self.assertRaises(ValueError): gate.load(shared)
            alias = root / 'alias'; alias.symlink_to(root, target_is_directory=True)
            with self.assertRaises(ValueError): gate.load(alias / 'score.json')

    def test_cli_reports_fixed_failure_without_leaking_input_errors(self):
        import contextlib
        import io
        from unittest.mock import patch
        from scripts import ep01_stage_score as gate
        errors = (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError)
        for kind in errors:
            with self.subTest(kind=kind.__name__), patch('sys.argv', ['score', '--verify']), \
                 patch.object(gate, 'verify', side_effect=kind('private-fixture-marker')), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(gate.main(), 1)
                report = json.loads(output.getvalue())
                self.assertIs(report['ok'], False)
                self.assertIs(report['release_ready'], False)
                self.assertTrue(report['failures'])
                self.assertNotIn('private-fixture-marker', output.getvalue())
        with patch('sys.argv', ['score', '--verify']), \
             patch.object(gate, 'verify', side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            gate.main()

    def test_exact_candidate_scores_verify_and_stop_at_real_blocker(self):
        result = subprocess.run(
            ["python3", str(ROOT / "scripts/ep01_stage_score.py"), "--verify"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["page_scores"]["script_100"], 84)
        self.assertEqual(report["page_scores"]["dialogue_comedy_language_100"], 84)
        self.assertEqual(report["page_scores"]["khattri_dignity_and_aura_100"], 84)
        self.assertEqual(report["current_stage"], 3)
        self.assertTrue(report["current_stage_status"].startswith("BLOCKED_"))
        self.assertFalse(report["release_ready"])


if __name__ == "__main__":
    unittest.main()
