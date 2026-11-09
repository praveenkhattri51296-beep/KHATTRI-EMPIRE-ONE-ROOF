import io
import json
import sys
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import oauth_session as m

class Response(io.BytesIO):
    def __init__(self, body):super().__init__(json.dumps(body).encode());self.status=200
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

def fail(code, name):
    return urllib.error.HTTPError(m.TOKEN_URL,code,'',{},io.BytesIO(json.dumps({'error':name}).encode()))

class TestOAuthSession(unittest.TestCase):
    def session(self, opener, **kwargs):
        return m.OAuthSession('id-dummy','secret-dummy','refresh-dummy',opener=opener,sleeper=lambda n:None,**kwargs)
    def test_cache_and_proactive_refresh(self):
        t=[0]; calls=[]
        def open_(req,timeout):calls.append(1);return Response({'access_token':'access-dummy','expires_in':100})
        session=self.session(open_,clock=lambda:t[0]); self.assertEqual(session.access_token(),'access-dummy')
        t[0]=89;session.access_token();self.assertEqual(len(calls),1)
        t[0]=90;session.access_token();self.assertEqual(len(calls),2)
    def test_invalid_client_does_not_retry(self):
        call=Mock(side_effect=fail(401,'invalid_client'));session=self.session(call)
        with self.assertRaises(m.OAuthError) as e:session.access_token()
        self.assertEqual(str(e.exception),'INVALID_CLIENT');self.assertEqual(call.call_count,1)
        self.assertNotIn('secret-dummy',repr(session))
    def test_invalid_grant_does_not_retry(self):
        call=Mock(side_effect=fail(400,'invalid_grant'));session=self.session(call)
        with self.assertRaises(m.OAuthError) as e:session.access_token()
        self.assertEqual(str(e.exception),'INVALID_GRANT');self.assertEqual(call.call_count,1)
    def test_transient_then_success(self):
        responses=[fail(503,'unavailable'),Response({'access_token':'access','expires_in':3600})]
        def open_(req,timeout):
            r=responses.pop(0)
            if isinstance(r,Exception):raise r
            return r
        self.assertEqual(self.session(open_).access_token(),'access')
    def test_retries_bounded(self):
        call=Mock(side_effect=OSError('secret-dummy'))
        with self.assertRaises(m.OAuthError) as e:self.session(call).access_token()
        self.assertEqual(str(e.exception),'TRANSIENT');self.assertEqual(call.call_count,3)
    def test_bad_response_fails_closed(self):
        for payload in ({'access_token':'x','expires_in':False},{'access_token':'x','expires_in':10},
                        {'access_token':[],'expires_in':3600}):
            with self.assertRaises(m.OAuthError):self.session(lambda *a,**k:Response(payload)).access_token()
    def test_multiple_threads_one_refresh(self):
        count=[]; session=self.session(lambda req,timeout:(count.append(1) or Response({'access_token':'x','expires_in':3600})))
        ts=[threading.Thread(target=session.access_token) for _ in range(8)]
        for t in ts:t.start()
        for t in ts:t.join()
        self.assertEqual(len(count),1)
    def test_no_redirect(self):
        self.assertIsNone(m._NoRedirect().redirect_request(None,None,302,'',{},'https://evil.invalid/'))

if __name__=='__main__':unittest.main()
