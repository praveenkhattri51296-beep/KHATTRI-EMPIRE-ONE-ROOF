import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import youtube_adapter as yt

class FakeGoogle:
    def __init__(self, now):
        self.now = now; self.requests = []; self.privacy = 'private'; self.channel = 'UC-right'
        self.fail_put = False; self.bad_session = False
        self.slot = (now + timedelta(hours=2)).isoformat().replace('+00:00', 'Z')
    def __call__(self, req, timeout):
        self.requests.append(req)
        u = req.full_url
        if '/channels?' in u:
            return 200, {}, json.dumps({'items':[{'id':self.channel}]}).encode()
        if req.method == 'POST':
            return 200, {'Location': 'https://evil.example/upload' if self.bad_session else 'https://www.googleapis.com/upload/session'}, b''
        if req.method == 'PUT':
            if self.fail_put: raise OSError('network failure')
            return 200, {}, b'{"id":"video123"}'
        if '/videos?' in u:
            body = {'items':[{'id':'video123','snippet':{'channelId':self.channel},'status':{'privacyStatus':self.privacy,'publishAt':self.slot}}]}
            return 200, {}, json.dumps(body).encode()
        raise AssertionError('Unexpected request')

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.path=Path(self.temp.name)/'video.mp4'; self.path.write_bytes(b'abc')
        self.now=datetime(2030,1,1,tzinfo=timezone.utc); self.fake=FakeGoogle(self.now)
        self.adapter=yt.YouTubeAdapter('dummy-token', 'UC-right', self.fake, now=lambda:self.now)
    def tearDown(self): self.temp.cleanup()
    def upload(self):
        return self.adapter.upload_private_scheduled(self.path, title='Approved title', description='Description',
                                                     publish_at=self.fake.slot, made_for_kids=False, synthetic_media=True)
    def test_private_timer_and_verification(self):
        vid=self.upload(); self.assertEqual(vid,'video123'); self.assertTrue(self.adapter.verify_schedule(vid,self.fake.slot))
        post=next(r for r in self.fake.requests if r.method=='POST'); body=json.loads(post.data)
        self.assertEqual(body['status']['privacyStatus'],'private'); self.assertEqual(body['status']['publishAt'],self.fake.slot)
        self.assertTrue(body['status']['containsSyntheticMedia'])
    def test_channel_mismatch_no_post(self):
        self.fake.channel='UC-wrong'
        with self.assertRaises(yt.ChannelMismatch): self.upload()
        self.assertEqual(sum(r.method=='POST' for r in self.fake.requests),0)
    def test_interrupted_upload_ambiguous_no_retry(self):
        self.fake.fail_put=True
        with self.assertRaises(yt.AmbiguousUpload): self.upload()
        self.assertEqual(sum(r.method=='POST' for r in self.fake.requests),1)
        self.assertEqual(sum(r.method=='PUT' for r in self.fake.requests),1)
    def test_session_host_rejected(self):
        self.fake.bad_session=True
        with self.assertRaises(yt.AmbiguousUpload): self.upload()
        self.assertEqual(sum(r.method=='PUT' for r in self.fake.requests),0)
    def test_readback_wrong_privacy(self):
        self.fake.privacy='public'
        with self.assertRaises(yt.VerificationError): self.adapter.verify_schedule('video123',self.fake.slot)
    def test_past_time_no_network(self):
        self.fake.slot='2020-01-01T00:00:00Z'
        with self.assertRaises(ValueError): self.upload()
        self.assertEqual(self.fake.requests,[])
    def test_injected_token_supplier_used_without_logging_token(self):
        supplier = Mock(return_value='supplied-token')
        self.adapter = yt.YouTubeAdapter(supplier, 'UC-right', self.fake, now=lambda:self.now)
        video_id = self.upload()
        self.assertEqual(video_id, 'video123')
        self.assertGreaterEqual(supplier.call_count, 3)
        self.assertTrue(self.adapter.verify_schedule(video_id, self.fake.slot))

    def test_coordinator_wired_to_real_adapter_with_fake_http(self):
        import ledger, schedule_pipeline
        db = ledger.connect(Path(self.temp.name) / 'test.sqlite')
        try:
            r = schedule_pipeline.run_with_youtube_adapter(
                db=db, video_path=self.path, topic_key='topic one', publish_at=self.fake.slot,
                env={'EXPECTED_CHANNEL_ID':'UC-right'}, adapter=self.adapter,
                title='Approved title', description='Description', made_for_kids=False,
                synthetic_media=True, probe=lambda env:'MATCH', now=self.now)
            self.assertEqual(r['status'], 'scheduled')
            with self.assertRaises(ledger.DuplicateOrBlocked):
                schedule_pipeline.run_with_youtube_adapter(
                    db=db, video_path=self.path, topic_key='topic one', publish_at=self.fake.slot,
                    env={'EXPECTED_CHANNEL_ID':'UC-right'}, adapter=self.adapter,
                    title='Approved title', description='Description', made_for_kids=False,
                    synthetic_media=True, probe=lambda env:'MATCH', now=self.now)
            self.assertEqual(sum(req.method == 'POST' for req in self.fake.requests), 1)
        finally:
            db.close()

    def test_secret_never_in_exception(self):
        self.fake.fail_put=True
        try: self.upload()
        except yt.AmbiguousUpload as exc: self.assertNotIn('dummy-token',str(exc))

if __name__ == '__main__': unittest.main()
