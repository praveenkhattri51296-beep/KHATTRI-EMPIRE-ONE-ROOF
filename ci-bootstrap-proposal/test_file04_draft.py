"""Test the File 04 reconciliation draft in a fixture, never against Drive.

The draft preserves the complete historical body under a priority notice. The
full source digest is checked before invoking patch: unified-diff context alone
is insufficient to detect changes elsewhere in a file. This does not fetch
live data, authorize a write, or replace a provider-enforced revision/ETag
precondition and owner review for any later Drive update.
"""
from __future__ import annotations

import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_SHA256 = 'aa0fd0cee74d02072e15bf9bbbbe72410b0c1118033a14b45eeda1d8093b23bd'
PATCH_SHA256 = '2fbd8a7c69e71fd2ff0355d7823228455d713b589eb4e6ac9aeb283ae88a2ae9'
PATCH = ROOT / 'ci-bootstrap-proposal/FILE04-RECONCILIATION-NOT-APPLIED.patch'
MARKER = b'CURRENT OWNER CORRECTIONS'


def fixture_candidate(source: bytes, diff: bytes) -> bytes:
    if (len(source) != 22072 or hashlib.sha256(source).hexdigest() != SNAPSHOT_SHA256
            or MARKER in source):
        raise ValueError('The complete File 04 basis changed; re-read and re-review')
    if hashlib.sha256(diff).hexdigest() != PATCH_SHA256:
        raise ValueError('The draft patch changed; stop and re-review')
    with tempfile.TemporaryDirectory(prefix='file04-draft-test-') as temp:
        path = Path(temp) / '04-live-v345.txt'
        path.write_bytes(source)
        result = subprocess.run(['patch', '--batch', '--forward', '-s', '-p1', '-d', temp],
                                input=diff, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=20, check=False)
        if result.returncode:
            raise ValueError('Draft does not apply to the verified fixture')
        candidate = path.read_bytes()
    if not candidate.endswith(source) or candidate.count(MARKER) != 1:
        raise ValueError('Original historical bytes were not preserved')
    return candidate


class File04DraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        agents = (ROOT / 'AGENTS.md').read_bytes()
        cls.assert_pair = agents == (ROOT / 'CLAUDE.md').read_bytes()
        chunks = agents.split(b'```text\n')
        if len(chunks) != 3:
            raise ValueError('Instruction snapshot layout changed')
        cls.source = chunks[1].split(b'\n```\n', 1)[0]
        cls.diff = PATCH.read_bytes()

    def test_instruction_sources_match(self):
        self.assertTrue(self.assert_pair)

    def test_synthetic_application_preserves_full_body(self):
        candidate = fixture_candidate(self.source, self.diff)
        self.assertTrue(candidate.endswith(self.source))
        self.assertEqual(hashlib.sha256(candidate[-22072:]).hexdigest(), SNAPSHOT_SHA256)
        self.assertEqual(candidate.count(MARKER), 1)

    def test_changed_source_is_rejected_even_with_matching_patch_context(self):
        changed = bytearray(self.source)
        changed[-1] ^= 1
        self.assertEqual(len(changed), len(self.source))
        with self.assertRaisesRegex(ValueError, 'basis changed'):
            fixture_candidate(bytes(changed), self.diff)

    def test_changed_patch_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'patch changed'):
            fixture_candidate(self.source, self.diff + b' ')

    def test_notice_records_the_current_owner_safeguards(self):
        text = fixture_candidate(self.source, self.diff)[:-len(self.source)].decode('utf-8')
        for phrase in ('All CH1 work, current and future, is English-only',
                       'No CH1 dubbing', 'do not put A\'s voice over B or C',
                       'all 26 original panel labels', 'pending or unverified rows',
                       'Do not start podcast or lookbook projects',
                       'Never merge a PR with failed or skipped required checks',
                       'The owner reports CH1 human verification',
                       'a duplicate name or age alone never authorizes deletion',
                       'Continuous 24/7 cleaning is an objective, not a claim',
                       'Never disclose secret values or recovery passphrases',
                       'UNVERIFIED REFERENCE, NOT A LIVE EXECUTION QUEUE'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
