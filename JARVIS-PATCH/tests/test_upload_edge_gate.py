"""Offline-only regression checks for uncertain resumable uploads."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import youtube_adapter as yt

class UploadEdgeGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'fixture.mp4'
        self.path.write_bytes(b'x' * (yt.CHUNK + 1))
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.slot = (self.now + timedelta(hours=2)).isoformat()
        self.requests = []

    def adapter(self, put_response):
        def transport(req, timeout):
            self.requests.append(req.method)
            if '/channels?' in req.full_url:
                return 200, {}, json.dumps({'items': [{'id': 'UC-test'}]}).encode()
            if req.method == 'POST':
                return 200, {'Location': 'https://www.googleapis.com/upload/session'}, b''
            if req.method == 'PUT':
                return put_response
            raise AssertionError('unexpected request')
        return yt.YouTubeAdapter('dummy', 'UC-test', transport, now=lambda: self.now)

    def run_upload(self, adapter, slot=None):
        return adapter.upload_private_scheduled(self.path, title='test', description='',
            publish_at=slot or self.slot, made_for_kids=False, synthetic_media=False)

    def test_early_success_holds_without_another_chunk(self):
        with self.assertRaises(yt.AmbiguousUpload):
            self.run_upload(self.adapter((200, {}, b'{"id":"test"}')))
        self.assertEqual(self.requests.count('PUT'), 1)

    def test_wrong_acknowledged_range_holds_without_retry(self):
        with self.assertRaises(yt.AmbiguousUpload):
            self.run_upload(self.adapter((308, {'Range': 'bytes=0-0'}, b'')))
        self.assertEqual(self.requests.count('POST'), 1)
        self.assertEqual(self.requests.count('PUT'), 1)

    def test_channel_check_delay_cannot_start_due_soon_upload(self):
        clock = [self.now]
        def transport(req, timeout):
            self.requests.append(req.method)
            if '/channels?' in req.full_url:
                clock[0] = self.now + timedelta(hours=1, minutes=50)
                return 200, {}, json.dumps({'items': [{'id': 'UC-test'}]}).encode()
            raise AssertionError('Upload session should not start')
        adapter = yt.YouTubeAdapter('dummy', 'UC-test', transport, now=lambda: clock[0])
        with self.assertRaises(ValueError): self.run_upload(adapter)
        self.assertEqual(self.requests, ['GET'])

    def test_token_refresh_delay_cannot_start_due_soon_upload(self):
        clock = [self.now]
        calls = [0]
        def token():
            calls[0] += 1
            if calls[0] == 2: clock[0] = self.now + timedelta(hours=1, minutes=50)
            return 'dummy'
        def transport(req, timeout):
            self.requests.append(req.method)
            if '/channels?' in req.full_url:
                return 200, {}, json.dumps({'items': [{'id': 'UC-test'}]}).encode()
            raise AssertionError('Upload session should not start')
        adapter = yt.YouTubeAdapter(token, 'UC-test', transport, now=lambda: clock[0])
        with self.assertRaises(ValueError): self.run_upload(adapter)
        self.assertEqual(self.requests, ['GET'])

    def test_chunk_token_delay_holds_without_sending_media(self):
        clock = [self.now]
        calls = [0]
        def token():
            calls[0] += 1
            if calls[0] == 3: clock[0] = self.now + timedelta(hours=1, minutes=50)
            return 'dummy'
        def transport(req, timeout):
            self.requests.append(req.method)
            if '/channels?' in req.full_url:
                return 200, {}, json.dumps({'items': [{'id': 'UC-test'}]}).encode()
            if req.method == 'POST':
                return 200, {'Location':'https://www.googleapis.com/upload/session'}, b''
            raise AssertionError('Media must not be sent after deadline becomes too close')
        adapter = yt.YouTubeAdapter(token, 'UC-test', transport, now=lambda: clock[0])
        with self.assertRaises(yt.AmbiguousUpload): self.run_upload(adapter)
        self.assertEqual(self.requests, ['GET', 'POST'])

    def test_too_close_schedule_has_no_network(self):
        slot = (self.now + timedelta(minutes=15)).isoformat()
        with self.assertRaises(ValueError):
            self.run_upload(self.adapter((200, {}, b'{}')), slot)
        self.assertEqual(self.requests, [])

class ReadbackEdgeGate(unittest.TestCase):
    def setUp(self):
        self.slot = '2030-01-01T02:00:00Z'
        self.item = {'id': 'vid', 'snippet': {'channelId': 'UC-test'},
                     'status': {'privacyStatus': 'private', 'publishAt': self.slot}}
        def transport(req, timeout):
            return 200, {}, json.dumps({'items': [self.item]}).encode()
        self.adapter = yt.YouTubeAdapter('dummy', 'UC-test', transport)

    def test_wrong_channel_does_not_verify(self):
        self.item['snippet']['channelId'] = 'UC-other'
        with self.assertRaises(yt.VerificationError):
            self.adapter.verify_schedule('vid', self.slot)

    def test_wrong_time_does_not_verify(self):
        self.item['status']['publishAt'] = '2030-01-01T03:00:00Z'
        with self.assertRaises(yt.VerificationError):
            self.adapter.verify_schedule('vid', self.slot)

    def test_wrong_video_id_does_not_verify(self):
        self.item['id'] = 'other'
        with self.assertRaises(yt.VerificationError):
            self.adapter.verify_schedule('vid', self.slot)

if __name__ == '__main__':
    unittest.main()
