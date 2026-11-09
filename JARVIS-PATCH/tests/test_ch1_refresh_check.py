import importlib.util
import io
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('refresh_check',Path(__file__).resolve().parents[1]/'ch1_refresh_check.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class Cred:
    refresh_token='secret-refresh-dummy'
    @classmethod
    def from_authorized_user_file(cls,path,scopes): return cls()
    def refresh(self,request): self.refreshed=True
class Response:
    def raise_for_status(self): pass
    def json(self): return {'items':[{'id':'fake-id','snippet':{'title':'fake-channel'}}]}
class Session:
    def __init__(self,creds): assert creds.refreshed
    def get(self,url,params,timeout):
        assert url == 'https://www.googleapis.com/youtube/v3/channels'
        assert timeout == 20
        return Response()

class Tests(unittest.TestCase):
    def test_read_only_refresh(self):
        self.assertEqual(m.check('dummy',Cred,lambda:None,Session),('OK',[('fake-id','fake-channel')]))
    def test_secret_error_suppressed(self):
        class Bad(Cred):
            def refresh(self, request): raise ValueError('secret-refresh-dummy')
        self.assertEqual(m.check('dummy',Bad,lambda:None,Session),('ERROR_ValueError',[]))
    def test_missing_refresh(self):
        class NoToken(Cred): refresh_token=None
        self.assertEqual(m.check('dummy',NoToken,lambda:None,Session),('MISSING_REFRESH_TOKEN',[]))

if __name__ == '__main__': unittest.main()
