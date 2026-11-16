import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EPISODE = Path('toonbaazi/production/episodes/tb-s01e01')
DATA = ROOT / EPISODE / 'rights-evidence-intake-board.json'


class RightsIntakeBoardTests(unittest.TestCase):
    def test_builder_and_gate_in_disposable_fixture(self):
        # Builders write only to this named disposable fixture, never the checkout.
        inputs = (
            EPISODE / 'active-selection.json',
            EPISODE / 'active-asset-board.json',
            Path('toonbaazi/production/rights-clearance-contract.json'),
            Path('scripts/build_rights_intake_board.py'),
            Path('scripts/rights_intake_board_gate.py'),
        )
        with tempfile.TemporaryDirectory(prefix='ch2-rights-build-') as directory:
            root = Path(directory)
            for relative in inputs:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / relative, target)
            env = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1',
                   'PYTHONUTF8': '1'}
            for name in ('build_rights_intake_board.py', 'rights_intake_board_gate.py'):
                result = subprocess.run(
                    [sys.executable, str(root / 'scripts' / name)], cwd=root, env=env,
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((root / EPISODE / DATA.name).read_bytes(), DATA.read_bytes())

    def test_all_planned_visuals_are_routed_without_fabricated_clearance(self):
        board = json.loads(DATA.read_text(encoding='utf-8'))
        self.assertEqual(board['process_completion_score'], 100)
        self.assertEqual(board['planned_visual_count'], 63)
        self.assertEqual(len(board['planned_visual_assets']), 63)
        self.assertEqual(len(board['categories']), 6)
        self.assertTrue(all('policy_rights' in row['responsible_roles']
                            for row in board['categories']))
        self.assertTrue(all(row['final_asset_sha256'] is None and
                            row['lawful_basis'] is None and row['evidence_reference'] is None
                            for row in board['planned_visual_assets']))
        self.assertIsNone(board['final_clearance_score'])
        self.assertIsNone(board['team_execution_score'])
        self.assertEqual(board['verified_rights_items'], 0)


class RightsCoverageCountTests(unittest.TestCase):
    def test_wrong_but_self_consistent_inventory_count_is_blocked(self):
        # All planning rows are synthetic. Equal row sets must not conceal
        # a wrong count or duplicate source ID.
        with tempfile.TemporaryDirectory(prefix='ch2-rights-fixture-') as directory:
            root = Path(directory)
            episode = root / EPISODE
            episode.mkdir(parents=True)
            (root / 'scripts').mkdir()
            shutil.copyfile(ROOT / 'scripts/rights_intake_board_gate.py',
                            root / 'scripts/rights_intake_board_gate.py')
            contract = root / 'toonbaazi/production/rights-clearance-contract.json'
            categories = ['script', 'visuals', 'voices', 'music', 'sfx', 'thumbnail']
            contract.write_text(json.dumps({'required_categories': categories}), encoding='utf-8')
            contract_hash = hashlib.sha256(contract.read_bytes()).hexdigest()
            (episode / 'active-selection.json').write_text(
                json.dumps({'active_script_sha256': 'a' * 64, 'production_revision': 4}),
                encoding='utf-8',
            )
            cases = (
                ('valid', 63, False, 63, 0),
                ('missing', 62, False, 62, 1),
                ('extra', 64, False, 64, 1),
                ('empty', 0, False, 0, 1),
                ('duplicate source ID', 63, True, 63, 1),
                ('wrong declared count', 63, False, 62, 1),
                ('boolean declared count', 63, False, True, 1),
            )
            for case, count, duplicate, declared, expected_exit in cases:
                with self.subTest(case=case):
                    items = [{'id': f'PROP_SYNTHETIC_{i:03d}'} for i in range(count)]
                    rows = [
                        {
                            'planned_asset_id': item['id'], 'category': 'visuals',
                            'creation_state': 'not_created', 'provenance_state': 'missing',
                            'rights_state': 'unverified',
                            'state': 'PENDING_ASSET_CREATION_AND_PROVENANCE',
                            'final_asset_sha256': None, 'lawful_basis': None,
                            'evidence_reference': None, 'commercial_youtube': None,
                            'intended_territory_covered': None, 'derivative_use_allowed': None,
                        }
                        for item in items
                    ]
                    assets = {'assets': items + ([items[0]] if duplicate else [])}
                    asset_file = episode / 'active-asset-board.json'
                    asset_file.write_text(json.dumps(assets), encoding='utf-8')
                    board = {
                        'candidate_sha256': 'a' * 64, 'production_revision': 4,
                        'source_asset_board_sha256': hashlib.sha256(asset_file.read_bytes()).hexdigest(),
                        'rights_contract_sha256': contract_hash, 'planned_visual_assets': rows,
                        'planned_visual_count': declared,
                        'categories': [
                            {'category': category, 'state': 'PENDING_EXACT_FINAL_ASSET_EVIDENCE',
                             'responsible_roles': ['policy_rights']}
                            for category in categories
                        ],
                        'process_completion_score': 100, 'final_clearance_score': None,
                        'verified_rights_items': 0, 'team_execution_score': None,
                        'boundaries': {'authorizes_publish': False}, 'truth': 'synthetic only',
                    }
                    (episode / 'rights-evidence-intake-board.json').write_text(
                        json.dumps(board), encoding='utf-8',
                    )
                    result = subprocess.run(
                        [sys.executable, str(root / 'scripts/rights_intake_board_gate.py')],
                        cwd=root, env={'PATH': os.environ.get('PATH', ''),
                                       'PYTHONDONTWRITEBYTECODE': '1'},
                        capture_output=True, text=True, timeout=10,
                    )
                    report = json.loads(result.stdout)
                    self.assertEqual(result.returncode, expected_exit)
                    self.assertEqual(report['ok'], expected_exit == 0)
                    if expected_exit:
                        self.assertIn('planned visual rights coverage drift', report['failures'])


if __name__ == '__main__':
    unittest.main()
