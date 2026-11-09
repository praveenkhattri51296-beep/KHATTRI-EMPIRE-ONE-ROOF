import sys
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import postgres_ledger as pg
import schedule_pipeline as pipeline

class Cursor:
    def __init__(self, row=None, rowcount=1): self._row=row; self.rowcount=rowcount
    def fetchone(self): return self._row

class FakeDb:
    autocommit = True
    def __init__(self): self.calls=[]; self.answer=Cursor((42,),1); self.fail=None
    def execute(self, statement, params=()):
        self.calls.append((statement,params))
        if self.fail: raise self.fail
        return self.answer

class Duplicate(Exception): sqlstate='23505'

class TestPostgresAdapter(unittest.TestCase):
    def setUp(self): self.db=FakeDb()
    def test_prepare_uses_bound_parameters_and_normalizes(self):
        self.assertEqual(pg.prepare(self.db,'UC1','a'*64,' Test   TOPIC ','2030'),42)
        sql,values=self.db.calls[0]; self.assertIn('%s',sql); self.assertEqual(values[2],'test topic')
    def test_duplicate_classification(self):
        self.db.fail=Duplicate('not for display')
        with self.assertRaises(pg.DuplicateOrBlocked): pg.prepare(self.db,'UC1','a'*64,'topic','2030')
    def test_conflict_without_database_error(self):
        self.db.answer=Cursor(None,0)
        with self.assertRaises(pg.DuplicateOrBlocked): pg.prepare(self.db,'UC1','a'*64,'topic','2030')
        self.assertIn('ON CONFLICT DO NOTHING',self.db.calls[0][0])
    def test_db_exception_sanitized(self):
        self.db.fail=RuntimeError('PASSWORD_SHOULD_NOT_BE_SHOWN')
        with self.assertRaises(RuntimeError) as caught: pg.prepare(self.db,'UC1','a'*64,'topic','2030')
        self.assertNotIn('PASSWORD_SHOULD_NOT_BE_SHOWN',str(caught.exception))
    def test_autocommit_required_before_write(self):
        self.db.autocommit=False
        with self.assertRaises(RuntimeError): pg.start(self.db,42)
        self.assertEqual(self.db.calls,[])
    def test_start_is_compare_and_swap(self):
        self.db.answer=Cursor(rowcount=0)
        with self.assertRaises(pg.DuplicateOrBlocked): pg.start(self.db,42)
        self.assertIn("status='prepared'",self.db.calls[0][0])
    def test_record_video_id_requires_autocommit_and_compare_swap(self):
        pg.record_video_id(self.db, 42, 'vid-test')
        sql, params = self.db.calls[-1]
        self.assertIn("status='uploading'", sql)
        self.assertIn('video_id IS NULL', sql)
        self.assertEqual(params, ('vid-test', 42))
        self.db.answer = Cursor(rowcount=0)
        with self.assertRaises(pg.DuplicateOrBlocked): pg.record_video_id(self.db, 42, 'vid-test')
        self.db.autocommit = False
        with self.assertRaises(RuntimeError): pg.record_video_id(self.db, 42, 'vid-test')

    def test_claim_failure_stops_pipeline_before_upload(self):
        self.db.fail=RuntimeError('db unavailable')
        with tempfile.TemporaryDirectory() as td:
            video=Path(td)/'v.mp4';video.write_bytes(b'video')
            now=datetime(2030,1,1,tzinfo=timezone.utc); upload=Mock()
            with self.assertRaises(RuntimeError):
                pipeline.run_one(db=self.db,video_path=video,topic_key='topic',
                    publish_at=(now+timedelta(hours=1)).isoformat(),env={'EXPECTED_CHANNEL_ID':'UC1'},
                    upload=upload,verify=Mock(),probe=lambda _: 'MATCH',now=now,ledger_backend=pg)
            upload.assert_not_called()

if __name__ == '__main__': unittest.main()
