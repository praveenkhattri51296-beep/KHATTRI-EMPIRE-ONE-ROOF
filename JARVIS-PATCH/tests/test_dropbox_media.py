import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import dropbox_media as m

REV='0123456789abcdef'; BYTES=b'fake video'; SHA=hashlib.sha256(BYTES).hexdigest()
class Response(io.BytesIO):
    def __init__(self, data=BYTES, rev=REV, size=len(BYTES)):
        super().__init__(data); self.headers={'Dropbox-API-Result':json.dumps({'rev':rev,'size':size})}
    def __enter__(self): return self
    def __exit__(self,*args): self.close()

@unittest.skipUnless(os.name == 'posix', 'POSIX staging permissions required')
class TestMedia(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def stage(self, **kwargs):
        args=dict(token='secret-dummy',revision=REV,expected_sha256=SHA,expected_size=len(BYTES),
                  staging_dir=self.path,opener=lambda req,timeout:Response());args.update(kwargs)
        return m.stage_revision(**args)
    def test_private_revision_and_hash(self):
        calls=[]
        def opener(req,timeout): calls.append(req);return Response()
        path=self.stage(opener=opener)
        self.assertEqual(path.read_bytes(),BYTES)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(calls[0].get_header('Dropbox-api-arg'))['path'],'rev:'+REV)
        self.assertEqual(calls[0].full_url,m.DOWNLOAD_URL)
    def test_bad_hash_removes_only_own_incomplete_file(self):
        marker=self.path/'keep';marker.write_text('keep')
        with self.assertRaises(m.MediaError):self.stage(expected_sha256='0'*64)
        self.assertEqual(marker.read_text(),'keep')
        self.assertEqual([p.name for p in self.path.iterdir()],['keep'])
    def test_wrong_revision_fails_without_write(self):
        with self.assertRaises(m.MediaError):self.stage(opener=lambda req,timeout:Response(rev='other'))
        self.assertEqual(list(self.path.iterdir()),[])
    def test_too_much_data_rejected(self):
        with self.assertRaises(m.MediaError):self.stage(opener=lambda req,timeout:Response(data=BYTES+b'x'))
        self.assertEqual(list(self.path.iterdir()),[])
    def test_bad_network_error_hides_secret(self):
        def fail(*args,**kwargs): raise RuntimeError('secret-dummy')
        with self.assertRaises(m.MediaError) as e:self.stage(opener=fail)
        self.assertNotIn('secret-dummy',str(e.exception))
    def test_rejects_unapproved_revision(self):
        with self.assertRaises(m.MediaError):self.stage(revision='../../etc/passwd')

class TestPlatformGate(unittest.TestCase):
    def test_non_posix_is_blocked_before_network(self):
        from unittest.mock import patch, Mock
        opener = Mock()
        with patch.object(m.os, 'name', 'nt'):
            with self.assertRaises(m.MediaError):
                m.stage_revision(token='fixture', revision=REV, expected_sha256=SHA,
                    expected_size=len(BYTES), staging_dir='ignored', opener=opener)
        opener.assert_not_called()

if __name__ == '__main__':unittest.main()
