import importlib.util
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.uploader = load('yt_upload')
        self.meta = {'title': 'Test', 'shorts': True, 'duration': 60, 'vertical': True, 'tags': []}
        self.temp = tempfile.TemporaryDirectory()
        self.video = Path(self.temp.name) / 'test.mp4'
        self.video.write_bytes(b'test')
        self.future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    def tearDown(self):
        self.temp.cleanup()
    def test_dry_run_future_private(self):
        out = self.uploader.upload(str(self.video), self.meta, 'main', 'private', dry_run=True, publish_at=self.future)
        self.assertTrue(out['dry_run'])
    def test_public_is_refused(self):
        with self.assertRaises(ValueError):
            self.uploader.upload(str(self.video), self.meta, 'main', 'public', dry_run=True, publish_at=self.future)
    def test_naive_and_past_times_rejected(self):
        for date in ('2020-01-01T10:00:00+00:00', '2099-01-01T10:00:00'):
            with self.assertRaises(ValueError):
                self.uploader.upload(str(self.video), self.meta, 'main', 'private', dry_run=True, publish_at=date)
    def test_live_never_starts(self):
        with patch.object(self.uploader.urllib.request, 'urlopen', side_effect=AssertionError('network attempted')):
            with self.assertRaises(RuntimeError):
                self.uploader.upload(str(self.video), self.meta, 'main', 'private', dry_run=False, publish_at=self.future)
    def test_auto_live_blocked_before_planning(self):
        a = load('auto_publish')
        with patch('sys.argv', ['auto_publish.py']), patch.object(a, 'build_plan', side_effect=AssertionError('plan touched')):
            self.assertEqual(a.main(), 2)

if __name__ == '__main__':
    unittest.main()
