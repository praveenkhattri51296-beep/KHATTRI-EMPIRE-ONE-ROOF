"""In-memory OAuth access-token refresh; staged, not enabled in a live workflow.

Only the Google token endpoint is contacted. Access token is cached in process
memory, never persisted or logged. Invalid credentials fail closed. Retrying
transient token endpoint errors is bounded; uploads are NOT retried here.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN_URL = 'https://oauth2.googleapis.com/token'

class OAuthError(Exception):
    def __init__(self, category):
        super().__init__(category)
        self.category = category

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def safe_open(req, timeout):
    return urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout)

def _reply(opener, req):
    try:
        with opener(req, timeout=30) as resp:
            status = resp.status
            raw = resp.read(65537)
    except urllib.error.HTTPError as exc:
        status = exc.code
        try: raw = exc.read(65537)
        except Exception: raw = b''
    except (OSError, TimeoutError):
        return 0, {}
    if len(raw) > 65536:
        return 0, {}
    try:
        body = json.loads(raw)
        return status, body if isinstance(body, dict) else {}
    except (ValueError, TypeError):
        return status, {}

class OAuthSession:
    """Thread-safe token source with bounded refresh; no refresh-token rotation."""
    def __init__(self, client_id, client_secret, refresh_token, *, opener=safe_open,
                 clock=time.monotonic, sleeper=time.sleep):
        if not all(isinstance(x, str) and x.strip() for x in (client_id, client_secret, refresh_token)):
            raise OAuthError('MISSING_CONFIG')
        self._cid = client_id; self._secret = client_secret; self._refresh = refresh_token
        self._opener = opener; self._clock = clock; self._sleep = sleeper
        self._lock = threading.Lock(); self._token = None; self._valid_until = 0.0

    def __repr__(self):
        return '<OAuthSession redacted>'

    def access_token(self):
        with self._lock:
            if self._token and self._clock() < self._valid_until:
                return self._token
            body = urllib.parse.urlencode({'client_id':self._cid, 'client_secret':self._secret,
                                           'refresh_token':self._refresh, 'grant_type':'refresh_token'}).encode()
            # At most 3 attempts; never retry invalid credentials or grant.
            for attempt in range(3):
                req = urllib.request.Request(TOKEN_URL, data=body, method='POST')
                started = self._clock()
                try:
                    status, payload = _reply(self._opener, req)
                except Exception:
                    raise OAuthError('UNKNOWN') from None
                error = payload.get('error')
                if error == 'invalid_client': raise OAuthError('INVALID_CLIENT')
                if error == 'invalid_grant': raise OAuthError('INVALID_GRANT')
                if status == 200:
                    token = payload.get('access_token'); duration = payload.get('expires_in')
                    try:
                        if isinstance(duration, bool) or not (isinstance(duration, int) or (isinstance(duration, str) and duration.isascii() and duration.isdigit())): raise ValueError()
                        duration = int(duration)
                    except (TypeError, ValueError, OverflowError):
                        raise OAuthError('INVALID_RESPONSE') from None
                    if not isinstance(token, str) or not token or any(ord(c) < 33 or ord(c) > 126 for c in token) or not (60 <= duration <= 86400):
                        raise OAuthError('INVALID_RESPONSE')
                    rotated = payload.get('refresh_token')
                    if rotated is not None and rotated != self._refresh:
                        raise OAuthError('ROTATED_REFRESH_TOKEN')
                    # Count token lifetime from before the request, not after a slow response.
                    # Refresh ahead of expiry (at least 10 s, at most 5 min).
                    margin = min(300, max(10, duration // 10))
                    valid_until = started + duration - margin
                    if self._clock() >= valid_until:
                        raise OAuthError('STALE_RESPONSE')
                    self._token = token; self._valid_until = valid_until
                    return token
                if status in (0, 429, 500, 502, 503, 504) and attempt < 2:
                    self._sleep(2 ** attempt)
                    continue
                raise OAuthError('TRANSIENT' if status in (0, 429, 500, 502, 503, 504) else 'UNKNOWN')
            raise OAuthError('TRANSIENT')
