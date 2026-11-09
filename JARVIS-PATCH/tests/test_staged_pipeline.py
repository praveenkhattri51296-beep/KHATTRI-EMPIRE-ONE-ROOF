import hashlib
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import ledger, staged_pipeline, schedule_pipeline, dropbox_media
from test_dropbox_media import Response, BYTES, REV, SHA
from test_youtube_adapter import FakeGoogle
import youtube_adapter

@unittest.skipUnless(sys.platform.startswith('linux'), 'sealed media pipeline requires Linux')
class TestStagedPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.stage=self.root/'stage';self.stage.mkdir();self.db=ledger.connect(self.root/'ledger.sqlite')
        self.now=datetime(2030,1,1,tzinfo=timezone.utc); self.google=FakeGoogle(self.now)
        self.adapter=youtube_adapter.YouTubeAdapter('dummy','UC-right',self.google,now=lambda:self.now)
        self.opener=Mock(side_effect=lambda req,timeout:Response())
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def run_pipeline(self, **changes):
        args=dict(db=self.db,ledger_backend=ledger,dropbox_token='fake',revision=REV,
                  expected_sha256=SHA,expected_size=len(BYTES),staging_dir=self.stage, max_snapshot_bytes=1024*1024,
                  topic_key='topic',publish_at=self.google.slot,env={'EXPECTED_CHANNEL_ID':'UC-right'},
                  adapter=self.adapter,title='Approved',description='Test',made_for_kids=False,
                  synthetic_media=False,probe=lambda env:'MATCH',opener=self.opener,now=self.now)
        args.update(changes);return staged_pipeline.run_one(**args)
    def test_success_cleans_only_staged_file_and_blocks_duplicate(self):
        keep=self.stage/'keep';keep.write_text('keep')
        result=self.run_pipeline();self.assertEqual(result['status'],'scheduled')
        self.assertEqual([p.name for p in self.stage.iterdir()],['keep'])
        with self.assertRaises(ledger.DuplicateOrBlocked):self.run_pipeline()
        self.assertEqual(sum(req.method=='POST' for req in self.google.requests),1)
    def test_wrong_token_does_not_download(self):
        with self.assertRaises(schedule_pipeline.Blocked):self.run_pipeline(probe=lambda env:'INVALID_CLIENT')
        self.opener.assert_not_called()
    def test_wrong_hash_never_claims_or_uploads(self):
        with self.assertRaises(dropbox_media.MediaError):self.run_pipeline(expected_sha256='0'*64)
        self.assertEqual(self.db.execute('select count(*) from uploads').fetchone()[0],0)
        self.assertEqual(self.google.requests,[])
    def test_size_limit_blocks_before_download(self):
        with self.assertRaises(schedule_pipeline.Blocked): self.run_pipeline(max_snapshot_bytes=1)
        self.opener.assert_not_called()
        self.assertEqual(self.google.requests, [])

    def test_upload_reads_sealed_copy_after_staged_source_mutation(self):
        from unittest.mock import patch
        def inspect(**kwargs):
            original = next(self.stage.glob('approved-media-*'))
            original.write_bytes(b'changed')
            self.assertEqual(Path(kwargs['video_path']).read_bytes(), BYTES)
            return {'status': 'test-only'}
        with patch.object(schedule_pipeline, 'run_with_youtube_adapter', side_effect=inspect):
            self.assertEqual(self.run_pipeline()['status'], 'test-only')
        self.assertEqual(list(self.stage.iterdir()), [])

    def test_timeout_holds_and_cleans_staging(self):
        self.google.fail_put=True
        with self.assertRaises(schedule_pipeline.Blocked):self.run_pipeline()
        self.assertEqual(list(self.stage.iterdir()),[])
        self.assertEqual(self.db.execute('select status from uploads').fetchone()[0],'unknown')

if __name__=='__main__':unittest.main()
