"""YouTube Data API adapter, staged. Do not enable live deployment yet.

Inject a transport for tests. Tokens and resumable session URLs are never printed.
An interrupted/uncertain request raises AmbiguousUpload: caller must HOLD rather
than create another session. This adapter does not persist resumable session URIs.
"""
from datetime import datetime, timezone, timedelta
import json
import mimetypes
from pathlib import Path
from urllib import request, parse, error

API = 'https://www.googleapis.com/youtube/v3'
UPLOAD_API = 'https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status'
CHUNK = 4 * 1024 * 1024

class YouTubeError(Exception): pass
class AmbiguousUpload(YouTubeError): pass
class ChannelMismatch(YouTubeError): pass
class VerificationError(YouTubeError): pass

def utc_instant(value):
    if not isinstance(value, str):
        raise ValueError('schedule must be text')
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError('schedule must have timezone')
    return dt.astimezone(timezone.utc).replace(microsecond=0)

class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def default_transport(req, timeout):
    """Returns (status, headers, bytes). Never forwards response/error text to logs."""
    try:
        with request.build_opener(_NoRedirect()).open(req, timeout=timeout) as response:
            body = response.read(65537)
            if len(body) > 65536:
                raise YouTubeError('API response too large')
            return response.status, dict(response.headers.items()), body
    except error.HTTPError as exc:
        return exc.code, dict(exc.headers.items()) if exc.headers else {}, b''

def allowed_session_url(url):
    """Never send Bearer credentials to an untrusted host or redirected origin."""
    if not isinstance(url, str) or any(ord(c) < 33 or ord(c) > 126 for c in url):
        return False
    try:
        parts = parse.urlsplit(url)
        host = (parts.hostname or '').lower()
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme == 'https' and host == 'www.googleapis.com'
            and port in (None, 443) and not parts.username and not parts.password
            and not parts.fragment)

def _json(body):
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError, TypeError):
        raise VerificationError('Invalid API response') from None
    if not isinstance(data, dict):
        raise VerificationError('Invalid API response')
    return data

def _headers_get(headers, key):
    return next((value for k, value in headers.items() if k.lower() == key.lower()), None)

class YouTubeAdapter:
    def __init__(self, access_token, expected_channel_id, transport=default_transport, now=None):
        if not (callable(access_token) or (isinstance(access_token, str) and access_token.strip())) or not expected_channel_id:
            raise ValueError('access token and expected channel ID required')
        self._token = access_token
        self._expected = expected_channel_id
        self._transport = transport
        self._now = now or (lambda: datetime.now(timezone.utc))

    @property
    def expected_channel_id(self):
        return self._expected

    def _auth_headers(self):
        token = self._token() if callable(self._token) else self._token
        if not isinstance(token, str) or not token or any(ord(c) < 33 or ord(c) > 126 for c in token):
            raise VerificationError('Access token unavailable')
        return {'Authorization': 'Bearer ' + token}

    def verify_channel(self):
        url = API + '/channels?' + parse.urlencode({'part': 'id', 'mine': 'true'})
        req = request.Request(url, headers=self._auth_headers(), method='GET')
        try:
            status, _, body = self._transport(req, 30)
            if status != 200:
                raise VerificationError('Channel check failed')
            items = _json(body).get('items')
            if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict) or items[0].get('id') != self._expected:
                raise ChannelMismatch('Expected channel does not match')
        except (ChannelMismatch, VerificationError):
            raise
        except Exception:
            raise VerificationError('Channel check unavailable') from None

    def upload_private_scheduled(self, path, *, title, description, publish_at, made_for_kids, synthetic_media):
        if not isinstance(made_for_kids, bool) or not isinstance(synthetic_media, bool):
            raise ValueError('Explicit content declarations required')
        if not isinstance(title, str) or not title.strip() or len(title) > 100:
            raise ValueError('Approved title required')
        if not isinstance(description, str) or len(description) > 5000:
            raise ValueError('Invalid description')
        slot = utc_instant(publish_at)
        if slot <= self._now().astimezone(timezone.utc) + timedelta(minutes=15):
            raise ValueError('Schedule is not sufficiently far in the future')
        path = Path(path)
        if not path.is_file() or path.stat().st_size <= 0:
            raise ValueError('Media missing or empty')
        self.verify_channel()
        # The channel check can take time. Re-check the margin immediately before
        # initiating any upload session, rather than relying on an earlier check.
        if slot <= self._now().astimezone(timezone.utc) + timedelta(minutes=15):
            raise ValueError('Schedule is no longer sufficiently far in the future')
        size = path.stat().st_size
        metadata = {'snippet': {'title': title, 'description': description},
                    'status': {'privacyStatus': 'private', 'publishAt': slot.isoformat().replace('+00:00', 'Z'),
                               'selfDeclaredMadeForKids': made_for_kids,
                               'containsSyntheticMedia': synthetic_media}}
        headers = self._auth_headers()
        headers.update({'Content-Type': 'application/json; charset=UTF-8',
                        'X-Upload-Content-Length': str(size),
                        'X-Upload-Content-Type': mimetypes.guess_type(str(path))[0] or 'video/mp4'})
        req = request.Request(UPLOAD_API, data=json.dumps(metadata).encode('utf-8'), headers=headers, method='POST')
        if slot <= self._now().astimezone(timezone.utc) + timedelta(minutes=15):
            raise ValueError('Schedule is no longer sufficiently far in the future')
        try:
            status, hdrs, _ = self._transport(req, 60)
            session = _headers_get(hdrs, 'Location')
            if status not in (200, 201) or not session or not allowed_session_url(session):
                raise AmbiguousUpload('Upload session initiation not confirmed; review before retry')
            offset = 0
            with path.open('rb') as f:
                while offset < size:
                    if slot <= self._now().astimezone(timezone.utc) + timedelta(minutes=15):
                        raise AmbiguousUpload('Slot too close; hold and reconcile session')
                    data = f.read(min(CHUNK, size - offset))
                    if not data:
                        raise AmbiguousUpload('Media changed during upload; hold')
                    end = offset + len(data) - 1
                    h = self._auth_headers()
                    h.update({'Content-Type': 'application/octet-stream', 'Content-Length': str(len(data)),
                              'Content-Range': f'bytes {offset}-{end}/{size}'})
                    put = request.Request(session, data=data, headers=h, method='PUT')
                    if slot <= self._now().astimezone(timezone.utc) + timedelta(minutes=15):
                        raise AmbiguousUpload('Slot too close after token refresh; hold and reconcile session')
                    code, response_headers, body = self._transport(put, 180)
                    if code in (200, 201):
                        if end != size - 1:
                            raise AmbiguousUpload('Upload completed unexpectedly; reconcile')
                        result = _json(body)
                        vid = result.get('id')
                        if not isinstance(vid, str) or not vid:
                            raise AmbiguousUpload('Upload ID missing; reconcile')
                        return vid
                    if code != 308:
                        raise AmbiguousUpload('Upload interrupted; reconcile before retry')
                    received = _headers_get(response_headers, 'Range')
                    if received != f'bytes=0-{end}':
                        raise AmbiguousUpload('Upload progress uncertain; reconcile')
                    offset = end + 1
            raise AmbiguousUpload('Upload completion not confirmed; reconcile')
        except AmbiguousUpload:
            raise
        except Exception:
            raise AmbiguousUpload('Upload outcome uncertain; reconcile before retry') from None

    def verify_schedule(self, video_id, publish_at):
        if not isinstance(video_id, str) or not video_id:
            raise ValueError('Video ID required')
        qs = parse.urlencode({'part': 'snippet,status', 'id': video_id})
        req = request.Request(API + '/videos?' + qs, headers=self._auth_headers(), method='GET')
        try:
            code, _, body = self._transport(req, 30)
            if code != 200:
                raise VerificationError('Video read-back failed')
            items = _json(body).get('items')
            if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
                raise VerificationError('Video read-back missing')
            item = items[0]; status = item.get('status') or {}; snippet = item.get('snippet') or {}
            if (item.get('id') != video_id or snippet.get('channelId') != self._expected or
                status.get('privacyStatus') != 'private' or
                utc_instant(status.get('publishAt')) != utc_instant(publish_at)):
                raise VerificationError('Channel/privacy/schedule mismatch')
            return True
        except VerificationError:
            raise
        except Exception:
            raise VerificationError('Video read-back unavailable') from None
