"""Opt-in local sandbox PG + fake OAuth/YouTube transport integration tests.

No external Google requests, no real media. Hardcoded Unix socket test DB only.
"""
import os
import sys
import subprocess
import tempfile
import threading
import unittest
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import postgres_ledger as pg
import schedule_pipeline as pipeline
import token_probe
import youtube_adapter as yt
from test_youtube_adapter import FakeGoogle
from test_ledger_probe import Reply

SOCKET = os.environ.get('JARVIS_SANDBOX_PG_SOCKET', '/tmp/jarvis-pg-socket')
if SOCKET != '/tmp/jarvis-pg-socket' and not SOCKET.startswith('/tmp/jarvis-offline-'):
    raise RuntimeError('Only a disposable local sandbox socket may be used')
DSN = 'host=' + SOCKET + ' port=56432 dbname=postgres user=' + os.environ.get('USER', 'user')

@unittest.skipUnless(os.environ.get('JARVIS_SANDBOX_PG_TEST') == '1', 'sandbox PostgreSQL test opt-in')
class FullChain(unittest.TestCase):
    def setUp(self):
        self.db = pg.connect(DSN); pg.initialize(self.db)
        self.temp = tempfile.TemporaryDirectory()
        self.media = Path(self.temp.name) / 'test.mp4'; self.media.write_bytes(b'fixture')
        self.now = datetime(2030,1,1,tzinfo=timezone.utc)
        self.channel = 'test-'+uuid.uuid4().hex
        self.google = FakeGoogle(self.now); self.google.channel = self.channel
        self.env = {'EXPECTED_CHANNEL_ID': self.channel, 'YT_CLIENT_ID':'fake',
                    'YT_CLIENT_SECRET':'fake', 'YT_REFRESH_TOKEN':'fake'}
        self.adapter = yt.YouTubeAdapter('fake-access', self.channel, self.google, now=lambda:self.now)
    def tearDown(self):
        self.db.close(); self.temp.cleanup()
    def fake_probe(self, env):
        def opener(req, timeout):
            if req.full_url == token_probe.OAUTH: return Reply({'access_token':'fake-access'})
            return Reply({'items':[{'id':self.channel}]})
        return token_probe.check(env, opener)
    def job(self, **kwargs):
        args=dict(db=self.db,video_path=self.media,topic_key='reviewed topic',publish_at=self.google.slot,
                  env=self.env,adapter=self.adapter,title='Approved test title',description='Fixture',
                  made_for_kids=False,synthetic_media=False,probe=self.fake_probe,now=self.now,
                  ledger_backend=pg)
        args.update(kwargs); return pipeline.run_with_youtube_adapter(**args)
    def test_real_database_and_mock_google_chain(self):
        r = self.job(); self.assertEqual(r['status'],'scheduled')
        self.assertEqual(pg.current(self.db,r['ledger_id']),('scheduled','video123'))
        with self.assertRaises(pg.DuplicateOrBlocked): self.job()
        self.assertEqual(sum(req.method=='POST' for req in self.google.requests),1)
    def test_bad_channel_stops_before_upload(self):
        self.google.channel = 'wrong'
        with self.assertRaises(pipeline.Blocked): self.job()
        self.assertEqual(sum(req.method=='POST' for req in self.google.requests),0)
        rows=self.db.execute('select status from jarvis_uploads where channel_id=%s',(self.channel,)).fetchall()
        self.assertEqual(rows,[('unknown',)])
    def test_timeout_holds_and_repeat_stopped(self):
        self.google.fail_put=True
        with self.assertRaises(pipeline.Blocked): self.job()
        with self.assertRaises(pg.DuplicateOrBlocked): self.job()
        self.assertEqual(sum(req.method=='POST' for req in self.google.requests),1)
        rows=self.db.execute('select status from jarvis_uploads where channel_id=%s',(self.channel,)).fetchall()
        self.assertEqual(rows,[('unknown',)])
    def test_two_full_workers_only_one_upload_initiation(self):
        barrier = threading.Barrier(2); outcomes = []; lock = threading.Lock()
        def probe(env):
            result = self.fake_probe(env)
            barrier.wait(timeout=10)
            return result
        def worker():
            db = pg.connect(DSN)
            try:
                try:
                    self.job(db=db, probe=probe)
                    value = 'scheduled'
                except pg.DuplicateOrBlocked:
                    value = 'blocked'
                with lock: outcomes.append(value)
            finally:
                db.close()
        threads = [threading.Thread(target=worker) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=15)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertCountEqual(outcomes, ['scheduled', 'blocked'])
        self.assertEqual(sum(req.method=='POST' for req in self.google.requests), 1)

    def test_real_child_process_crash_preserves_duplicate_hold(self):
        child = r"""
import os, sys
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.getcwd(), 'scripts'))
import postgres_ledger as pg, schedule_pipeline as pipeline
sock = os.environ['JARVIS_SANDBOX_PG_SOCKET']
if not sock.startswith('/tmp/jarvis-offline-'):
    raise SystemExit(10)
dsn = 'host=' + sock + ' port=56432 dbname=postgres user=' + os.environ.get('USER', 'user')
db = pg.connect(dsn)
def fake_upload(path, slot):
    os._exit(23)
pipeline.run_one(db=db, video_path=os.environ['FIXTURE_MEDIA'], topic_key='hard crash topic',
    publish_at=os.environ['FIXTURE_SLOT'], env={'EXPECTED_CHANNEL_ID':os.environ['FIXTURE_CHANNEL']},
    upload=fake_upload, verify=lambda *_:True, probe=lambda _: 'MATCH',
    now=datetime(2030,1,1,tzinfo=timezone.utc), ledger_backend=pg)
"""
        env = os.environ.copy()
        env.update(FIXTURE_MEDIA=str(self.media), FIXTURE_SLOT=self.google.slot, FIXTURE_CHANNEL=self.channel)
        result = subprocess.run([sys.executable, '-c', child], cwd=ROOT, env=env, timeout=20, capture_output=True)
        self.assertEqual(result.returncode, 23)
        self.db.close(); self.db = pg.connect(DSN)
        rows = self.db.execute('SELECT status FROM jarvis_uploads WHERE channel_id=%s', (self.channel,)).fetchall()
        self.assertEqual(rows, [('uploading',)])
        attempts = []
        with self.assertRaises(pg.DuplicateOrBlocked):
            pipeline.run_one(db=self.db, video_path=self.media, topic_key='hard crash topic',
                publish_at=self.google.slot, env=self.env, upload=lambda *_: attempts.append(1),
                verify=lambda *_: True, probe=self.fake_probe, now=self.now, ledger_backend=pg)
        self.assertEqual(attempts, [])

    def test_child_exit_after_id_persisted_retains_id_and_blocks_retry(self):
        child = r"""
import os, sys
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.getcwd(), 'scripts'))
import postgres_ledger as pg, schedule_pipeline as pipeline
sock = os.environ['JARVIS_SANDBOX_PG_SOCKET']
if not sock.startswith('/tmp/jarvis-offline-'):
    raise SystemExit(10)
dsn = 'host=' + sock + ' port=56432 dbname=postgres user=' + os.environ.get('USER', 'user')
db = pg.connect(dsn)
def crash_verify(video_id, slot):
    os._exit(24)
pipeline.run_one(db=db, video_path=os.environ['FIXTURE_MEDIA'], topic_key='id crash topic',
    publish_at=os.environ['FIXTURE_SLOT'], env={'EXPECTED_CHANNEL_ID':os.environ['FIXTURE_CHANNEL']},
    upload=lambda *_: 'fixture-video-id', verify=crash_verify, probe=lambda _: 'MATCH',
    now=datetime(2030,1,1,tzinfo=timezone.utc), ledger_backend=pg)
"""
        env = os.environ.copy()
        env.update(FIXTURE_MEDIA=str(self.media), FIXTURE_SLOT=self.google.slot, FIXTURE_CHANNEL=self.channel)
        result = subprocess.run([sys.executable, '-c', child], cwd=ROOT, env=env, timeout=20, capture_output=True)
        self.assertEqual(result.returncode, 24)
        self.db.close(); self.db = pg.connect(DSN)
        rows = self.db.execute('SELECT status, video_id FROM jarvis_uploads WHERE channel_id=%s', (self.channel,)).fetchall()
        self.assertEqual(rows, [('uploading', 'fixture-video-id')])
        attempts = []
        with self.assertRaises(pg.DuplicateOrBlocked):
            pipeline.run_one(db=self.db, video_path=self.media, topic_key='id crash topic',
                publish_at=self.google.slot, env=self.env, upload=lambda *_: attempts.append(1),
                verify=lambda *_: True, probe=self.fake_probe, now=self.now, ledger_backend=pg)
        self.assertEqual(attempts, [])

    def test_process_exit_after_remote_acceptance_holds_claim(self):
        calls = []
        def upload(path, slot):
            calls.append('remote accepted, response lost')
            raise SystemExit('simulated abrupt termination')
        def run():
            return pipeline.run_one(db=self.db, video_path=self.media, topic_key='crash topic',
                publish_at=self.google.slot, env=self.env, upload=upload,
                verify=lambda *_: True, probe=self.fake_probe, now=self.now, ledger_backend=pg)
        with self.assertRaises(SystemExit):
            run()
        self.db.close()
        self.db = pg.connect(DSN)
        rows = self.db.execute('select status from jarvis_uploads where channel_id=%s', (self.channel,)).fetchall()
        self.assertEqual(rows, [('uploading',)])
        with self.assertRaises(pg.DuplicateOrBlocked):
            run()
        self.assertEqual(len(calls), 1)

    def test_verification_failure_blocks_repeat(self):
        self.google.privacy='public'
        with self.assertRaises(pipeline.Blocked): self.job()
        with self.assertRaises(pg.DuplicateOrBlocked): self.job()
        self.assertEqual(sum(req.method=='POST' for req in self.google.requests),1)
        rows=self.db.execute('select status from jarvis_uploads where channel_id=%s',(self.channel,)).fetchall()
        self.assertEqual(rows,[('unknown',)])

if __name__ == '__main__': unittest.main()
