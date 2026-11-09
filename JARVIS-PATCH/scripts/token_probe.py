"""Read-only Google token/channel check. No tokens printed or written.

Env: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN, EXPECTED_CHANNEL_ID.
Makes requests to Google OAuth and YouTube Data API only. This check does not
prove write permission, quota, upload success, or secure secret storage.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

OAUTH = 'https://oauth2.googleapis.com/token'
CHANNEL = 'https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true'

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def safe_open(req, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)


def request_json(req, opener=safe_open):
    try:
        with opener(req, timeout=30) as response:
            payload = response.read(1_048_577)
            if len(payload) > 1_048_576:
                return 0, {'error': 'response_too_large'}
            parsed = json.loads(payload)
            if not isinstance(parsed, dict):
                return 0, {'error': 'invalid_response'}
            return response.status, parsed
    except urllib.error.HTTPError as exc:
        try:
            parsed = json.loads(exc.read(8193).decode('utf-8'))
            error = parsed.get('error', '') if isinstance(parsed, dict) else ''
            return exc.code, {'error': error if isinstance(error, str) else 'api_error'}
        except (ValueError, UnicodeError):
            return exc.code, {'error': 'api_error'}
    except (OSError, TimeoutError, ValueError, TypeError):
        return 0, {'error': 'network_or_response_error'}

def check(env=None, opener=safe_open):
    env = os.environ if env is None else env
    keys = ('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN', 'EXPECTED_CHANNEL_ID')
    if any(not isinstance(env.get(key), str) or not env[key].strip() for key in keys):
        return 'MISSING_CONFIG'
    body = urllib.parse.urlencode({'client_id': env['YT_CLIENT_ID'],
                                   'client_secret': env['YT_CLIENT_SECRET'],
                                   'refresh_token': env['YT_REFRESH_TOKEN'],
                                   'grant_type': 'refresh_token'}).encode()
    code, reply = request_json(urllib.request.Request(OAUTH, data=body, method='POST'), opener)
    if code != 200 or not isinstance(reply.get('access_token'), str) or not reply['access_token'].strip():
        if reply.get('error') == 'invalid_grant':
            return 'INVALID_GRANT'
        if reply.get('error') == 'invalid_client':
            return 'INVALID_CLIENT'
        return 'UNKNOWN'
    request = urllib.request.Request(CHANNEL, headers={'Authorization': 'Bearer ' + reply['access_token']})
    code, reply = request_json(request, opener)
    if code != 200:
        return 'UNKNOWN'
    items = reply.get('items')
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        return 'CHANNEL_UNKNOWN'
    if items[0].get('id') != env['EXPECTED_CHANNEL_ID']:
        return 'WRONG_CHANNEL'
    return 'MATCH'

if __name__ == '__main__':
    status = check()
    print('TOKEN_CHANNEL:', status)
    raise SystemExit(0 if status == 'MATCH' else 2)
