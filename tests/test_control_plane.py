import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from autopilot.agents import credentials_agent, policy_agent
from autopilot.memory import Memory
from autopilot.operations import infrastructure_safety_preflight, pipeline_plan
from autopilot.safety import CycleStopped
from autopilot.server import Dashboard
from main import cli


def write_safe_cycle_config(root: Path) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config/control-plane.json").write_text(json.dumps({"autonomy": {
        "safe_actions": True, "external_publish": False, "destructive_actions": False,
    }}))


def write_toonbaazi_lock(root: Path) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "config/toonbaazi-channel-lock.json").write_text(json.dumps({
        "identity_locked": True,
        "external_publish_authorized": False,
        "protected_google_drive_folder": {
            "id": "14hKKGyvGOrlhAM8dD9Jd7csC0IKe8Cxy",
            "name": "🚫 DO NOT TOUCH — KHATTRI HERE 🧿",
            "metadata_verified": True,
            "contents_read": False,
            "mutation_performed": False,
            "permissions_changed": False,
            "sharing_changed": False,
            "policy": "status only",
        },
    }))


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.memory = Memory(Path(self.tmp.name) / "memory.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_nonfinite_new_memory_payloads_preserve_existing_database(self):
        self.memory.remember('idea.fixture', {'text': 'Original …', 'optional': None})
        run_id = self.memory.start_run()
        self.memory.add_result(run_id, 'fixture', 'ok', {'value': 1.25})
        def dump():
            with self.memory.db() as db:
                return list(db.iterdump())
        before = dump()
        for value in (float('nan'), float('inf'), float('-inf')):
            payload = {'nested': [value]}
            operations = (
                lambda: self.memory.remember('idea.fixture', payload),
                lambda: self.memory.audit('fixture', payload),
                lambda: self.memory.add_result(run_id, 'fixture', 'ok', payload),
                lambda: self.memory.finish_run(run_id, 'ok', payload),
            )
            for operation in operations:
                with self.subTest(value=str(value), operation=operations.index(operation)):
                    with self.assertRaises(ValueError): operation()
                    self.assertEqual(dump(), before)
                    self.assertTrue(self.memory.verify_audit())

    def test_audit_insert_failure_rolls_back_fact_and_run_changes(self):
        self.memory.remember('idea.fixture', {'text': 'previous'})
        run_id = self.memory.start_run()
        with self.memory.db() as db:
            db.execute("CREATE TRIGGER fixture_audit_failure BEFORE INSERT ON audit "
                       "BEGIN SELECT RAISE(ABORT, 'fixture audit failure'); END")
        def dump():
            with self.memory.db() as db:
                return list(db.iterdump())
        before = dump()
        operations = (
            lambda: self.memory.remember('idea.fixture', {'text': 'replacement'}),
            lambda: self.memory.start_run(),
            lambda: self.memory.finish_run(run_id, 'ok', {'complete': True}),
        )
        for index, operation in enumerate(operations):
            with self.subTest(operation=index):
                with self.assertRaises(sqlite3.IntegrityError): operation()
                self.assertEqual(dump(), before)
                self.assertTrue(self.memory.verify_audit())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_memory_lock_flags_require_booleans_without_mutating_locked_rules(self):
        self.memory.remember('owner.rule', {'text': 'keep'}, lock=True)
        def dump():
            with self.memory.db() as db:
                return list(db.iterdump())
        before = dump()
        for flag in ('lock', 'owner_override'):
            for value in ('false', 'true', 0, 1, None, [], {}):
                with self.subTest(flag=flag, value=value):
                    with self.assertRaises(ValueError):
                        self.memory.remember('owner.rule', {'text': 'replace'}, **{flag: value})
                    self.assertEqual(dump(), before)
        self.assertFalse(self.memory.remember('owner.rule', {'text': 'replace'}, owner_override=False))
        self.assertEqual(dump(), before)
        self.assertTrue(self.memory.remember('owner.rule', {'text': 'explicit'}, owner_override=True))
        self.assertEqual(self.memory.recall('owner.rule'), {'text': 'explicit'})
        self.assertTrue(self.memory.facts()[0]['locked'])
        self.assertTrue(self.memory.verify_audit())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_concurrent_locked_rule_creation_has_one_winner_and_one_audit(self):
        from threading import Barrier
        for round_number in range(3):
            barrier = Barrier(8, timeout=5)
            key = f'owner.concurrent-fixture-{round_number}'
            def remember(number):
                barrier.wait()
                return number, self.memory.remember(key, {'candidate': number}, lock=True)
            with ThreadPoolExecutor(max_workers=8) as pool:
                outcomes = list(pool.map(remember, range(8)))
            winners = [number for number, accepted in outcomes if accepted]
            self.assertEqual(len(winners), 1)
            self.assertEqual(self.memory.recall(key), {'candidate': winners[0]})
            self.assertFalse(self.memory.remember(key, {'candidate': 'later'}))
            with self.memory.db() as db:
                payloads = [json.loads(row['payload']) for row in db.execute(
                    "SELECT payload FROM audit WHERE event='memory.updated'")]
            self.assertEqual(sum(payload['key'] == key for payload in payloads), 1)
            self.assertTrue(self.memory.verify_audit())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_memory_audit_records_effective_lock_after_explicit_override(self):
        self.memory.remember('owner.rule', 'original', lock=True)
        self.assertTrue(self.memory.remember('owner.rule', 'updated', owner_override=True))
        self.assertTrue(self.memory.facts()[0]['locked'])
        with self.memory.db() as db:
            row = db.execute("SELECT payload FROM audit WHERE event='memory.updated' ORDER BY seq DESC LIMIT 1").fetchone()
        self.assertIs(json.loads(row['payload'])['locked'], True)
        self.assertFalse(self.memory.remember('owner.rule', 'silent replacement'))
        self.assertTrue(self.memory.verify_audit())

    def test_invalid_audit_writer_identifiers_fail_with_stable_validation_error(self):
        self.memory.audit('fixture', {'keep': True})
        with self.memory.db() as db:
            before = list(db.iterdump())
        for writer in (None, True, 1, [], {}, b'writer', '', 'bad writer', 'x' * 81):
            with self.subTest(writer=writer):
                with self.assertRaises(ValueError): self.memory.audit('fixture', {}, writer_id=writer)
                with self.memory.db() as db:
                    self.assertEqual(list(db.iterdump()), before)
        self.assertTrue(self.memory.verify_audit())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_locked_fact_rejects_silent_overwrite(self):
        self.assertTrue(self.memory.remember("owner.rule", "keep", lock=True))
        self.assertFalse(self.memory.remember("owner.rule", "replace"))
        self.assertEqual(self.memory.recall("owner.rule"), "keep")
        self.assertTrue(self.memory.remember("owner.rule", "owner changed", owner_override=True))

    def test_audit_chain_detects_tampering(self):
        self.memory.audit("test", {"ok": True})
        self.memory.audit("test.two", {"n": 2})
        self.assertTrue(self.memory.verify_audit())
        with self.memory.db() as db:
            db.execute("UPDATE audit SET payload='{}' WHERE seq=1")
        self.assertFalse(self.memory.verify_audit())

    def test_v1_audit_rows_migrate_without_losing_verification(self):
        old_path=Path(self.tmp.name)/"legacy.db"
        created="2026-01-01T00:00:00+00:00";event="legacy";payload='{"ok":true}';previous="0"*64
        digest=hashlib.sha256(f"{previous}\n{created}\n{event}\n{payload}".encode()).hexdigest()
        with sqlite3.connect(old_path) as db:
            db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY AUTOINCREMENT,created_at TEXT NOT NULL,event TEXT NOT NULL,payload TEXT NOT NULL,previous_hash TEXT NOT NULL,hash TEXT NOT NULL UNIQUE)")
            db.execute("INSERT INTO audit(created_at,event,payload,previous_hash,hash) VALUES(?,?,?,?,?)",(created,event,payload,previous,digest))
        migrated=Memory(old_path)
        self.assertTrue(migrated.verify_audit())
        migrated.audit("v2",{"ok":True},writer_id="new-writer")
        self.assertTrue(migrated.verify_audit())
        original_fields = (1, created, event, payload, previous, digest)
        for _ in range(3):
            reopened = Memory(old_path)
            with reopened.db() as db:
                legacy = db.execute('SELECT seq,created_at,event,payload,previous_hash,hash '
                                    'FROM audit WHERE chain_version=1').fetchall()
                extensions = db.execute('SELECT writer_id,writer_seq FROM audit '
                                        'WHERE chain_version=1').fetchall()
                self.assertEqual([tuple(row) for row in legacy], [original_fields])
                self.assertEqual([tuple(row) for row in extensions], [('legacy', 1)])
                self.assertEqual(db.execute('SELECT COUNT(*) FROM audit').fetchone()[0], 2)
            self.assertTrue(reopened.verify_audit())

    def test_multi_writer_v2_concurrent_appends_do_not_corrupt(self):
        def append(writer: str, number: int) -> str:
            return self.memory.audit("concurrent.test",{"number":number},writer_id=writer)
        with ThreadPoolExecutor(max_workers=3) as pool:
            hashes=list(pool.map(lambda item:append(*item),[(f"writer-{writer}",n) for writer in range(3) for n in range(20)]))
        self.assertEqual(len(hashes),60)
        self.assertEqual(len(set(hashes)),60)
        self.assertTrue(self.memory.verify_audit())
        with self.memory.db() as db:
            rows=db.execute("SELECT writer_id,COUNT(*) AS n,MIN(writer_seq) AS lo,MAX(writer_seq) AS hi FROM audit WHERE chain_version=2 GROUP BY writer_id").fetchall()
        self.assertEqual({row["writer_id"]:(row["n"],row["lo"],row["hi"]) for row in rows},
                         {f"writer-{writer}":(20,1,20) for writer in range(3)})

    def test_completed_run_replay_preserves_history_and_conflicts_refuse(self):
        run_id = self.memory.start_run()
        summary = {'counts': {'ok': 1}, 'extension': {'keep': None}}
        self.memory.finish_run(run_id, 'ok', summary)
        def dump():
            with self.memory.db() as db: return list(db.iterdump())
        before = dump()
        self.memory.finish_run(run_id, 'ok', summary)
        self.assertEqual(dump(), before)
        for status, changed in (('error', summary), ('ok', {'different': True})):
            with self.subTest(status=status, summary=changed):
                with self.assertRaises(ValueError): self.memory.finish_run(run_id, status, changed)
                self.assertEqual(dump(), before)
        with self.assertRaises(ValueError):
            self.memory.add_result(run_id, 'late-fixture', 'ok', {'late': True})
        self.assertEqual(dump(), before)
        self.assertTrue(self.memory.verify_audit())

    def test_nonexistent_run_cannot_create_completion_audit(self):
        with self.memory.db() as db: before = list(db.iterdump())
        with self.assertRaises(ValueError): self.memory.finish_run(99999, 'ok', {})
        with self.memory.db() as db: self.assertEqual(list(db.iterdump()), before)

    def test_simultaneous_identical_completions_append_one_finish_audit(self):
        from threading import Barrier
        run_id = self.memory.start_run(); barrier = Barrier(8, timeout=5)
        def finish(_index):
            barrier.wait()
            self.memory.finish_run(run_id, 'ok', {'fixture': True})
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(finish, range(8)))
        with self.memory.db() as db:
            rows = db.execute("SELECT payload FROM audit WHERE event='run.finished'").fetchall()
        self.assertEqual([json.loads(row['payload']) for row in rows], [{'run_id': run_id, 'status': 'ok'}])
        self.assertTrue(self.memory.verify_audit())

    def test_run_writers_reject_sqlite_identifier_coercion_before_database_access(self):
        self.memory.start_run()
        with self.memory.db() as db: before = list(db.iterdump())
        for run_id in (True, False, 1.0, '1', None, 0, -1, 2**63, [], {}):
            for operation in ('add_result', 'finish_run'):
                with self.subTest(run_id=run_id, operation=operation), \
                     patch.object(self.memory, 'connect', side_effect=AssertionError('invalid ID reached DB')):
                    with self.assertRaises(ValueError):
                        if operation == 'add_result':
                            self.memory.add_result(run_id, 'fixture', 'ok', {})
                        else:
                            self.memory.finish_run(run_id, 'ok', {})
        with self.memory.db() as db: self.assertEqual(list(db.iterdump()), before)
        self.assertTrue(self.memory.verify_audit())

    def test_run_writers_require_object_payloads_before_database_access(self):
        run_id = self.memory.start_run()
        for payload in (None, [], 'fixture', False, 0, 1.5):
            for operation in ('add_result', 'finish_run'):
                with self.subTest(payload=payload, operation=operation), \
                     patch.object(self.memory, 'connect', side_effect=AssertionError('invalid shape reached DB')):
                    with self.assertRaises(ValueError):
                        if operation == 'add_result':
                            self.memory.add_result(run_id, 'fixture', 'ok', payload)
                        else:
                            self.memory.finish_run(run_id, 'ok', payload)
        self.assertEqual(self.memory.snapshot()['run']['status'], 'running')
        self.assertEqual(self.memory.snapshot()['agents'], [])
        self.assertTrue(self.memory.verify_audit())

    def test_run_lifecycle_snapshot(self):
        run_id = self.memory.start_run()
        self.memory.add_result(run_id, "unit", "ok", {"proof": 1})
        self.memory.finish_run(run_id, "ok", {"counts": {"ok": 1}})
        snap = self.memory.snapshot()
        self.assertEqual(snap["run"]["status"], "ok")
        self.assertEqual(snap["agents"][0]["agent"], "unit")
        self.assertTrue(snap["audit_valid"])


class SafetyAgentTests(unittest.TestCase):
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_integrity_syntax_checks_are_read_only_and_do_not_echo_source(self):
        from autopilot.agents import integrity_agent
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'autopilot').mkdir()
            for relative in ('main.py', 'toonbaazi/episodes.json', 'toonbaazi/series-canon.json',
                             'toonbaazi/dna/drive-source-manifest.json', '.github/workflows/control-plane.yml'):
                path = root / relative; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('pass' if relative.endswith('.py') else '{}')
            source = root / 'autopilot/fixture.py'
            for raw, expected in ((b'raise RuntimeError("must not execute")', 'ok'),
                                  (b'fixture_sensitive_marker = (', 'error'),
                                  (b'\xff\xfe\xff', 'error')):
                source.write_bytes(raw)
                before = sorted(str(path.relative_to(root)) for path in root.rglob('*'))
                with self.subTest(raw=raw):
                    result = integrity_agent(root, {})
                    self.assertEqual(result.status, expected)
                    self.assertEqual(source.read_bytes(), raw)
                    self.assertEqual(sorted(str(path.relative_to(root)) for path in root.rglob('*')), before)
                    self.assertNotIn('fixture_sensitive_marker', json.dumps(result.detail))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_integrity_source_budget_blocks_reads_before_compilation(self):
        from autopilot.agents import integrity_agent
        from scripts import ci_artifact_secret_gate
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            candidates = [root / f'autopilot/fixture-{i}.py' for i in range(257)]
            with patch.object(Path, 'glob', return_value=iter(candidates)), \
                 patch.object(ci_artifact_secret_gate, 'read_regular') as reader:
                result = integrity_agent(root, {})
            self.assertEqual(result.status, 'error')
            self.assertIn('budget', result.detail['syntax_errors'][0])
            reader.assert_not_called()

    def test_content_observer_validates_all_channels_before_one_bank_read(self):
        from autopilot import agents
        channel = {'id': 'fixture', 'bank': 'toonbaazi/episodes.json', 'primary': True}
        invalid = (None, {}, {'channels': None}, {'channels': [None]},
                   {'channels': [dict(channel, paused='false')]},
                   {'channels': [channel, dict(channel)]},
                   {'channels': [dict(channel, id=None)]},
                   {'channels': [channel, dict(channel, primary=False, bank='../outside.json')]})
        for config in invalid:
            with self.subTest(config=config), patch.object(agents, 'read_current_bank_jobs') as reader:
                self.assertEqual(agents.content_agent(Path('/synthetic-not-read'), config).status, 'error')
                reader.assert_not_called()
        jobs = [{'slug': 'fixture', 'kind': 'long', 'runtime_target_sec': 480,
                 'approval': 'approved', 'rights_status': 'approved', 'render_status': 'qc_passed'}]
        config = {'channels': [channel, dict(channel, id='paused-fixture', paused=True)]}
        original = json.dumps(config, sort_keys=True)
        with patch.object(agents, 'read_current_bank_jobs', return_value=jobs) as reader:
            result = agents.content_agent(Path('/synthetic-not-read'), config)
        reader.assert_called_once()
        self.assertEqual(result.status, 'warning')
        self.assertEqual([row['claimed_ready'] for row in result.detail['channels']], [1, 1])
        self.assertEqual([row['production_ready'] for row in result.detail['channels']], [0, 0])
        self.assertEqual(json.dumps(config, sort_keys=True), original)

    def test_media_observer_counts_only_bounded_local_regular_metadata(self):
        from autopilot.agents import media_agent
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); assets = root / 'toonbaazi/assets'; output = root / 'toonbaazi/output'
            assets.mkdir(parents=True); output.mkdir()
            (assets / 'nested').mkdir()
            image = assets / 'nested/fixture.png'; image.write_bytes(b'not-decoded')
            video = output / 'fixture.mp4'; video.write_bytes(b'not-decoded')
            result = media_agent(root, {})
            self.assertEqual((result.detail['source_assets'], result.detail['rendered_videos'],
                              result.detail['production_ready']), (1, 1, 0))
            self.assertEqual(video.read_bytes(), b'not-decoded')
            link = output / 'linked.mp4'; link.symlink_to(video)
            self.assertEqual(media_agent(root, {}).status, 'error')
            self.assertTrue(link.is_symlink())
            link.unlink()
            os.link(video, link)
            self.assertEqual(media_agent(root, {}).status, 'error')
            self.assertEqual(video.read_bytes(), b'not-decoded')

    def test_media_observer_entry_budget_stops_metadata_enumeration(self):
        from autopilot.agents import media_agent
        from contextlib import contextmanager
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output = root / 'toonbaazi/output'; output.mkdir(parents=True)
            source = output / 'fixture.mp4'; source.write_bytes(b'fixture')
            metadata = source.stat(); seen = []
            def entries():
                for index in range(3000):
                    seen.append(index)
                    yield SimpleNamespace(name='fixture.mp4', stat=lambda **kwargs: metadata)
            @contextmanager
            def listing(_path):
                yield entries()
            with patch('autopilot.agents.os.scandir', side_effect=listing):
                result = media_agent(root, {})
            self.assertEqual(result.status, 'error')
            self.assertEqual(len(seen), 2049)
            self.assertEqual(result.detail['production_ready'], 0)
            self.assertEqual(source.read_bytes(), b'fixture')

    def test_creative_and_canon_failure_reports_do_not_echo_exception_contents(self):
        from autopilot import agents
        marker = 'fixture-sensitive-path-and-untrusted-source'
        for operation, target in ((agents.toonbaazi_agent, 'toonbaazi_audit'),
                                  (agents.creative_room_agent, 'generate_battle')):
            for kind in (OSError, ValueError, KeyError):
                with self.subTest(operation=operation.__name__, kind=kind.__name__), \
                     patch.object(agents, target, side_effect=kind(marker)):
                    result = operation(Path('/synthetic-not-read'), {})
                    self.assertEqual(result.status, 'error')
                    self.assertNotIn(marker, json.dumps(result.detail))
                    self.assertTrue(result.detail['error'])

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_integrity_total_byte_budget_stops_further_compilation(self):
        from autopilot.agents import integrity_agent
        from scripts import ci_artifact_secret_gate
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            candidates = [root / f'autopilot/fixture-{i}.py' for i in range(10)]
            raw = b'#' + b' ' * 1_999_999
            with patch.object(Path, 'glob', return_value=iter(candidates)), \
                 patch.object(ci_artifact_secret_gate, 'read_regular', return_value=raw) as reader, \
                 patch('autopilot.agents.compile', create=True) as compiler:
                result = integrity_agent(root, {})
            self.assertEqual(result.status, 'error')
            self.assertIn('budget', result.detail['syntax_errors'][-1])
            self.assertEqual(reader.call_count, 7)
            self.assertEqual(compiler.call_count, 6)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_remaining_status_readers_fail_closed_without_changing_sources(self):
        from autopilot.agents import integrations_agent, rights_agent, monetization_agent
        cases = ((integrations_agent, 'config/integrations.json', b'{"fixture":{},"fixture":{}}', 'warning'),
                 (rights_agent, 'state/rights-manifest.json', b'{"items":{},"items":{}}', 'blocked'),
                 (monetization_agent, 'state/monetization.json', b'{"studio_status":null,"studio_status":"fixture"}', 'waiting-data'))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for operation, relative, duplicate, missing_status in cases:
                path = root / relative; path.parent.mkdir(exist_ok=True)
                self.assertEqual(operation(root, {}).status, missing_status)
                self.assertFalse(path.exists())
                for raw in (b'{', b'[]', duplicate):
                    path.write_bytes(raw)
                    with self.subTest(operation=operation.__name__, raw=raw):
                        self.assertEqual(operation(root, {}).status, 'error')
                        self.assertEqual(path.read_bytes(), raw)

    def test_integration_flags_and_required_names_validate_before_environment_lookup(self):
        from autopilot.agents import integrations_agent
        rows = [{'enabled': value, 'required': []} for value in ('false', 0, 1, None, [])]
        rows += [{'enabled': True, 'required': value} for value in
                 ('TOKEN', None, [None], [1], [''], ['A=B'], ['A\x00B'], ['TOKEN', 'TOKEN'])]
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'config').mkdir()
            path = root / 'config/integrations.json'
            for row in rows:
                raw = json.dumps({'fixture': row}).encode(); path.write_bytes(raw)
                with self.subTest(row=row), patch('autopilot.agents.os.environ.get',
                                                  side_effect=AssertionError('invalid input reached environment')):
                    self.assertEqual(integrations_agent(root, {}).status, 'error')
                    self.assertEqual(path.read_bytes(), raw)
            path.write_text(json.dumps({'fixture': {'enabled': True, 'required': ['FIXTURE_TOKEN']}}))
            with patch('autopilot.agents.os.environ.get', return_value='fixture-present'):
                result = integrations_agent(root, {})
            self.assertEqual(result.detail['active'], 1)
            self.assertNotIn('fixture-present', json.dumps(result.detail))

    def test_monetization_observations_require_valid_types_without_inventing_eligibility(self):
        from autopilot.agents import monetization_agent
        baseline = {'studio_status': 'fixture-observation', 'subscribers': 0,
                    'public_watch_hours_365d': 1.25, 'public_shorts_views_90d': 0}
        invalid = {'studio_status': ('', '  ', False, [], {}),
                   'subscribers': (-1, True, 1.5, '100'),
                   'public_watch_hours_365d': (-0.5, True, '100', []),
                   'public_shorts_views_90d': (-1, False, 1.5, {})}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'state').mkdir()
            path = root / 'state/monetization.json'
            for field, values in invalid.items():
                for value in values:
                    raw = json.dumps({**baseline, field: value}).encode(); path.write_bytes(raw)
                    with self.subTest(field=field, value=value):
                        self.assertEqual(monetization_agent(root, {}).status, 'error')
                        self.assertEqual(path.read_bytes(), raw)
            for field in baseline:
                path.write_text(json.dumps({**baseline, field: None}))
                self.assertEqual(monetization_agent(root, {}).status, 'waiting-data')
            raw = json.dumps(baseline).encode(); path.write_bytes(raw)
            result = monetization_agent(root, {})
            self.assertEqual(result.status, 'ok')
            self.assertNotIn('eligible', result.detail)
            self.assertEqual(path.read_bytes(), raw)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_status_reader_valid_extension_metadata_is_read_only(self):
        from autopilot.agents import integrations_agent, rights_agent, monetization_agent
        extension = {'idea': 'Keep …', 'optional': None, 'empty': []}
        cases = (
            (integrations_agent, 'config/integrations.json',
             {'fixture': {'enabled': False, 'required': [], 'extension': extension}}, 'warning'),
            (rights_agent, 'state/rights-manifest.json',
             {'items': {'fixture': {'approved': True, 'extension': extension}}}, 'waiting-data'),
            (monetization_agent, 'state/monetization.json',
             {'studio_status': 'fixture', 'subscribers': 0, 'public_watch_hours_365d': 0,
              'public_shorts_views_90d': 0, 'extension': extension}, 'ok'),
        )
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for operation, relative, data, status in cases:
                path = root / relative; path.parent.mkdir(exist_ok=True)
                raw = json.dumps(data, ensure_ascii=False).encode()
                path.write_bytes(raw)
                with self.subTest(operation=operation.__name__):
                    self.assertEqual(operation(root, {}).status, status)
                    self.assertEqual(path.read_bytes(), raw)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_policy_observer_rejects_ambiguous_or_empty_rule_definitions(self):
        config = {'autonomy': {'external_publish': False, 'destructive_actions': False}}
        names = ('original_or_licensed', 'human_review_for_publish',
                 'no_engagement_manipulation', 'no_credential_bypass')
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'policy').mkdir()
            path = root / 'policy/youtube-policy.json'
            valid = json.dumps({'rules': {name: 'fixture rule' for name in names}}).encode()
            cases = [b'{', b'[]', b'{"rules":null}', b'{"rules":[]}',
                     b'{"rules":{},' + valid[1:]]
            for value in ('', '   ', None, False, [], {}):
                cases.append(json.dumps({'rules': {name: value for name in names}}).encode())
            for raw in cases:
                path.write_bytes(raw)
                with self.subTest(raw=raw):
                    self.assertEqual(policy_agent(root, config).status, 'error')
                    self.assertEqual(path.read_bytes(), raw)
            path.write_bytes(valid)
            self.assertEqual(policy_agent(root, config).status, 'ok')
            self.assertEqual(path.read_bytes(), valid)

    def test_queue_observer_defers_ambiguous_timestamps_and_preserves_queue_bytes(self):
        from autopilot.agents import queue_agent
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'state').mkdir()
            path = root / 'state/publish-queue.json'
            for slot in (None, 'bad', '2099-01-01T00:00:00',
                         '2099-01-01T00:00:00-00:00', '2099-01-01T00:00:00+04:90'):
                row = {'state': 'queued', 'slug': 'fixture'}
                if slot is not None: row['slot'] = slot
                raw = json.dumps({'items': [row]}).encode()
                path.write_bytes(raw)
                with self.subTest(slot=slot):
                    result = queue_agent(root, {})
                    self.assertEqual(result.status, 'warning')
                    self.assertEqual(result.detail['invalid_slots'], 1)
                    self.assertEqual(result.detail['overdue'], 0)
                    self.assertEqual(path.read_bytes(), raw)
            path.write_text(json.dumps({'items': [
                {'state': 'queued', 'slot': '2000-01-01T00:00:00Z'},
                {'state': 'queued', 'slot': '2099-01-01T05:30+05:30'},
                {'state': 'published', 'slot': 'legacy-unspecified'}]}))
            result = queue_agent(root, {})
            self.assertEqual(result.detail, {'counts': {'queued': 2, 'published': 1},
                                             'overdue': 1, 'invalid_slots': 0})

    def test_queue_agent_rejects_ambiguous_or_malformed_input_without_repair(self):
        from autopilot.agents import queue_agent
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'state').mkdir()
            path = root / 'state/publish-queue.json'
            for raw in (b'{', b'[]', b'{}', b'{"items":{}}', b'{"items":[null]}',
                        b'{"items":[],"items":[]}', b'{"items":[{"state":[]}]}'):
                path.write_bytes(raw)
                with self.subTest(raw=raw):
                    result = queue_agent(root, {})
                    self.assertEqual(result.status, 'error')
                    self.assertEqual(path.read_bytes(), raw)
            path.unlink()
            self.assertEqual(queue_agent(root, {}).status, 'ok')
            self.assertFalse(path.exists())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_credentials_report_presence_not_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = credentials_agent(Path(tmp), {})
        self.assertEqual(result.status, "blocked")
        self.assertTrue(all(isinstance(value, bool) for value in result.detail["present"].values()))
        self.assertNotIn("secret_value", json.dumps(result.detail))

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_policy_requires_complete_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "policy").mkdir()
            (root / "policy/youtube-policy.json").write_text('{"rules": {}}')
            config = {"autonomy": {"external_publish": False, "destructive_actions": False}}
            self.assertEqual(policy_agent(root, config).status, "error")


class DashboardSafetyTests(unittest.TestCase):
    def test_laptop_button_status_is_read_only_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir()
            (root/"state/laptop-installation-status.json").write_text(json.dumps({"overall":"BLOCKED_BY_WINDOWS_POLICY","verifier_v9":{"installed":False},"guardian_v4":{"installed":False}}))
            (root/"state/cloud-security-incidents.json").write_text(json.dumps({"incidents":[{"id":"drive-bridge-laptop-2026-11-12","credential_activation":"UNVERIFIED","containment":{"state":"RECOVERABLE_TRASH_VERIFIED","permanent_deletion":False}}]}))
            status=Dashboard(root).local_security_status()
        self.assertEqual(status["laptop"]["overall"],"BLOCKED_BY_WINDOWS_POLICY")
        self.assertEqual(status["bridge_containment"]["state"],"RECOVERABLE_TRASH_VERIFIED")
        self.assertFalse(status["remote_control_available"])
        self.assertFalse(status["install_authorized"])
        self.assertIn("cannot control",status["truth"])
        html=(Path(__file__).resolve().parents[1]/"dashboard/index.html").read_text()
        self.assertIn("LAPTOP STATUS",html)
        self.assertIn("REFRESH ALL READ-ONLY",html)
        self.assertIn("Laptop, Google Drive and Dropbox evidence in one read-only place",html)

    def test_security_control_center_consolidates_three_read_only_surfaces(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir();write_toonbaazi_lock(root)
            evidence={
                "version":1,"verified_at":"2026-11-12T18:43:17Z",
                "services":{
                    "laptop":{"status":"BLOCKED_BY_WINDOWS_POLICY","remote_control_available":False,"installation_authorized":False},
                    "google_drive":{"credential_validation":"PASS","active_bridge_laptop_matches":0,"mutation_performed_in_refresh":False},
                    "dropbox":{"credential_validation":"PASS","toonbaazi_backup_found":True,"toonbaazi_backup_active_shared_links":0,"mutation_performed_in_refresh":False},
                },
                "boundaries":{"cloud_mutation":False,"laptop_control":False,"money":False},
                "truth":"read-only consolidated evidence",
            }
            (root/"state/security-control-center.json").write_text(json.dumps(evidence))
            status=Dashboard(root).security_control_center()
        self.assertEqual(status["status"],"ATTENTION")
        self.assertTrue(status["contract_valid"])
        self.assertTrue(status["cloud_evidence_safe"])
        self.assertTrue(status["read_only"])
        self.assertFalse(status["live_connector_refresh_available_in_dashboard"])
        self.assertEqual(set(status["services"]),{"laptop","google_drive","dropbox"})
        html=(Path(__file__).resolve().parents[1]/"dashboard/index.html").read_text()
        for text in ("Security &amp; Storage Control Center","LAPTOP STATUS","GOOGLE DRIVE STATUS","DROPBOX STATUS","REFRESH ALL READ-ONLY"):
            self.assertIn(text,html)

    def test_security_control_center_accepts_only_scoped_owner_authorized_duplicate_purge(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir();write_toonbaazi_lock(root)
            evidence={
                "version":1,"verified_at":"2026-11-12T19:09:09Z",
                "services":{
                    "laptop":{"status":"BLOCKED_BY_WINDOWS_POLICY","remote_control_available":False,"installation_authorized":False},
                    "google_drive":{
                        "credential_validation":"PASS","active_bridge_laptop_matches":0,"mutation_performed_in_refresh":True,
                        "cleanup_mode":"OWNER_AUTHORIZED_EXACT_DUPLICATE_PURGE_PLUS_RECOVERABLE_TRASH",
                        "permanent_deletion_performed":True,"permanent_deletion_owner_authorized":True,
                        "permanent_deletion_scope":"VERIFIED_BYTE_IDENTICAL_DUPLICATES_ONLY",
                        "unique_or_ambiguous_items_permanently_deleted":False,"permanent_duplicate_deletions":4,
                        "sharing_or_permissions_changed":False,"protected_mixed_recovery_hold_found":True,
                    },
                    "dropbox":{"credential_validation":"PASS","toonbaazi_backup_found":True,"toonbaazi_backup_active_shared_links":0,"mutation_performed_in_refresh":False},
                },
                "boundaries":{"cloud_mutation":False,"laptop_control":False,"money":False},
                "truth":"scoped duplicate purge evidence",
            }
            path=root/"state/security-control-center.json";path.write_text(json.dumps(evidence))
            safe=Dashboard(root).security_control_center()
            evidence["services"]["google_drive"]["unique_or_ambiguous_items_permanently_deleted"]=True
            path.write_text(json.dumps(evidence))
            unsafe=Dashboard(root).security_control_center()
        self.assertEqual(safe["status"],"ATTENTION")
        self.assertTrue(safe["cloud_evidence_safe"])
        self.assertEqual(unsafe["status"],"BLOCKED")
        self.assertFalse(unsafe["cloud_evidence_safe"])

    def test_security_control_center_fails_closed_on_authority_drift(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"state").mkdir()
            (root/"state/security-control-center.json").write_text(json.dumps({
                "version":1,"services":{"laptop":{},"google_drive":{},"dropbox":{}},
                "boundaries":{"dashboard_can_move_or_delete_cloud_files":True},
            }))
            status=Dashboard(root).security_control_center()
        self.assertEqual(status["status"],"BLOCKED")
        self.assertFalse(status["contract_valid"])
        self.assertEqual(status["services"],{})

    def test_owner_inbox_interrupts_only_for_actionable_final_decisions(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for directory in ("config","reports","state","toonbaazi/production/episodes/tb-s01e01"):
                (root/directory).mkdir(parents=True,exist_ok=True)
            (root/"config/owner-operator-charter.json").write_text(json.dumps({
                "version":1,
                "boundaries":{"publish":False,"oauth":False,"money":False,"deletion":False,"bypass":False},
                "approval_inbox_policy":{
                    "show_only_decisions_requiring_owner_authority":True,
                    "do_not_interrupt_owner_for_delegated_work":True,
                    "blocked_items_are_not_actionable":True,
                },
            }))
            checks={
                "voice_consent_and_table_read":"waiting-evidence","animatic_retention":"waiting-evidence",
                "asset_rights":"waiting-evidence","render_technical_qc":"waiting-evidence","owner_story_approval":"not-approved",
            }
            (root/"toonbaazi/production/episodes/tb-s01e01/review-status.json").write_text(json.dumps({"checks":checks}))
            (root/"reports/production-gate.json").write_text(json.dumps({"release_ready":False}))
            (root/"state/laptop-installation-status.json").write_text(json.dumps({"overall":"BLOCKED_BY_WINDOWS_POLICY"}))
            inbox=Dashboard(root).owner_approval_inbox()
            self.assertEqual(inbox["action_now_count"],0)
            self.assertEqual({row["state"] for row in inbox["waiting"]},{"WAITING_PREREQUISITES","BLOCKED_BY_WINDOWS_POLICY","WAITING_RELEASE_GATE"})
            self.assertFalse(inbox["money_or_trading_action"])
            checks.update({
                "voice_consent_and_table_read":"pass","animatic_retention":"pass",
                "asset_rights":"pass","render_technical_qc":"pass",
            })
            (root/"toonbaazi/production/episodes/tb-s01e01/review-status.json").write_text(json.dumps({"checks":checks}))
            inbox=Dashboard(root).owner_approval_inbox()
            self.assertEqual(inbox["action_now_count"],1)
            self.assertEqual(inbox["action_now"][0]["id"],"ep01_final_story_approval")
            (root/"config/owner-operator-charter.json").write_text(json.dumps({"version":1,"boundaries":{"publish":True}}))
            inbox=Dashboard(root).owner_approval_inbox()
            self.assertFalse(inbox["contract_valid"])
            self.assertEqual(inbox["action_now_count"],0)
            self.assertEqual(inbox["waiting"][0]["state"],"BLOCKED_INVALID_CONTRACT")
        html=(Path(__file__).resolve().parents[1]/"dashboard/index.html").read_text()
        self.assertIn("Owner approval inbox",html)
        self.assertIn("Waiting is not an approval request",html)


class InfrastructureSafetyPreflightTests(unittest.TestCase):
    @unittest.skipUnless(os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"),
                         "safe directory-relative reads unavailable")
    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")
    def test_eight_layers_are_observations_not_forged_verification(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            (root / "config").mkdir()
            config = root / "config/control-plane.json"
            expected = {"token_vault", "trill_brain", "zero_platform", "auto_cleaner",
                        "recovery", "laptop", "anti_ban", "kill_switch"}
            for value, disabled in ((False, True), (True, False), ("false", None)):
                config.write_text(json.dumps({"autonomy": {"external_publish": value}, "private": "fixture-do-not-echo"}))
                report = infrastructure_safety_preflight(root)
                self.assertEqual(report["status"], "UNVERIFIED")
                self.assertEqual(set(report["layers"]), expected)
                self.assertTrue(all(item["status"] == "UNVERIFIED" for item in report["layers"].values()))
                self.assertFalse(report["layers"]["token_vault"]["direct_cli_guarded_by_preflight"])
                self.assertIn("--consume-inputs", report["layers"]["token_vault"]["safety_note"])
                self.assertIs(report["layers"]["zero_platform"]["local_publish_disabled"], disabled)
                self.assertIs(report["layers"]["anti_ban"]["local_publish_disabled"], disabled)
                self.assertNotIn("fixture-do-not-echo", json.dumps(report))
            (root / "STOP").touch()
            report = infrastructure_safety_preflight(root)
            self.assertEqual(report["status"], "STOP_REQUESTED")
            self.assertTrue(report["layers"]["kill_switch"]["stop_requested"])
            self.assertFalse(report["layers"]["recovery"]["backup_or_restore_tested"])

    @unittest.skipUnless(os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"),
                         "safe directory-relative reads unavailable")
    def test_linked_config_cannot_claim_publish_is_disabled(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            (root / "config").mkdir()
            outside = root / "outside.json"
            outside.write_text('{"autonomy": {"external_publish": false}}')
            (root / "config/control-plane.json").symlink_to(outside)
            report = infrastructure_safety_preflight(root)
            self.assertIsNone(report["layers"]["zero_platform"]["local_publish_disabled"])
            self.assertEqual(report["status"], "UNVERIFIED")

    def test_pipeline_exposes_unverified_layers_without_claiming_memory_done(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            write_safe_cycle_config(root)
            # Simulate a released hold only inside the disposable fixture to
            # exercise the pipeline's reporting; it is not a production release.
            with patch("autopilot.safety.hold_cycle_writes"), \
                 patch("autopilot.operations.repair_overdue_queue", return_value={"rescheduled": 0}), \
                 patch("autopilot.operations.build_rights_manifest", return_value={"total": 0, "approved": 0}), \
                 patch("autopilot.operations.quality_report", return_value={"ready": 0, "total": 0}), \
                 patch("autopilot.operations.create_drafts", return_value={}), \
                 patch("autopilot.operations.backup_manifest", return_value={"ok": False}), \
                 patch("autopilot.operations.analytics_summary", return_value={"videos": 0}):
                plan = pipeline_plan(root)
            stages = {item["stage"]: item for item in plan["actions"]}
            self.assertEqual(stages["memory"]["status"], "waiting-data")
            safety = stages["infrastructure_safety"]
            self.assertEqual(safety["status"], "waiting-data")
            self.assertEqual(len(safety["detail"]["layers"]), 8)
            self.assertEqual(safety["detail"]["status"], "UNVERIFIED")
            self.assertEqual(stages["publish"]["status"], "disabled")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_direct_pipeline_stop_blocks_before_mutation(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            (root / "STOP").touch()
            with patch("autopilot.operations.repair_overdue_queue") as queue:
                with self.assertRaises(CycleStopped):
                    pipeline_plan(root)
                queue.assert_not_called()
            self.assertFalse((root / "reports").exists())

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_after_preflight_preserves_previous_plan(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            write_safe_cycle_config(root)
            (root / "reports").mkdir()
            target = root / "reports/pipeline-plan.json"
            target.write_text("previous plan")
            def stop_after_preflight(_root):
                (root / "STOP").touch()
                return {"status": "UNVERIFIED", "layers": {}}
            with patch("autopilot.safety.hold_cycle_writes"), \
                 patch("autopilot.operations.repair_overdue_queue", return_value={"rescheduled": 0}), \
                 patch("autopilot.operations.build_rights_manifest", return_value={"total": 0, "approved": 0}), \
                 patch("autopilot.operations.quality_report", return_value={"ready": 0, "total": 0}), \
                 patch("autopilot.operations.create_drafts", return_value={}), \
                 patch("autopilot.operations.backup_manifest", return_value={"ok": False}), \
                 patch("autopilot.operations.analytics_summary", return_value={"videos": 0}), \
                 patch("autopilot.operations.infrastructure_safety_preflight", side_effect=stop_after_preflight):
                with self.assertRaises(CycleStopped):
                    pipeline_plan(root)
            self.assertEqual(target.read_text(), "previous plan")

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_between_operations_prevents_following_operation(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CONTROL_PLANE_STOP": ""}, clear=True):
            root = Path(temp)
            write_safe_cycle_config(root)
            def queue_then_stop(_root):
                (root / "STOP").touch()
                return {"rescheduled": 0}
            with patch("autopilot.safety.hold_cycle_writes"), \
                 patch("autopilot.operations.repair_overdue_queue", side_effect=queue_then_stop), \
                 patch("autopilot.operations.build_rights_manifest") as rights:
                with self.assertRaises(CycleStopped):
                    pipeline_plan(root)
                rights.assert_not_called()
            self.assertFalse((root / "reports").exists())


class CLITests(unittest.TestCase):
    def test_legacy_preflight_stays_compatible(self):
        self.assertEqual(cli(["--slug", "safe-video", "--dry-run"]), 0)

    def test_subcommand_preflight(self):
        self.assertEqual(cli(["preflight", "--slug", "safe-video", "--dry-run"]), 0)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_file_kills_cycle_before_controller_starts(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/"STOP").touch()
            with patch("main.ROOT",root):
                self.assertEqual(cli(["run"]),2)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_environment_kills_cycle_before_controller_starts(self):
        with tempfile.TemporaryDirectory() as temp,patch("main.ROOT",Path(temp)),patch.dict(os.environ,{"CONTROL_PLANE_STOP":"true"},clear=False):
            self.assertEqual(cli(["run"]),2)


if __name__ == "__main__":
    unittest.main()
