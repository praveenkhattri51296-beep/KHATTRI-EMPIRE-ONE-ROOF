"""Persistent local upload ledger. NOT a cross-machine/cloud lock.

Place SQLite on a genuinely durable filesystem with SQLite locking support; do not
use GitHub-hosted runner's ephemeral disk as the only state. Calls intentionally
never retry an upload after an ambiguous outcome without manual reconciliation.
"""
import hashlib
import sqlite3
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL,
    media_sha256 TEXT NOT NULL,
    topic_key TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('prepared','uploading','scheduled','unknown','cancelled')),
    publish_at TEXT NOT NULL,
    video_id TEXT,
    UNIQUE(channel_id, media_sha256),
    UNIQUE(channel_id, topic_key)
);
'''

class DuplicateOrBlocked(Exception):
    pass

def fingerprint(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def connect(path):
    # Caller chooses a durable location. Never infer that a path is durable.
    db = sqlite3.connect(str(Path(path)), timeout=30, isolation_level=None)
    db.execute('PRAGMA busy_timeout=30000')
    db.execute('PRAGMA synchronous=FULL')
    db.executescript(SCHEMA)
    return db

def prepare(db, channel_id, media_sha256, topic_key, publish_at):
    if not channel_id or not topic_key.strip() or len(media_sha256) != 64:
        raise ValueError('channel ID, topic key and SHA256 are required')
    topic_key = ' '.join(topic_key.casefold().split())
    db.execute('BEGIN IMMEDIATE')
    try:
        cur = db.execute('INSERT INTO uploads(channel_id,media_sha256,topic_key,status,publish_at) VALUES(?,?,?,?,?)',
                         (channel_id, media_sha256, topic_key, 'prepared', publish_at))
        db.execute('COMMIT')
        return cur.lastrowid
    except sqlite3.IntegrityError as exc:
        db.execute('ROLLBACK')
        raise DuplicateOrBlocked('Already recorded: media or topic; review ledger first') from exc
    except Exception:
        db.execute('ROLLBACK')
        raise

def start(db, row_id):
    # Commit BEFORE any upload request: a crash leaves this item blocked.
    cur = db.execute("UPDATE uploads SET status='uploading' WHERE id=? AND status='prepared'", (row_id,))
    if cur.rowcount != 1:
        raise DuplicateOrBlocked('Not in prepared state; do not retry automatically')

def record_video_id(db, row_id, video_id):
    if not isinstance(video_id, str) or not video_id.strip():
        raise ValueError('Video ID required')
    cur = db.execute("UPDATE uploads SET video_id=? WHERE id=? AND status='uploading' AND video_id IS NULL", (video_id, row_id))
    if cur.rowcount != 1:
        raise DuplicateOrBlocked('Unexpected state; reconcile first')

def scheduled(db, row_id, video_id):
    if not video_id or not video_id.strip():
        raise ValueError('A verified YouTube video ID is required')
    cur = db.execute("UPDATE uploads SET status='scheduled' WHERE id=? AND status='uploading' AND video_id=?", (row_id, video_id))
    if cur.rowcount != 1:
        raise DuplicateOrBlocked('Unexpected state; reconcile first')

def mark_unknown(db, row_id):
    cur = db.execute("UPDATE uploads SET status='unknown' WHERE id=? AND status='uploading'", (row_id,))
    if cur.rowcount != 1:
        raise DuplicateOrBlocked('Unexpected state; reconcile first')

def current(db, row_id):
    row = db.execute('SELECT status, video_id FROM uploads WHERE id=?', (row_id,)).fetchone()
    if row is None:
        raise KeyError('Unknown upload')
    return row
