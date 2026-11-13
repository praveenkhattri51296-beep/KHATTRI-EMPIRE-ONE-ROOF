#!/usr/bin/env python3
"""Portable one-time CH1 read-only verifier: stdlib, PKCE, no token persistence."""
from __future__ import annotations
import argparse,base64,hashlib,http.server,json,secrets,threading,time,urllib.parse,urllib.request,webbrowser
from datetime import datetime,timezone
from pathlib import Path
SCOPE='https://www.googleapis.com/auth/youtube.readonly';EXPECTED_HANDLE='@unfortunatelyhuman_';BUILD_ID='ch1-portable-v10-stdlib-pkce-ephemeral-token'
AUTH='https://accounts.google.com/o/oauth2/v2/auth';TOKEN='https://oauth2.googleapis.com/token';REVOKE='https://oauth2.googleapis.com/revoke';CHANNELS='https://www.googleapis.com/youtube/v3/channels'
class Callback(http.server.BaseHTTPRequestHandler):
 result={}
 def do_GET(self):
  Callback.result={key:value[0] for key,value in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()};body=b'Verification response received. You may close this tab.';self.send_response(200);self.send_header('Content-Type','text/plain');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
 def log_message(self,*_):pass
def post(url,data):
 request=urllib.request.Request(url,data=urllib.parse.urlencode(data).encode(),headers={'Content-Type':'application/x-www-form-urlencoded'});return json.loads(urllib.request.urlopen(request,timeout=30).read())
def revoke(token):
 request=urllib.request.Request(REVOKE,data=urllib.parse.urlencode({'token':token}).encode(),headers={'Content-Type':'application/x-www-form-urlencoded'});response=urllib.request.urlopen(request,timeout=30);response.read();return 200<=response.status<300
def run(config_path:Path,output:Path):
 config=json.loads(config_path.read_text(encoding='utf-8')).get('installed',{});client_id=config.get('client_id');client_secret=config.get('client_secret')
 if not client_id:raise ValueError('installed-app client_id missing')
 verifier=base64.urlsafe_b64encode(secrets.token_bytes(48)).decode().rstrip('=');challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=');state=secrets.token_urlsafe(24)
 server=http.server.HTTPServer(('127.0.0.1',0),Callback);redirect=f'http://127.0.0.1:{server.server_port}/';thread=threading.Thread(target=server.handle_request,daemon=True);thread.start()
 query={'client_id':client_id,'redirect_uri':redirect,'response_type':'code','scope':SCOPE,'access_type':'online','include_granted_scopes':'false','state':state,'code_challenge':challenge,'code_challenge_method':'S256','prompt':'consent'};webbrowser.open(AUTH+'?'+urllib.parse.urlencode(query));thread.join(180);server.server_close();result=Callback.result
 if result.get('state')!=state or not result.get('code'):raise ValueError('OAuth callback missing or state mismatch')
 payload={'client_id':client_id,'code':result['code'],'code_verifier':verifier,'redirect_uri':redirect,'grant_type':'authorization_code'}
 if client_secret:payload['client_secret']=client_secret
 token=post(TOKEN,payload);access=token.get('access_token');granted=set(str(token.get('scope','')).split())
 if not access or granted!={SCOPE}:raise ValueError('granted scope is not exactly youtube.readonly')
 try:
  url=CHANNELS+'?'+urllib.parse.urlencode({'part':'id,snippet','mine':'true'});request=urllib.request.Request(url,headers={'Authorization':'Bearer '+access});data=json.loads(urllib.request.urlopen(request,timeout=30).read());items=data.get('items',[])
  if len(items)!=1:raise ValueError('expected exactly one owned channel')
  channel=items[0];handle=channel.get('snippet',{}).get('customUrl');channel_id=channel.get('id')
  if str(handle).lower()!=EXPECTED_HANDLE.lower():raise ValueError('exact channel handle mismatch')
  receipt={'schema':2,'observed_at':datetime.now(timezone.utc).isoformat(),'handle':EXPECTED_HANDLE,'channel_id':channel_id,'verified_scopes':[SCOPE],'exact_handle_verified':True,'exact_channel_id_pinned':True,'youtube_readonly_scope_verified':True,'youtube_write_scope_absent':True,'portable_verifier_v10_executed':True,'oauth_token_revoked':False,'verifier_build_id':BUILD_ID,'channel_identity_evidence_reference':'official-youtube-data-api-mine-readback','execution_evidence_reference':'portable-v10-one-time-owner-run'}
 finally:
  revoked=False
  if access:
   try:revoked=revoke(access)
   except Exception:revoked=False
 if not revoked:raise ValueError('access token revocation could not be verified; no receipt written')
 receipt['oauth_token_revoked']=True;output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print('PASS_READONLY_OWNER_CONTROL');print('RECEIPT='+str(output));return 0
def guided_paths():
 try:
  import tkinter as tk
  from tkinter import filedialog
  window=tk.Tk();window.withdraw();selected=filedialog.askopenfilename(title='Select the owner-controlled Google installed-app OAuth JSON',filetypes=[('JSON files','*.json')]);window.destroy()
 except Exception as exc:raise ValueError('secure file chooser unavailable: '+type(exc).__name__)
 if not selected:raise ValueError('owner cancelled OAuth client selection')
 downloads=Path.home()/'Downloads';return Path(selected),downloads/'ch1-owner-control-receipt.json'
def main():
 parser=argparse.ArgumentParser();parser.add_argument('--preflight',action='store_true');parser.add_argument('--guided',action='store_true');parser.add_argument('--client-config',type=Path);parser.add_argument('--output',type=Path,default=Path('ch1-owner-control-receipt.json'));args=parser.parse_args()
 if args.preflight:
  print('POWERSHELL_USED=NO\nADMIN_REQUIRED=NO\nINSTALLATION_REQUIRED=NO\nOAUTH_SCOPE='+SCOPE+'\nTOKEN_PERSISTENCE=NO\nAUTOMATIC_CHANNEL_WRITE=NO');return 0
 if args.guided:
  try:args.client_config,args.output=guided_paths()
  except Exception as exc:print('BLOCKED='+type(exc).__name__+': '+str(exc));return 1
 if not args.client_config:parser.error('--guided or --client-config is required for owner-authorized verification')
 try:return run(args.client_config,args.output)
 except Exception as exc:print('BLOCKED='+type(exc).__name__+': '+str(exc));return 1
if __name__=='__main__':raise SystemExit(main())
