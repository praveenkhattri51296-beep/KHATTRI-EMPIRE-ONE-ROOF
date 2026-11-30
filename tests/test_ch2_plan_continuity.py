"""Read-only checks of the selected CH2 plan, plus an isolated rebuild.

The fixture copies only named planning inputs and never runs a builder against
this checkout. A passing plan check is not an animatic, rights clearance,
creative approval, recording, or permission to publish.
"""
from __future__ import annotations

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
EP_REL = Path('toonbaazi/production/episodes/tb-s01e01')
EP = ROOT / EP_REL
SCRIPT_REL = EP_REL / 'ultimate-battle/version-b-event-level.md'
BUILDERS = (
    'build_ep01_active_package.py',
    'build_active_table_read.py',
    'build_animatic_retention_packet.py',
    'build_active_animatic_review.py',
    'build_ep01_rough_timing_player.py',
    'build_rights_intake_board.py',
)
INPUTS = (
    SCRIPT_REL,
    Path('toonbaazi/production/receipt-contract.json'),
    Path('toonbaazi/production/rights-clearance-contract.json'),
    Path('toonbaazi/characters.json'),
    *(Path('scripts') / name for name in BUILDERS),
)
OUTPUTS = (
    *(EP_REL / name for name in (
        'active-selection.json', 'active-scene-board.json',
        'active-dialogue-cues.json', 'active-animatic-plan.json',
        'active-dialogue-timing.json', 'active-subtitles.srt',
        'active-subtitles.json', 'active-animatic-assets.json',
        'active-asset-board.json', 'active-language-pass.json',
        'active-packaging.json', 'active-evidence-readiness.json',
        'active-table-read-packet.json', 'active-animatic-retention-packet.json',
        'rights-evidence-intake-board.json',
    )),
    *(Path('dashboard') / name for name in (
        'table-read.html', 'retention-review.html', 'animatic-review.html',
        'rough-timing-player.html',
    )),
)

# Read-only assertions use these in addition to the rebuild inputs/outputs.
# Keep this explicit so release receipts bind every public planning dependency.
READ_ONLY_SOURCES = (
    EP_REL / 'review-status.json',
    Path('docs/TOONBAAZI-SERIES-CANON.md'),
)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class CH2PlanContinuityTests(unittest.TestCase):
    def test_storyboard_matches_selected_scripts_reveal_order(self):
        script = (ROOT / SCRIPT_REL).read_text(encoding='utf-8')
        selection = load(EP / 'active-selection.json')
        self.assertEqual(selection['active_script_sha256'], sha(ROOT / SCRIPT_REL))
        s02 = script.split('## S02 —', 1)[1].split('## S03 —', 1)[0]
        s03 = script.split('## S03 —', 1)[1].split('## S04 —', 1)[0]
        self.assertNotIn('chit', s02.lower())
        self.assertIn('damp exam-prep chit', s03.lower())
        plan = load(EP / 'active-animatic-plan.json')
        shots = {shot['id']: shot for shot in plan['shots']}
        self.assertNotIn('chit', shots['S02-C']['intent'].lower())
        self.assertIn('chit reveal', shots['S03-C']['intent'].lower())
        self.assertIn('chit payoff', shots['S14-C']['intent'].lower())
        self.assertTrue(all(value is False for value in plan['boundaries'].values()))

    def test_counts_are_planning_not_completion(self):
        cues = load(EP / 'active-dialogue-cues.json')
        subs = load(EP / 'active-subtitles.json')
        board = load(EP / 'active-asset-board.json')
        review = load(ROOT / READ_ONLY_SOURCES[0])
        self.assertEqual((cues['cue_count'], len(cues['cues'])), (47, 47))
        self.assertEqual((subs['event_count'], len(subs['events'])), (49, 49))
        self.assertEqual(len(board['assets']), 63)
        self.assertEqual(cues['status'], 'recording_not_started')
        self.assertEqual(subs['status'], 'scratch_subtitles_not_human_reviewed')
        self.assertTrue(all(item['creation_state'] == 'not_created' and
                            item['rights_state'] == 'unverified' for item in board['assets']))
        self.assertIs(review['release_ready'], False)
        canon = (ROOT / READ_ONLY_SOURCES[1]).read_text(encoding='utf-8')
        self.assertIn('47 cues, 49 scratch subtitle events and 63 uncreated asset requirements', canon)

    def test_explicit_source_hash_links_match(self):
        links = (
            ('active-dialogue-timing.json', 'source_plan_sha256', 'active-animatic-plan.json'),
            ('active-animatic-assets.json', 'source_plan_sha256', 'active-animatic-plan.json'),
            ('active-asset-board.json', 'source_manifest_sha256', 'active-animatic-assets.json'),
            ('active-subtitles.json', 'source_timing_sha256', 'active-dialogue-timing.json'),
            ('active-animatic-retention-packet.json', 'plan_sha256', 'active-animatic-plan.json'),
            ('rights-evidence-intake-board.json', 'source_asset_board_sha256', 'active-asset-board.json'),
        )
        for output, field, source in links:
            with self.subTest(output=output):
                self.assertEqual(load(EP / output)[field], sha(EP / source))
        ready = load(EP / 'active-evidence-readiness.json')
        allowed = {str(path): ROOT / path for path in (*OUTPUTS, SCRIPT_REL,
                   Path('toonbaazi/production/receipt-contract.json'))}
        for name, source in ready['sources'].items():
            with self.subTest(source=name):
                self.assertIn(source['path'], allowed)
                self.assertEqual(source['sha256'], sha(allowed[source['path']]))
        self.assertTrue(all(value is False for value in ready['boundaries'].values()))

    @unittest.skipUnless(os.name == 'posix', 'byte-for-byte rebuild tested on POSIX only')
    def test_allowlisted_rebuild_matches_current_planning_outputs(self):
        with tempfile.TemporaryDirectory(prefix='ch2-plan-fixture-') as directory:
            fixture = Path(directory)
            for relative in INPUTS:
                target = fixture / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / relative, target)
            (fixture / 'dashboard').mkdir()
            env = {'PATH': os.environ.get('PATH', ''), 'PYTHONDONTWRITEBYTECODE': '1',
                   'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
            for name in BUILDERS:
                result = subprocess.run(
                    [sys.executable, str(fixture / 'scripts' / name)], cwd=fixture,
                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    timeout=30, check=False,
                )
                self.assertEqual(result.returncode, 0, f'{name} failed in disposable fixture')
            for relative in OUTPUTS:
                with self.subTest(output=str(relative)):
                    self.assertEqual((fixture / relative).read_bytes(), (ROOT / relative).read_bytes())
            self.assertEqual(sha(fixture / SCRIPT_REL), sha(ROOT / SCRIPT_REL))


if __name__ == '__main__':
    unittest.main()
