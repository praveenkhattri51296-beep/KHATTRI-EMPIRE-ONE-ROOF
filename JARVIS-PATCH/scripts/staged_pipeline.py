"""Staged wiring: Dropbox revision → ledger → YouTube adapter.

Not a production entry point. No automatic trigger. Caller owns authorization,
reviewed manifest and durable ledger. A bounded Linux sealed snapshot is used
for upload; real runner memory limits and integration remain release blockers.
"""
import os
import dropbox_media
import immutable_media
import schedule_pipeline
import token_probe

def run_one(*, db, ledger_backend, dropbox_token, revision, expected_sha256, expected_size,
            staging_dir, max_snapshot_bytes, topic_key, publish_at, env, adapter, title, description,
            made_for_kids, synthetic_media, probe=token_probe.check, opener=dropbox_media.default_open, now=None):
    if (type(max_snapshot_bytes) is not int or type(expected_size) is not int or
            max_snapshot_bytes <= 0 or expected_size <= 0 or expected_size > max_snapshot_bytes):
        raise schedule_pipeline.Blocked('Approved snapshot size exceeds configured limit')
    schedule_pipeline.parse_future(publish_at, now)
    if not env.get('EXPECTED_CHANNEL_ID') or adapter.expected_channel_id != env['EXPECTED_CHANNEL_ID'].strip():
        raise schedule_pipeline.Blocked('Expected channel mismatch')
    if probe(env) != 'MATCH':
        raise schedule_pipeline.Blocked('Token or channel not verified')
    staged = dropbox_media.stage_revision(token=dropbox_token, revision=revision,
        expected_sha256=expected_sha256, expected_size=expected_size,
        staging_dir=staging_dir, opener=opener)
    try:
        with immutable_media.snapshot(staged, expected_sha256=expected_sha256,
                expected_size=expected_size, max_bytes=max_snapshot_bytes) as sealed:
            return schedule_pipeline.run_with_youtube_adapter(db=db, ledger_backend=ledger_backend,
                video_path=sealed, topic_key=topic_key, publish_at=publish_at, env=env,
                adapter=adapter, title=title, description=description, made_for_kids=made_for_kids,
                synthetic_media=synthetic_media, probe=probe, now=now)
    finally:
        try:
            os.unlink(staged)  # this run's verified temporary staging file only
        except OSError:
            pass
