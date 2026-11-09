"""Staged Dropbox media downloader; no public links.

Explicit approved revision + SHA-256 + size required. Uses bearer auth to Dropbox
content API and a caller-owned staging directory. Never logs tokens. Not yet
integrated with a production workflow; immutable upload source and account access
policy require review. Dropbox content_hash is NOT SHA-256 of whole file.
"""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib import request

DOWNLOAD_URL = 'https://content.dropboxapi.com/2/files/download'

class MediaError(Exception): pass

class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def default_open(req, timeout):
    return request.build_opener(_NoRedirect()).open(req, timeout=timeout)

def stage_revision(*, token, revision, expected_sha256, expected_size, staging_dir, opener=default_open):
    """Download approved revision; return newly created staged path after verify.

    Caller owns/removes staged fixture. On failed transfer only this function's
    just-created staging file is removed. No original media is touched.
    """
    # POSIX chmod is not an ACL guarantee on Windows. Do not create a staging
    # file on a platform where this implementation cannot enforce its policy.
    if os.name != 'posix':
        raise MediaError('Media staging requires reviewed POSIX permissions')
    if not isinstance(token, str) or not token:
        raise MediaError('Dropbox credential missing')
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-fA-F]{9,128}', revision):
        raise MediaError('Invalid Dropbox revision')
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
        raise MediaError('Approved SHA-256 required')
    if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size <= 0:
        raise MediaError('Approved media size required')
    directory = Path(staging_dir)
    if not directory.is_dir() or directory.is_symlink():
        raise MediaError('Existing non-symlink staging directory required')
    req = request.Request(DOWNLOAD_URL, method='POST', headers={
        'Authorization': 'Bearer ' + token,
        'Dropbox-API-Arg': json.dumps({'path': 'rev:' + revision}),
    })
    name = None
    try:
        with opener(req, timeout=60) as response:
            raw = response.headers.get('Dropbox-API-Result')
            metadata = json.loads(raw) if raw else {}
            if metadata.get('rev') != revision or metadata.get('size') != expected_size:
                raise MediaError('Dropbox revision or size mismatch')
            fd, name = tempfile.mkstemp(prefix='approved-media-', suffix='.mp4', dir=str(directory))
            os.chmod(name, 0o600)
            digest = hashlib.sha256(); total = 0
            with os.fdopen(fd, 'wb') as output:
                while True:
                    block = response.read(1024 * 1024)
                    if not block: break
                    total += len(block)
                    if total > expected_size:
                        raise MediaError('Media size mismatch')
                    digest.update(block); output.write(block)
                output.flush(); os.fsync(output.fileno())
            if total != expected_size or digest.hexdigest() != expected_sha256:
                raise MediaError('Media hash or size mismatch')
            return Path(name)
    except Exception:
        if name is not None:
            try:
                os.unlink(name)  # only own incomplete staging file
            except OSError:
                pass
        raise MediaError('Media staging failed; no upload started') from None
