import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import immutable_media as media

@unittest.skipUnless(sys.platform.startswith('linux') and hasattr(os, 'memfd_create'), 'Linux memfd required')
class ImmutableMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'test.mp4'
        self.original = b'approved fixture'
        self.path.write_bytes(self.original)
        self.digest = hashlib.sha256(self.original).hexdigest()

    def snap(self, **kw):
        args = dict(expected_sha256=self.digest, expected_size=len(self.original), max_bytes=1024)
        args.update(kw)
        return media.snapshot(self.path, **args)

    def test_source_change_cannot_change_sealed_snapshot(self):
        with self.snap() as p:
            self.path.write_bytes(b'changed fixture!')
            self.assertEqual(Path(p).read_bytes(), self.original)
            with self.assertRaises(OSError):
                with open(p, 'r+b') as output:
                    output.write(b'bad')
        self.assertFalse(Path(p).exists())

    def test_wrong_digest_size_and_limit_fail_closed(self):
        for changes in ({'expected_sha256':'0'*64}, {'expected_size':1}, {'max_bytes':1}):
            with self.subTest(changes=changes):
                with self.assertRaises(media.SnapshotError):
                    with self.snap(**changes):
                        self.fail('must not yield')

    def test_consumer_exception_not_swallowed_and_fd_closed(self):
        with self.assertRaisesRegex(ValueError, 'fixture'):
            with self.snap() as p:
                raise ValueError('fixture')
        self.assertFalse(Path(p).exists())

if __name__ == '__main__': unittest.main()
