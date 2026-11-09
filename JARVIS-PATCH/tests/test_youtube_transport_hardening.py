import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import youtube_adapter as m

class FakeResponse(io.BytesIO):
    status=200
    headers={}
    def __enter__(self):return self
    def __exit__(self,*a):self.close()
class FakeOpener:
    def __init__(self,payload): self.payload=payload
    def open(self,*a,**kw):return FakeResponse(self.payload)

class Tests(unittest.TestCase):
    def test_response_bounded(self):
        with patch.object(m.request,'build_opener',return_value=FakeOpener(b'x'*65537)):
            with self.assertRaisesRegex(m.YouTubeError,'too large'): m.default_transport(None,30)
    def test_session_allowlist_narrow(self):
        self.assertTrue(m.allowed_session_url('https://www.googleapis.com/upload/session?id=x'))
        for url in ('https://storage.googleapis.com/upload/session','https://foo.googleapis.com/upload/session','https://www.googleapis.com.evil.test/a','https://user@www.googleapis.com/a','https://www.googleapis.com/a\n','https://[bad/a'):
            self.assertFalse(m.allowed_session_url(url))
    def test_reject_bad_bearer(self):
        for token in ('x\r\nInjected: y',' x','x\n'):
            a=m.YouTubeAdapter(token,'fake-channel')
            with self.assertRaises(m.VerificationError): a._auth_headers()
