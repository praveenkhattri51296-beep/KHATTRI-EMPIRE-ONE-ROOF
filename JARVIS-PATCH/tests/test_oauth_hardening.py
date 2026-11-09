import io, json, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from oauth_session import OAuthSession, OAuthError

class Response(io.BytesIO):
    status=200
    def __init__(self,payload): super().__init__(json.dumps(payload).encode())
    def __enter__(self): return self
    def __exit__(self,*args): self.close()

class Hardening(unittest.TestCase):
    def test_slow_response_does_not_extend_token_lifetime(self):
        t=[0]; calls=[]
        def op(req,timeout):
            calls.append(1); t[0]+=20
            return Response({'access_token':'x','expires_in':100})
        s=OAuthSession('id','secret','refresh',opener=op,clock=lambda:t[0])
        s.access_token(); t[0]=89; s.access_token(); self.assertEqual(len(calls),1)
        t[0]=90; s.access_token(); self.assertEqual(len(calls),2)
    def test_response_already_past_margin_fails_closed(self):
        t=[0]
        def op(req,timeout):
            t[0]=55
            return Response({'access_token':'x','expires_in':60})
        s=OAuthSession('id','secret','refresh',opener=op,clock=lambda:t[0])
        with self.assertRaisesRegex(OAuthError,'STALE_RESPONSE'): s.access_token()
    def test_rejects_unhandled_refresh_rotation(self):
        s=OAuthSession('id','secret','refresh',opener=lambda *a,**kw:Response({'access_token':'x','expires_in':3600,'refresh_token':'other'}))
        with self.assertRaisesRegex(OAuthError,'ROTATED_REFRESH_TOKEN'): s.access_token()
    def test_rejects_fractional_lifetime_and_header_injection(self):
        for token, expires in [('x',60.5),('x\r\nInjected: y',3600),(' x',3600)]:
            s=OAuthSession('id','secret','refresh',opener=lambda *a,**kw:Response({'access_token':token,'expires_in':expires}))
            with self.assertRaisesRegex(OAuthError,'INVALID_RESPONSE'): s.access_token()
