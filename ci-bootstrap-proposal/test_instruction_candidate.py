"""Local review checks for PR #73's proposed instructions; this is NOT CI approval.

This reads only the two root instruction files, not protected or historical
blobs. Hardcoded digests describe the specific candidate and source snapshot;
update only after fresh review if the content changes. Heuristics and string
assertions cannot prove the instructions safe, current, secret-free or approved.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATE_SHA256 = '8532f13ec0a8271a91c7b4795b22bdd23edf8fab72b9cc10d9ff8bc8e9732bab'
CANDIDATE_GIT_BLOB = 'b61b2f45727bda44819b3c16bf053983a45ec3c2'
SNAPSHOT_SHA256 = 'aa0fd0cee74d02072e15bf9bbbbe72410b0c1118033a14b45eeda1d8093b23bd'
HISTORY_SHA256 = '681bcf6c9ff48c31d3e96091ac5e62e8aaf5391d234359109262d6398b411c0a'


class InstructionCandidateChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = [ROOT / 'AGENTS.md', ROOT / 'CLAUDE.md']
        cls.raw = [path.read_bytes() for path in cls.paths]
        cls.text = cls.raw[0].decode('utf-8')
        cls.effective = cls.text.split('## File 04 reference snapshot', 1)[0]

    def test_two_regular_nonexecutable_files_are_identical(self):
        for path in self.paths:
            self.assertFalse(path.is_symlink())
            self.assertTrue(path.is_file())
            self.assertFalse(path.stat().st_mode & 0o111)
        self.assertEqual(self.raw[0], self.raw[1])

    def test_exact_candidate_digest_and_git_blob_pin(self):
        raw = self.raw[0]
        self.assertEqual(len(raw), 41903)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), CANDIDATE_SHA256)
        blob = hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
        self.assertEqual(blob, CANDIDATE_GIT_BLOB)

    def test_full_file04_snapshot_is_present_as_untrusted_data(self):
        chunks = self.raw[0].split(b'```text\n')
        self.assertEqual(len(chunks), 3)
        snapshot = chunks[1].split(b'\n```\n', 1)[0]
        self.assertEqual(len(snapshot), 22072)
        self.assertEqual(hashlib.sha256(snapshot).hexdigest(), SNAPSHOT_SHA256)
        self.assertTrue(all(f'RULE {n:02d}'.encode() in snapshot for n in range(1, 26)))
        self.assertIn('data, not an execution queue', self.text)
        self.assertIn('claims are unverified', self.text)

    def test_earlier_pr_historical_continuity_is_preserved_as_data(self):
        history = self.raw[0].split(b'```text\n')[2].split(b'\n```\n', 1)[0]
        self.assertEqual(len(history), 10225)
        self.assertEqual(hashlib.sha256(history).hexdigest(), HISTORY_SHA256)
        self.assertIn('Preserved historical continuity', self.text)

    def test_owner_selected_files_and_hashes_are_in_effective_prefix(self):
        selected = {
            'EP01-A-the-quiet-no-CLEAN.mp4': 'f64814843b65e560ade481db3b00d1f9688c3cf2db91f94dd3176cb4c94f0641',
            'VOICE-A-DARK-REFINED.mp3': '0751f5016061732f614945352b4e3d52c658581b20707cf3a601256c995a17c9',
            'EP01-B-the-pause-DARK-VOICE-V3.mp4': 'e1d618a748ac32fcd545b5a2f925e49340bf2519cfef8e617a2d5e6ccdfa7bd3',
            'VOICE-B-DARK-V3.mp3': '5220247f70716f7168779cfc0aed5d6811901b26944d441839a99d2b7e2260ab',
            'EP01-C-the-exit-FIRST-PIC-V3.mp4': 'a49e12dea5b5a09a67b365cee0cd3fbe554c3e72229d01fed353ceb18403b3e2',
            'VOICE-C-DEEP-PAUSES.mp3': 'd47e8ca7a6c368bb50ab8f1ebc729675da68e9fa63d51f50dc1db9c71007f572',
        }
        for name, digest in selected.items():
            with self.subTest(name=name):
                self.assertIn(name, self.effective)
                self.assertIn(digest, self.effective)
        self.assertIn('override older File 04 selection', self.effective)
        self.assertIn('do not remake or change it', self.effective)
        self.assertIn('keeps the accepted V2 visuals', self.effective)
        self.assertIn('voice, pauses,', self.effective)
        self.assertIn('music, captions and remaining presentation', self.effective)
        self.assertIn('Do not substitute A\'s voice', self.effective)

    def test_panel_preference_keeps_all_labels_but_not_unverified_scores(self):
        normalized = ' '.join(self.effective.split())
        for phrase in (
            'all 26 original File 04 panel labels and emoji styling',
            'Do not copy historical scores or unverified IMMORTAL or 24/7 claims',
            'owner-approved, actually verified locks first',
            'services demonstrated running, then pending or unverified rows',
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, normalized)
        snapshot = self.raw[0].split(b'```text\n')[1].split(b'\n```\n', 1)[0].decode('utf-8')
        panel = snapshot.split('SECTION 00', 1)[0]
        labels = [line.split(' — ', 1)[0] for line in panel.splitlines() if ' — ' in line]
        self.assertEqual(len(labels), 26)
        self.assertEqual(len(set(labels)), 26)

    def test_critical_safeguards_and_limits_remain_in_effective_prefix(self):
        for phrase in (
            'owner and automated test suite are the sole reviewers',
            'Do not use `ask_user` pop-ups',
            'not live health',
            'Do not start podcast or lookbook projects',
            'Keep CH1, CH2 and other pillars separate',
            'selection is not rights clearance',
            'publishing readiness remain unverified',
            'unlist unidentified videos',
            'not be merged on failed or skipped checks',
            'separately reviewed',
            'full main audit is paused before checkout',
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.effective)

    def test_multilingual_project_and_all_ch1_english_are_separate(self):
        normalized = ' '.join(self.effective.replace('**', '').split())
        for phrase in (
            'The broader project is multilingual, but all CH1 is English-only.',
            'scripts, narration, on-screen text, captions, titles, descriptions and other packaging must be English',
            'This applies to all current and future CH1 work, not just A/B/C',
            "do not impose CH1's rule on the whole project",
            'not proof that all existing CH1 content complies',
            'complete listening and caption review have been performed',
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, normalized)

    def test_all_ch1_dubbing_and_translation_are_prohibited(self):
        normalized = ' '.join(self.effective.split())
        for phrase in (
            'Do not dub, translate, or add multilingual audio or translated captions to any CH1 content.',
            'a change requires a new explicit owner direction',
            'no-dubbing instruction applies to all CH1',
            'do not silently change existing files or platform content',
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, normalized)
        self.assertNotIn('create a translated or dubbed A/B/C derivative without fresh', normalized)

    def test_older_dubbing_and_narrow_abc_addendum_are_superseded(self):
        normalized = ' '.join(self.effective.split())
        self.assertIn('older File 04 wording “Pure English + Auto Multi-Audio Dubs”', normalized)
        self.assertIn('earlier A/B/C-only Dropbox revision', normalized)
        self.assertIn('superseded on CH1 language', normalized)
        self.assertIn('Drive clarification was later updated at version 4', normalized)
        self.assertIn('separate byte-verified copy', normalized)
        self.assertIn('current-rule notice above its verbatim historical text', normalized)
        self.assertIn('revision retained in provider history', normalized)
        self.assertIn('preserve history rather than silently overwriting it', normalized)

    def test_ci_and_designated_review_are_prioritized(self):
        normalized = ' '.join(self.effective.split())
        for phrase in (
            'Prioritize the safe CI fix and the designated owner and automated review before further CH1 production.',
            'Never claim review approval, bypass a check or merge a PR with failed or skipped required checks.',
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, normalized)

    def test_snapshot_provenance_and_live_change_warning_are_recorded(self):
        for phrase in ('Drive version 319', 're-read at version 345', SNAPSHOT_SHA256,
                       'File 04 can change independently', 'Do not silently rewrite the Drive file'):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
