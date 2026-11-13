import hashlib,json,re,subprocess,tempfile,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];APP=ROOT/'bridge/ch1-verifier-v10';ZIP=APP/'UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip'
class Ch1VerifierV10Tests(unittest.TestCase):
 def test_package_is_hash_bound_and_contains_no_powershell_or_credentials(self):
  expected=(APP/'PACKAGE-SHA256.txt').read_text().split()[0];self.assertEqual(hashlib.sha256(ZIP.read_bytes()).hexdigest(),expected)
  with zipfile.ZipFile(ZIP) as archive:
   names=archive.namelist();self.assertFalse(any(name.lower().endswith(('.ps1','.pfx','.pem','.key')) for name in names));self.assertEqual(len(names),5);payload='\n'.join(archive.read(name).decode(errors='ignore') for name in names)
  self.assertNotRegex(payload,re.compile(r'client_secret\s*[=:]\s*["\'][^"\']+',re.I));self.assertNotIn('ExecutionPolicy Bypass',payload)
 def test_preflight_is_offline_no_write_and_names_exact_scope(self):
  with tempfile.TemporaryDirectory() as temp:
   before=list(Path(temp).iterdir());result=subprocess.run(['python3',str(APP/'verifier.py'),'--preflight'],cwd=temp,capture_output=True,text=True,env={'PYTHONDONTWRITEBYTECODE':'1'});after=list(Path(temp).iterdir())
  self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertEqual(before,after);self.assertIn('POWERSHELL_USED=NO',result.stdout);self.assertIn('ADMIN_REQUIRED=NO',result.stdout);self.assertIn('INSTALLATION_REQUIRED=NO',result.stdout);self.assertIn('OAUTH_SCOPE=https://www.googleapis.com/auth/youtube.readonly',result.stdout);self.assertIn('TOKEN_PERSISTENCE=NO',result.stdout)
 def test_verifier_has_pkce_state_exact_handle_readback_and_revocation(self):
  source=(APP/'verifier.py').read_text();self.assertIn("code_challenge_method':'S256'",source);self.assertIn("result.get('state')!=state",source);self.assertIn("'mine':'true'",source);self.assertIn("granted!={SCOPE}",source);self.assertIn('revoked=revoke(access)',source);self.assertIn("if not revoked:raise ValueError",source);self.assertIn("filedialog.askopenfilename",source);self.assertIn("args.client_config,args.output=guided_paths()",source);self.assertNotIn('videos.insert',source);self.assertNotIn('channels.update',source)
 def test_build_is_deterministic(self):
  before=hashlib.sha256(ZIP.read_bytes()).hexdigest();result=subprocess.run(['python3',str(APP/'build_package.py')],cwd=ROOT,capture_output=True,text=True,env={'PYTHONDONTWRITEBYTECODE':'1'});after=hashlib.sha256(ZIP.read_bytes()).hexdigest();self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertEqual(before,after)
if __name__=='__main__':unittest.main()
