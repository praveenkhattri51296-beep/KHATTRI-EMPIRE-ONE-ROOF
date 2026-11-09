import importlib.util
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); return mod

class TestLedger(unittest.TestCase):
    def setUp(self):
        self.m = load('ledger'); self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'ledger.sqlite'; self.db = self.m.connect(self.path)
    def tearDown(self):
        self.db.close(); self.tmp.cleanup()
    def test_duplicate_hash_and_topic_rejected_across_connections(self):
        row = self.m.prepare(self.db, 'channel-A', 'a' * 64, 'My topic', '2099-01-01T00:00:00Z')
        db2 = self.m.connect(self.path)
        with self.assertRaises(self.m.DuplicateOrBlocked):
            self.m.prepare(db2, 'channel-A', 'a' * 64, 'other topic', '2099-01-01T00:00:00Z')
        with self.assertRaises(self.m.DuplicateOrBlocked):
            self.m.prepare(db2, 'channel-A', 'b' * 64, '  MY   TOPIC ', '2099-01-01T00:00:00Z')
        db2.close(); self.assertEqual(self.m.current(self.db, row)[0], 'prepared')
    def test_crash_and_ambiguous_outcome_never_retry(self):
        row = self.m.prepare(self.db, 'channel-A', 'a'*64, 'topic', '2099-01-01T00:00:00Z')
        self.m.start(self.db, row); db2 = self.m.connect(self.path)
        with self.assertRaises(self.m.DuplicateOrBlocked): self.m.start(db2, row)
        self.m.mark_unknown(db2, row)
        with self.assertRaises(self.m.DuplicateOrBlocked): self.m.start(db2, row)
        db2.close()
    def test_requires_video_id_and_valid_transition(self):
        row = self.m.prepare(self.db, 'channel-A', 'a'*64, 'topic', '2099-01-01T00:00:00Z')
        self.m.start(self.db, row)
        with self.assertRaises(ValueError): self.m.scheduled(self.db, row, '')
        with self.assertRaises(self.m.DuplicateOrBlocked): self.m.scheduled(self.db, row, 'video123')
        self.m.record_video_id(self.db, row, 'video123')
        with self.assertRaises(self.m.DuplicateOrBlocked): self.m.scheduled(self.db, row, 'different')
        self.assertEqual(self.m.current(self.db, row), ('uploading', 'video123'))
        self.m.scheduled(self.db, row, 'video123')
        self.assertEqual(self.m.current(self.db, row), ('scheduled', 'video123'))
    def test_parallel_claims_one_winner(self):
        row = self.m.prepare(self.db, 'channel-A', 'a'*64, 'topic', '2099-01-01T00:00:00Z')
        result=[]
        def claim():
            db=self.m.connect(self.path)
            try: self.m.start(db,row); result.append('ok')
            except self.m.DuplicateOrBlocked: result.append('blocked')
            finally: db.close()
        threads=[threading.Thread(target=claim) for _ in range(2)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertCountEqual(result,['ok','blocked'])

class Reply(io.BytesIO):
    def __init__(self, obj): super().__init__(json.dumps(obj).encode()); self.status = 200
    def __enter__(self): return self
    def __exit__(self, *args): self.close()

class TestProbe(unittest.TestCase):
    def setUp(self):
        self.m = load('token_probe')
        self.env = {'YT_CLIENT_ID':'dummy-id','YT_CLIENT_SECRET':'dummy-secret',
                    'YT_REFRESH_TOKEN':'dummy-token','EXPECTED_CHANNEL_ID':'UC-right'}
    def opener(self, channel):
        def run(req, timeout):
            return Reply({'access_token':'dummy-access'}) if req.full_url == self.m.OAUTH else Reply({'items':[{'id':channel}]})
        return run
    def test_exact_channel(self):
        self.assertEqual(self.m.check(self.env, self.opener('UC-right')), 'MATCH')
        self.assertEqual(self.m.check(self.env, self.opener('UC-wrong')), 'WRONG_CHANNEL')
    def test_missing_config(self): self.assertEqual(self.m.check({}, self.opener('x')), 'MISSING_CONFIG')
    def test_network_error_unknown(self):
        def fail(*a, **kw): raise OSError('network error, no secrets in output')
        self.assertEqual(self.m.check(self.env, fail), 'UNKNOWN')

if __name__ == '__main__': unittest.main()
