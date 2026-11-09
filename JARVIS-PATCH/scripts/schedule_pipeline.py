#!/usr/bin/env python3
"""Fail-closed coordinator for a single scheduled upload.

Development scaffold, NOT production. An operator must supply a genuinely durable,
shared, correctly locking ledger and independently test the real YouTube adapter.
The command-line entry point refuses live uploads. No video data or secrets logged.
"""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import ledger
import token_probe

class Blocked(Exception):
    pass

def parse_future(value, now=None):
    if not isinstance(value, str):
        raise Blocked('publishAt must be text')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise Blocked('invalid publishAt') from exc
    now = now or datetime.now(timezone.utc)
    if date.tzinfo is None or date.utcoffset() is None:
        raise Blocked('publishAt must include timezone')
    utc = date.astimezone(timezone.utc)
    # Have a margin for processing; no expired/due-soon slots are auto-published.
    if utc <= now.astimezone(timezone.utc) + timedelta(minutes=15):
        raise Blocked('publishAt must be at least 15 minutes in the future')
    return utc.isoformat().replace('+00:00', 'Z')

def run_one(*, db, video_path, topic_key, publish_at, env, upload, verify, probe=token_probe.check, now=None, ledger_backend=ledger):
    """Testable orchestration. upload and verify must be supplied by caller.

    Upload signature (Path, UTC timestamp) -> returned YouTube video ID. Verify
    signature (video ID, UTC timestamp) -> bool. No automatic retry after start.
    Exceptions or unverifiable results mark the item unknown and require review.
    This function cannot guarantee idempotence against pre-existing YouTube videos.
    """
    channel_id = env.get('EXPECTED_CHANNEL_ID', '').strip()
    if not channel_id or not topic_key or not topic_key.strip():
        raise Blocked('channel ID and topic key required')
    path = Path(video_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise Blocked('video missing or empty')
    slot = parse_future(publish_at, now)
    if probe(env) != 'MATCH':
        raise Blocked('token or channel not verified')
    digest = ledger_backend.fingerprint(path)
    row = ledger_backend.prepare(db, channel_id, digest, topic_key, slot)
    ledger_backend.start(db, row)  # persisted before network; crash leaves uploading blocked
    try:
        video_id = upload(path, slot)
        if not isinstance(video_id, str) or not video_id.strip():
            raise Blocked('upload response has no video ID')
        # Commit the returned ID before read-back; a crash or failed verification
        # leaves the upload blocked with evidence for manual reconciliation.
        ledger_backend.record_video_id(db, row, video_id)
        if verify(video_id, slot) is not True:
            raise Blocked('YouTube schedule verification failed')
        ledger_backend.scheduled(db, row, video_id)
    except Exception:
        # If another failure occurs while storing this state, the pre-existing
        # 'uploading' state is still blocking; no auto-retry.
        ledger_backend.mark_unknown(db, row)
        raise Blocked('upload outcome unknown; reconcile manually before retry') from None
    return {'ledger_id': row, 'video_id': video_id, 'publish_at': slot, 'status': 'scheduled'}

def run_with_youtube_adapter(*, db, video_path, topic_key, publish_at, env, adapter,
                             title, description, made_for_kids, synthetic_media,
                             probe=token_probe.check, now=None, ledger_backend=ledger):
    """Wire real adapter interface into coordinator. Still not production-enabled.

    Caller must supply a truly durable transactional ledger, an adapter with an
    already-obtained access token, and approved metadata. Timeout => unknown.
    """
    if adapter.expected_channel_id != env.get('EXPECTED_CHANNEL_ID', '').strip():
        raise Blocked('adapter and configured channel differ')
    def upload(path, slot):
        return adapter.upload_private_scheduled(
            path, title=title, description=description, publish_at=slot,
            made_for_kids=made_for_kids, synthetic_media=synthetic_media)
    def verify(video_id, slot):
        return adapter.verify_schedule(video_id, slot)
    return run_one(db=db, video_path=video_path, topic_key=topic_key, publish_at=publish_at,
                   env=env, upload=upload, verify=verify, probe=probe, now=now,
                   ledger_backend=ledger_backend)


def main():
    print('LIVE BLOCKED: durable shared state and live YouTube integration not tested.')
    return 2

if __name__ == '__main__':
    raise SystemExit(main())
