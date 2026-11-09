"""Offline multi-chunk adapter + sealed snapshot test (synthetic data only)."""
import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import immutable_media
import youtube_adapter as yt

@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux sealed snapshot required')
class SealedLargeUpload(unittest.TestCase):
    def test_sealed_multichunk_bytes_match_approved_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'fixture.mp4'
            size = 16 * 1024 * 1024 + 73
            piece = b'test-only-synthetic-data-' * 4096
            digest = hashlib.sha256()
            with source.open('wb') as f:
                remaining = size
                while remaining:
                    data = piece[:min(len(piece), remaining)]
                    f.write(data); digest.update(data); remaining -= len(data)
            expected = digest.hexdigest()
            received = hashlib.sha256(); put_count = 0
            now = datetime(2030, 1, 1, tzinfo=timezone.utc)
            def transport(req, timeout):
                nonlocal put_count
                if '/channels?' in req.full_url:
                    return 200, {}, json.dumps({'items': [{'id': 'UC-test'}]}).encode()
                if req.method == 'POST':
                    return 200, {'Location': 'https://www.googleapis.com/upload/test'}, b''
                if req.method == 'PUT':
                    put_count += 1
                    received.update(req.data)
                    header = req.get_header('Content-range')
                    end = int(header.split(' ')[1].split('/')[0].split('-')[1])
                    if end + 1 == size:
                        return 200, {}, b'{"id":"fixture-video"}'
                    return 308, {'Range': f'bytes=0-{end}'}, b''
                raise AssertionError('Unexpected request')
            with immutable_media.snapshot(source, expected_sha256=expected, expected_size=size, max_bytes=size) as sealed:
                source.write_bytes(b'altered after seal')
                adapter = yt.YouTubeAdapter('fixture-token', 'UC-test', transport, now=lambda: now)
                result = adapter.upload_private_scheduled(sealed, title='fixture', description='',
                    publish_at=(now + timedelta(hours=2)).isoformat(), made_for_kids=False, synthetic_media=False)
                self.assertEqual(result, 'fixture-video')
            self.assertEqual(received.hexdigest(), expected)
            self.assertEqual(put_count, 5)

if __name__ == '__main__': unittest.main()
