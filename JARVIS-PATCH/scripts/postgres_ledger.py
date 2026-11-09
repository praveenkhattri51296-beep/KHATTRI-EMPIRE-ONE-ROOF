"""PostgreSQL ledger adapter, staged; requires psycopg v3 and a reviewed database.

No connection is created at import. No DSN is printed. This is not production
certification: integration, backup, TLS policy, remote access and recovery remain
operator responsibilities. Do not use an ephemeral database for live uploads.

API matches ledger.py so it can be injected into schedule_pipeline.run_one.
"""
import re

SCHEMA = '''
CREATE TABLE IF NOT EXISTS jarvis_uploads (
 id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 channel_id TEXT NOT NULL,
 media_sha256 CHAR(64) NOT NULL,
 topic_key TEXT NOT NULL,
 status TEXT NOT NULL CHECK (status IN ('prepared','uploading','scheduled','unknown','cancelled')),
 publish_at TEXT NOT NULL,
 video_id TEXT,
 UNIQUE (channel_id, media_sha256),
 UNIQUE (channel_id, topic_key)
)
'''

class DuplicateOrBlocked(Exception):
    pass

def connect(dsn):
    """Explicit network connection only. Require TLS in the deployment config."""
    if not dsn:
        raise ValueError('Database connection settings missing')
    try:
        import psycopg
    except ImportError:
        raise RuntimeError('PostgreSQL driver psycopg v3 is not installed') from None
    try:
        return psycopg.connect(dsn, autocommit=True)
    except Exception:
        # Driver errors can include connection details; never emit raw exception.
        raise RuntimeError('Database connection failed') from None

def _require_committed_mode(db):
    if getattr(db, "autocommit", None) is not True:
        raise RuntimeError("Autocommit required for durable claims")

def initialize(db):
    """Explicit migration; not automatically invoked by connect or uploads."""
    db.execute(SCHEMA)

def fingerprint(path):
    from ledger import fingerprint as local_fingerprint
    return local_fingerprint(path)

def prepare(db, channel_id, media_sha256, topic_key, publish_at):
    _require_committed_mode(db)
    if (not channel_id or not isinstance(topic_key, str) or not topic_key.strip()
            or not isinstance(media_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', media_sha256)):
        raise ValueError('Invalid channel, topic or SHA256')
    normalized = ' '.join(topic_key.casefold().split())
    try:
        # INSERT is an atomic committed operation with psycopg autocommit enabled.
        cursor = db.execute('''INSERT INTO jarvis_uploads(channel_id,media_sha256,topic_key,status,publish_at)
                               VALUES(%s,%s,%s,'prepared',%s) ON CONFLICT DO NOTHING RETURNING id''',
                            (channel_id, media_sha256, normalized, publish_at))
        row = cursor.fetchone()
        if not row:
            raise DuplicateOrBlocked('Already recorded: media or topic; review before retry')
        return row[0]
    except DuplicateOrBlocked:
        raise
    except Exception as exc:
        if getattr(exc, 'sqlstate', None) == '23505':
            raise DuplicateOrBlocked('Already recorded: media or topic; review before retry') from None
        raise RuntimeError('Ledger operation failed; upload not safe to start') from None

def start(db, row_id):
    _require_committed_mode(db)
    try:
        cur = db.execute("UPDATE jarvis_uploads SET status='uploading' WHERE id=%s AND status='prepared'", (row_id,))
        count = cur.rowcount
    except Exception:
        raise RuntimeError('Ledger claim failed; no upload should start') from None
    if count != 1:
        raise DuplicateOrBlocked('Not prepared; review before retry')

def record_video_id(db, row_id, video_id):
    _require_committed_mode(db)
    if not isinstance(video_id, str) or not video_id.strip():
        raise ValueError('Video ID required')
    try:
        cur = db.execute("UPDATE jarvis_uploads SET video_id=%s WHERE id=%s AND status='uploading' AND video_id IS NULL", (video_id, row_id))
        count = cur.rowcount
    except Exception:
        raise RuntimeError('Ledger ID save uncertain; reconcile before retry') from None
    if count != 1:
        raise DuplicateOrBlocked('Unexpected state; reconcile first')

def scheduled(db, row_id, video_id):
    _require_committed_mode(db)
    if not isinstance(video_id, str) or not video_id.strip():
        raise ValueError('Verified video ID required')
    try:
        cur = db.execute("UPDATE jarvis_uploads SET status='scheduled' WHERE id=%s AND status='uploading' AND video_id=%s", (row_id, video_id))
        count = cur.rowcount
    except Exception:
        raise RuntimeError('Ledger save failed; reconcile before retry') from None
    if count != 1:
        raise DuplicateOrBlocked('Unexpected state; reconcile first')

def mark_unknown(db, row_id):
    _require_committed_mode(db)
    try:
        cur = db.execute("UPDATE jarvis_uploads SET status='unknown' WHERE id=%s AND status='uploading'", (row_id,))
        count = cur.rowcount
    except Exception:
        raise RuntimeError('Ledger update failed; reconcile before retry') from None
    if count != 1:
        raise DuplicateOrBlocked('Unexpected state; reconcile first')

def current(db, row_id):
    try:
        row = db.execute('SELECT status,video_id FROM jarvis_uploads WHERE id=%s', (row_id,)).fetchone()
    except Exception:
        raise RuntimeError('Ledger read failed') from None
    if row is None:
        raise KeyError('Unknown upload')
    return row
