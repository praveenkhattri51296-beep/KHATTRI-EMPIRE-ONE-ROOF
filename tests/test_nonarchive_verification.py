import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.nonarchive_verification import read_bounded, verify_outputs

ROOT = Path(__file__).resolve().parents[1]
EP = Path('toonbaazi/production/episodes/tb-s01e01')
SCRIPTS = ['build_dialogue_timing.py', 'build_scratch_subtitles.py', 'nonarchive_verification.py']
FILES = ['animatic-plan-v1.json', 'dialogue-cues-v1.json', 'dialogue-timing-v1.json', 'subtitles-hinglish-scratch-v1.srt', 'subtitles-hinglish-scratch-v1.json']


class NonarchiveVerificationTests(unittest.TestCase):
    def test_reproduces_without_writes_and_blocks_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'scripts').mkdir(); (root / EP).mkdir(parents=True)
            for name in SCRIPTS: shutil.copyfile(ROOT / 'scripts' / name, root / 'scripts' / name)
            for name in FILES: shutil.copyfile(ROOT / EP / name, root / EP / name)
            def run(name):
                return subprocess.run(['python3', str(root / 'scripts' / name)], cwd=root, capture_output=True, env={**os.environ, 'PYTHONDONTWRITEBYTECODE':'1'})
            original = {name: (root / EP / name).read_bytes() for name in FILES}
            self.assertEqual(run(SCRIPTS[0]).returncode, 0)
            self.assertEqual(run(SCRIPTS[1]).returncode, 0)
            self.assertEqual(original, {name: (root / EP / name).read_bytes() for name in FILES})
            output = root / EP / FILES[-1]; output.write_text('owner evidence')
            self.assertNotEqual(run(SCRIPTS[1]).returncode, 0)
            self.assertEqual(output.read_text(), 'owner evidence')
            self.assertEqual((root / EP / FILES[-2]).read_bytes(), original[FILES[-2]])
            timing = root / EP / FILES[2]; timing.write_text('owner timing')
            self.assertNotEqual(run(SCRIPTS[0]).returncode, 0)
            self.assertEqual(timing.read_text(), 'owner timing')

    def test_limits_symlinks_and_multiple_outputs_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); first = root / 'first'; second = root / 'second'
            first.write_bytes(b'one'); second.write_bytes(b'two')
            verify_outputs({first:b'one', second:b'two'})
            with self.assertRaises(ValueError): verify_outputs({first:b'bad', second:b'two'})
            self.assertEqual(first.read_bytes(), b'one'); self.assertEqual(second.read_bytes(), b'two')
            with self.assertRaises(ValueError): read_bounded(first, 2)
            link = root / 'link'; link.symlink_to(first)
            with self.assertRaises(ValueError): read_bounded(link)
            with self.assertRaises(ValueError): verify_outputs({link:b'one'})
            with self.assertRaises(ValueError): verify_outputs({})
            with self.assertRaises(ValueError): verify_outputs({first:b'x' * 2_000_001})

    def test_structural_input_limits_block_before_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root / 'scripts').mkdir(); (root / EP).mkdir(parents=True)
            for name in SCRIPTS: shutil.copyfile(ROOT / 'scripts' / name, root / 'scripts' / name)
            timing = root / EP / 'dialogue-timing-v1.json'
            timing.write_text(json.dumps({'cues': [{'dialogue': 'x' * 4001}]}))
            result = subprocess.run(['python3', str(root / 'scripts/build_scratch_subtitles.py')], cwd=root, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / EP / 'subtitles-hinglish-scratch-v1.srt').exists())


if __name__ == '__main__': unittest.main()
