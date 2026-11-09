import io
import json
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import token_probe as probe

class Resp(io.BytesIO):
    def __init__(self, data):super().__init__(data);self.status=200
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

class OAuthFailures(unittest.TestCase):
    def setUp(self):
        self.env={'YT_CLIENT_ID':'dummy-id','YT_CLIENT_SECRET':'dummy-secret',
                  'YT_REFRESH_TOKEN':'dummy-token','EXPECTED_CHANNEL_ID':'UC-123'}
        self.calls=[]
    def http_failure(self, code, error):
        def fn(req,timeout):
            self.calls.append(req.full_url)
            payload=json.dumps({'error':error}).encode()
            raise urllib.error.HTTPError(req.full_url,code,'error',{},io.BytesIO(payload))
        return fn
    def test_invalid_client_is_not_dead_token(self):
        self.assertEqual(probe.check(self.env,self.http_failure(401,'invalid_client')),'INVALID_CLIENT')
        self.assertEqual(self.calls,[probe.OAUTH])
    def test_invalid_grant_distinct(self):
        self.assertEqual(probe.check(self.env,self.http_failure(400,'invalid_grant')),'INVALID_GRANT')
    def test_unrecognized_error_is_unknown(self):
        self.assertEqual(probe.check(self.env,self.http_failure(500,'dummy-secret')),'UNKNOWN')
    def test_malformed_and_non_dictionary_responses(self):
        for body in (b'{bad',b'[]',b'null',b'"text"'):
            self.assertEqual(probe.check(self.env,lambda req,timeout:Resp(body)),'UNKNOWN')
    def test_nonstring_access_token(self):
        self.assertEqual(probe.check(self.env,lambda req,timeout:Resp(b'{"access_token": []}')),'UNKNOWN')
    def test_unverified_channel_list(self):
        def opener(req,timeout):
            return Resp(b'{"access_token":"dummy-access"}') if req.full_url==probe.OAUTH else Resp(b'{"items":[]}')
        self.assertEqual(probe.check(self.env,opener),'CHANNEL_UNKNOWN')
    def test_prevent_redirect_forwarding(self):
        original=urllib.request.Request(probe.OAUTH,method='POST',data=b'dummy')
        self.assertIsNone(probe._NoRedirect().redirect_request(original,None,302,'found',{},'https://evil.invalid/'))

if __name__=='__main__':unittest.main()
