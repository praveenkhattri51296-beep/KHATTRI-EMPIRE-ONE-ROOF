import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import ledger
import schedule_pipeline as p

class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.video = self.path / 'video.mp4'; self.video.write_bytes(b'fake video')
        self.db = ledger.connect(self.path / 'persistent-test.sqlite')
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.slot = (self.now + timedelta(hours=1)).isoformat()
        self.env = {'EXPECTED_CHANNEL_ID': 'UC-test'}
        self.upload = Mock(return_value='video-id-test')
        self.verify = Mock(return_value=True)
    def tearDown(self):
        self.db.close(); self.temp.cleanup()
    def run_job(self, **overrides):
        args = dict(db=self.db, video_path=self.video, topic_key='The topic', publish_at=self.slot,
                    env=self.env, upload=self.upload, verify=self.verify, probe=lambda e: 'MATCH', now=self.now)
        args.update(overrides)
        return p.run_one(**args)
    def test_scheduled_and_duplicate_blocked(self):
        res = self.run_job()
        self.assertEqual(res['status'], 'scheduled')
        self.assertEqual(ledger.current(self.db, res['ledger_id']), ('scheduled', 'video-id-test'))
        with self.assertRaises(ledger.DuplicateOrBlocked): self.run_job()
        self.assertEqual(self.upload.call_count, 1)
    def test_wrong_channel_never_uploads(self):
        with self.assertRaises(p.Blocked): self.run_job(probe=lambda _: 'WRONG_CHANNEL')
        self.upload.assert_not_called()
        self.assertEqual(self.db.execute('SELECT count(*) FROM uploads').fetchone()[0], 0)
    def test_ambiguous_upload_never_retries(self):
        self.upload.side_effect = TimeoutError('may have reached server')
        with self.assertRaises(p.Blocked): self.run_job()
        self.assertEqual(self.db.execute('SELECT status FROM uploads').fetchone()[0], 'unknown')
        with self.assertRaises(ledger.DuplicateOrBlocked): self.run_job()
        self.assertEqual(self.upload.call_count, 1)
    def test_failed_verification_is_unknown(self):
        self.verify.return_value = False
        with self.assertRaises(p.Blocked): self.run_job()
        self.assertEqual(self.db.execute('SELECT status FROM uploads').fetchone()[0], 'unknown')
    def test_failed_verification_preserves_known_video_id_and_blocks_retry(self):
        self.verify.side_effect = TimeoutError('test readback failure')
        with self.assertRaises(p.Blocked): self.run_job()
        self.assertEqual(self.db.execute('SELECT status, video_id FROM uploads').fetchone(), ('unknown', 'video-id-test'))
        with self.assertRaises(ledger.DuplicateOrBlocked): self.run_job()
        self.assertEqual(self.upload.call_count, 1)

    def test_id_save_failure_blocks_without_verification(self):
        from unittest.mock import patch
        with patch.object(ledger, 'record_video_id', side_effect=RuntimeError('uncertain commit')):
            with self.assertRaises(p.Blocked): self.run_job()
        self.verify.assert_not_called()
        self.assertEqual(self.db.execute('SELECT status FROM uploads').fetchone()[0], 'unknown')
        with self.assertRaises(ledger.DuplicateOrBlocked): self.run_job()
        self.assertEqual(self.upload.call_count, 1)

    def test_short_notice_and_naive_dates_blocked(self):
        for slot in ((self.now + timedelta(minutes=5)).isoformat(), '2099-01-01T10:00:00'):
            with self.assertRaises(p.Blocked): self.run_job(publish_at=slot)
        self.upload.assert_not_called()
    def test_live_cli_is_disabled(self): self.assertEqual(p.main(), 2)

if __name__ == '__main__': unittest.main()
