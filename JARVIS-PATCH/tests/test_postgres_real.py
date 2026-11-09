"""Opt-in real PostgreSQL tests against disposable sandbox Unix socket only.

Run: JARVIS_SANDBOX_PG_TEST=1 PYTHONPATH=/tmp/jarvis-pg-driver python3 -m unittest discover -s tests -p test_postgres_real.py -v
Never use this test on user or production databases. Creates rows; sandbox database
must be discarded after testing.
"""
import os
import sys
import tempfile
import threading
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import postgres_ledger as pg
import schedule_pipeline as pipeline

SOCKET = os.environ.get('JARVIS_SANDBOX_PG_SOCKET', '/tmp/jarvis-pg-socket')
if SOCKET != '/tmp/jarvis-pg-socket' and not SOCKET.startswith('/tmp/jarvis-offline-'):
    raise RuntimeError('Only a disposable local sandbox socket may be used')
DSN = 'host=' + SOCKET + ' port=56432 dbname=postgres user=' + os.environ.get('USER', 'user')

@unittest.skipUnless(os.environ.get('JARVIS_SANDBOX_PG_TEST') == '1', 'real database sandbox test is opt-in')
class RealPostgres(unittest.TestCase):
    def setUp(self):
        self.db=pg.connect(DSN); pg.initialize(self.db); self.channel='test-'+uuid.uuid4().hex
    def tearDown(self): self.db.close()
    def test_reopen_and_duplicate_block(self):
        row=pg.prepare(self.db,self.channel,'a'*64,'one topic','2099-01-01T00:00:00Z')
        pg.start(self.db,row); self.db.close(); self.db=pg.connect(DSN)
        self.assertEqual(pg.current(self.db,row),('uploading',None))
        with self.assertRaises(pg.DuplicateOrBlocked): pg.start(self.db,row)
        with self.assertRaises(pg.DuplicateOrBlocked): pg.prepare(self.db,self.channel,'a'*64,'different topic','2099')
        with self.assertRaises(pg.DuplicateOrBlocked): pg.prepare(self.db,self.channel,'b'*64,'ONE   TOPIC','2099')
    def test_schedule_requires_previously_recorded_matching_id(self):
        row = pg.prepare(self.db, self.channel, 'e'*64, 'id match topic', '2099')
        pg.start(self.db, row)
        with self.assertRaises(pg.DuplicateOrBlocked): pg.scheduled(self.db, row, 'video-a')
        pg.record_video_id(self.db, row, 'video-a')
        with self.assertRaises(pg.DuplicateOrBlocked): pg.scheduled(self.db, row, 'video-b')
        self.assertEqual(pg.current(self.db, row), ('uploading', 'video-a'))
        pg.scheduled(self.db, row, 'video-a')
        self.assertEqual(pg.current(self.db, row), ('scheduled', 'video-a'))

    def test_simultaneous_inserts_one_winner(self):
        barrier=threading.Barrier(8); outcome=[]; lock=threading.Lock()
        def worker():
            conn=pg.connect(DSN)
            try:
                barrier.wait(timeout=10)
                try: pg.prepare(conn,self.channel,'c'*64,'shared topic','2099'); result='ok'
                except pg.DuplicateOrBlocked: result='blocked'
                with lock: outcome.append(result)
            finally: conn.close()
        threads=[threading.Thread(target=worker) for _ in range(8)]
        for t in threads:t.start()
        for t in threads:t.join(timeout=20)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(outcome.count('ok'),1);self.assertEqual(outcome.count('blocked'),7)
    def test_simultaneous_claims_one_winner(self):
        row=pg.prepare(self.db,self.channel,'d'*64,'claim topic','2099')
        barrier=threading.Barrier(6); outcome=[]; lock=threading.Lock()
        def worker():
            conn=pg.connect(DSN)
            try:
                barrier.wait(timeout=10)
                try: pg.start(conn,row); result='ok'
                except pg.DuplicateOrBlocked: result='blocked'
                with lock:outcome.append(result)
            finally:conn.close()
        threads=[threading.Thread(target=worker) for _ in range(6)]
        for t in threads:t.start()
        for t in threads:t.join(timeout=20)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(outcome.count('ok'),1);self.assertEqual(outcome.count('blocked'),5)
    def test_timeout_marks_unknown_blocks_retry(self):
        now=datetime(2030,1,1,tzinfo=timezone.utc); slot=(now+timedelta(hours=1)).isoformat()
        with tempfile.TemporaryDirectory() as td:
            media=Path(td)/'v.mp4';media.write_bytes(b'fake test media')
            upload=Mock(side_effect=TimeoutError('uncertain'))
            args=dict(db=self.db,video_path=media,topic_key='failure test',publish_at=slot,
                      env={'EXPECTED_CHANNEL_ID':self.channel},upload=upload,verify=Mock(),
                      probe=lambda _: 'MATCH',now=now,ledger_backend=pg)
            with self.assertRaises(pipeline.Blocked):pipeline.run_one(**args)
            with self.assertRaises(pg.DuplicateOrBlocked):pipeline.run_one(**args)
            self.assertEqual(upload.call_count,1)
            row=self.db.execute('SELECT status FROM jarvis_uploads WHERE channel_id=%s',(self.channel,)).fetchone()
            self.assertEqual(row[0],'unknown')

if __name__ == '__main__': unittest.main()
