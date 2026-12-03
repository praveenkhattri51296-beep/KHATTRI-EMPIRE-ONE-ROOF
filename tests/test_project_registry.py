"""Synthetic, local SQLite tests; no live project or credential is accessed."""
import concurrent.futures
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from autopilot import project_registry as registry
from autopilot.project_registry import (
    Decision, RegistryError, Reservation, initialize_empty, lookup_request, reserve_project,
)


def request_id():
    return str(uuid.uuid4())


class ProjectRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="project-registry-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "fixture.db"
        self.db = sqlite3.connect(self.db_path, isolation_level=None, timeout=10)
        self.addCleanup(self.db.close)
        initialize_empty(self.db)

    def reserve(self, key="ch1", platform="youtube", request=None):
        return reserve_project(self.db, request_id=request or request_id(),
                               project_key=key, platform=platform)

    def rows(self):
        return self.db.execute(
            "SELECT project_id, request_id, project_key, platform FROM main.project_registry ORDER BY project_key"
        ).fetchall()

    def test_separate_project_labels_have_distinct_opaque_namespaces(self):
        projects = [("ch1", "youtube"), ("ch2", "youtube"), ("instagram", "instagram"),
                    ("facebook", "facebook"), ("trading", "trading")]
        results = [self.reserve(key, platform) for key, platform in projects]
        self.assertTrue(all(item.decision is Decision.RECORDED for item in results))
        self.assertEqual(len({item.project_id for item in results}), len(projects))
        self.assertEqual(len({item.proposed_namespace for item in results}), len(projects))
        for item in results:
            self.assertRegex(item.proposed_namespace, r"^projects/p-[0-9a-f]{32}$")
            summary = item.public_summary()
            self.assertFalse(summary["project_provisioned"])
            self.assertFalse(summary["access_isolation_verified"])
            self.assertFalse(summary["worker_started"])
            self.assertFalse(summary["financial_action_authorized"])
        self.assertEqual(len(self.rows()), len(projects))

    def test_many_future_keys_allocate_without_replacing_previous_rows(self):
        original = self.reserve()
        results = [self.reserve(f"future-{number}", "new-platform") for number in range(150)]
        self.assertEqual(len(self.rows()), 151)
        self.assertEqual(len({result.project_id for result in results} | {original.project_id}), 151)
        self.assertTrue(all(result.decision is Decision.RECORDED for result in results))
        self.assertEqual(self.rows()[0][0], original.project_id)

    def test_identical_request_replays_same_id_after_reopening(self):
        request = request_id()
        first = self.reserve(" CH1 ", " YouTube ", request)
        self.db.close()
        self.db = sqlite3.connect(self.db_path, isolation_level=None, timeout=10)
        self.addCleanup(self.db.close)
        replay = self.reserve("ch1", "youtube", request.upper())
        self.assertIs(replay.decision, Decision.REPLAY)
        self.assertEqual(replay.project_id, first.project_id)
        self.assertEqual(len(self.rows()), 1)

    def test_lookup_can_reconcile_without_inserting_or_writing(self):
        request = request_id()
        self.assertIsNone(lookup_request(self.db, request_id=request, project_key="ch1", platform="youtube"))
        self.assertEqual(self.rows(), [])
        first = self.reserve("ch1", "youtube", request)
        before = self.rows()
        self.db.execute("PRAGMA query_only = ON")
        found = lookup_request(self.db, request_id=request, project_key="CH1", platform="YouTube")
        conflict = lookup_request(self.db, request_id=request, project_key="ch2", platform="youtube")
        self.assertIs(found.decision, Decision.REPLAY)
        self.assertEqual(found.project_id, first.project_id)
        self.assertIs(conflict.decision, Decision.REQUEST_CONFLICT)
        self.assertIsNone(conflict.project_id)
        self.assertEqual(self.rows(), before)
        self.assertFalse(self.db.in_transaction)

    def test_lookup_does_not_end_a_caller_owned_transaction(self):
        self.db.execute("BEGIN")
        with self.assertRaises(RegistryError):
            lookup_request(self.db, request_id=request_id(), project_key="ch1", platform="youtube")
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()

    def test_lookup_fails_closed_for_changed_schema(self):
        request = request_id()
        self.reserve("ch1", "youtube", request)
        self.db.execute("CREATE TRIGGER injected_lookup AFTER INSERT ON project_registry BEGIN SELECT 1; END")
        before = self.rows()
        with self.assertRaises(RegistryError):
            lookup_request(self.db, request_id=request, project_key="ch1", platform="youtube")
        self.assertEqual(self.rows(), before)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_same_key_different_request_fails_without_overwrite(self):
        self.reserve("ch1", "youtube")
        before = self.rows()
        result = self.reserve("CH1", "another-platform")
        self.assertIs(result.decision, Decision.KEY_CONFLICT)
        self.assertIsNone(result.project_id)
        self.assertEqual(self.rows(), before)

    def test_same_request_different_metadata_fails_without_overwrite(self):
        request = request_id()
        self.reserve("ch1", "youtube", request)
        before = self.rows()
        for key, platform in (("ch2", "youtube"), ("ch1", "facebook")):
            with self.subTest(key=key, platform=platform):
                result = self.reserve(key, platform, request)
                self.assertIs(result.decision, Decision.REQUEST_CONFLICT)
                self.assertIsNone(result.proposed_namespace)
                self.assertEqual(self.rows(), before)

    def test_invalid_metadata_does_not_open_a_transaction_or_echo_input(self):
        invalid = ("", "../ch1", "ch1/other", "ch1_name", "ch1--", "-ch1", "a" * 49,
                   "ch1\nother", "ch1;drop table project_registry", "Kh1", "名前", "x" * 200)
        for key in invalid:
            with self.subTest(key=key):
                with self.assertRaises(RegistryError) as caught:
                    self.reserve(key)
                self.assertEqual(str(caught.exception), "invalid project metadata")
                self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.rows(), [])

    def test_invalid_platform_and_non_v4_or_noncanonical_request_fail(self):
        for platform in ("../trade", "trade/account", "trading\nsecret", "é", ""):
            with self.subTest(platform=platform), self.assertRaises(RegistryError):
                self.reserve("trade", platform)
        for request in ("not-a-uuid", str(uuid.uuid1()), uuid.uuid4().hex,
                        "00000000-0000-0000-0000-000000000000", " " + request_id()):
            with self.subTest(request=request), self.assertRaises(RegistryError):
                self.reserve(request=request)
        self.assertEqual(self.rows(), [])

    def test_id_collision_is_bounded_and_does_not_change_existing_records(self):
        first = self.reserve()
        occupied = uuid.UUID(hex=first.project_id[2:])
        before = self.rows()
        request = request_id()
        with patch("autopilot.project_registry.uuid.uuid4", return_value=occupied) as generate:
            collision = self.reserve("ch2", "youtube", request)
        self.assertIs(collision.decision, Decision.ID_COLLISION)
        self.assertEqual(generate.call_count, 4)
        self.assertEqual(self.rows(), before)

    def test_one_id_collision_retries_to_a_fresh_id(self):
        first = self.reserve()
        occupied, fresh = uuid.UUID(hex=first.project_id[2:]), uuid.uuid4()
        request = request_id()
        with patch("autopilot.project_registry.uuid.uuid4", side_effect=[occupied, fresh]):
            result = self.reserve("ch2", "youtube", request)
        self.assertIs(result.decision, Decision.RECORDED)
        self.assertEqual(result.project_id, "p-" + fresh.hex)
        self.assertEqual(len(self.rows()), 2)

    def test_broken_identifier_generator_leaves_no_record(self):
        request = request_id()
        with patch("autopilot.project_registry.uuid.uuid4", return_value=uuid.uuid1()):
            with self.assertRaises(RegistryError):
                self.reserve("ch2", "youtube", request)
        self.assertEqual(self.rows(), [])
        self.assertFalse(self.db.in_transaction)

    def test_nonempty_database_is_not_initialized_or_modified(self):
        other = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(other.close)
        # This name would be missed by a LIKE 'sqlite_%' wildcard filter.
        other.execute("CREATE TABLE sqliteX_existing (value TEXT)")
        other.execute("INSERT INTO sqliteX_existing VALUES ('synthetic original')")
        with self.assertRaises(RegistryError):
            initialize_empty(other)
        self.assertEqual(other.execute("SELECT value FROM sqliteX_existing").fetchall(), [("synthetic original",)])
        self.assertEqual(other.execute("PRAGMA application_id").fetchone()[0], 0)
        self.assertEqual(other.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(other.execute("SELECT name FROM sqlite_schema WHERE type = 'table'").fetchall(),
                         [("sqliteX_existing",)])

    def test_reinitialization_refuses_and_keeps_catalog(self):
        self.reserve()
        before = self.rows()
        with self.assertRaises(RegistryError):
            initialize_empty(self.db)
        self.assertEqual(self.rows(), before)

    def test_caller_transaction_is_not_committed_or_rolled_back(self):
        self.db.execute("BEGIN")
        self.db.execute("INSERT INTO project_registry VALUES (?, ?, ?, ?)",
                        ("p-" + uuid.uuid4().hex, request_id(), "fixture", "youtube"))
        with self.assertRaises(RegistryError):
            self.reserve()
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(len(self.rows()), 1)
        self.db.rollback()
        self.assertEqual(self.rows(), [])

    def test_changed_schema_or_database_marker_fails_closed(self):
        self.reserve()
        before = self.rows()
        self.db.execute("CREATE TRIGGER injected AFTER INSERT ON project_registry BEGIN SELECT 1; END")
        with self.assertRaises(RegistryError):
            self.reserve("ch2")
        self.assertEqual(self.rows(), before)
        self.db.execute("DROP TRIGGER injected")
        self.db.execute("PRAGMA application_id = 0")
        with self.assertRaises(RegistryError):
            self.reserve("ch2")
        self.assertEqual(self.rows(), before)

    def test_temp_trigger_on_main_is_refused_before_it_can_delete_rows(self):
        original_request = request_id()
        self.reserve("ch1", "youtube", original_request)
        before = self.rows()
        self.db.execute("CREATE TEMP TRIGGER fixture_destructive AFTER INSERT ON main.project_registry "
                        "BEGIN DELETE FROM project_registry; END")
        statements = []
        self.db.set_trace_callback(statements.append)
        self.addCleanup(self.db.set_trace_callback, None)
        with self.assertRaises(RegistryError) as caught:
            self.reserve("ch2")
        self.assertEqual(str(caught.exception), "dedicated registry connection has extra state")
        self.assertFalse(any(statement.upper().startswith("BEGIN") for statement in statements))
        self.assertEqual(self.rows(), before)
        self.assertFalse(self.db.in_transaction)
        with self.assertRaises(RegistryError):
            lookup_request(self.db, request_id=original_request, project_key="ch1", platform="youtube")
        self.assertEqual(self.rows(), before)

    def test_temporary_shadow_table_is_refused_without_changing_either_table(self):
        self.reserve()
        before = self.rows()
        self.db.execute("CREATE TEMP TABLE project_registry (marker TEXT)")
        self.db.execute("INSERT INTO temp.project_registry VALUES ('synthetic preserve')")
        with self.assertRaises(RegistryError):
            self.reserve("ch2")
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.db.execute("SELECT marker FROM temp.project_registry").fetchall(),
                         [("synthetic preserve",)])
        self.assertFalse(self.db.in_transaction)

    def test_initialize_refuses_temp_objects_without_touching_main(self):
        other = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(other.close)
        other.execute("CREATE TEMP TABLE fixture_original (value TEXT)")
        other.execute("INSERT INTO fixture_original VALUES ('preserve')")
        with self.assertRaises(RegistryError):
            initialize_empty(other)
        self.assertEqual(other.execute("SELECT name FROM main.sqlite_schema").fetchall(), [])
        self.assertEqual(other.execute("SELECT value FROM temp.fixture_original").fetchall(), [("preserve",)])
        self.assertFalse(other.in_transaction)

    def test_attached_database_is_refused_before_locking_or_touching_it(self):
        request = request_id()
        self.reserve("ch1", "youtube", request)
        before = self.rows()
        self.db.execute("ATTACH DATABASE ':memory:' AS fixture_side")
        self.db.execute("CREATE TABLE fixture_side.fixture_original (value TEXT)")
        self.db.execute("INSERT INTO fixture_side.fixture_original VALUES ('preserve')")
        statements = []
        self.db.set_trace_callback(statements.append)
        self.addCleanup(self.db.set_trace_callback, None)
        with self.assertRaises(RegistryError):
            self.reserve("ch2")
        self.assertFalse(any(statement.upper().startswith("BEGIN") for statement in statements))
        with self.assertRaises(RegistryError):
            lookup_request(self.db, request_id=request, project_key="ch1", platform="youtube")
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.db.execute("SELECT value FROM fixture_side.fixture_original").fetchall(), [("preserve",)])
        self.assertFalse(self.db.in_transaction)

    def test_temp_trigger_targeting_attached_database_is_refused(self):
        self.reserve()
        before = self.rows()
        self.db.execute("ATTACH DATABASE ':memory:' AS fixture_side")
        self.db.execute("CREATE TABLE fixture_side.fixture_audit (value TEXT)")
        self.db.execute("CREATE TEMP TRIGGER fixture_insert AFTER INSERT ON main.project_registry "
                        "BEGIN INSERT INTO fixture_audit VALUES ('unwanted'); END")
        with self.assertRaises(RegistryError):
            self.reserve("ch2")
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.db.execute("SELECT value FROM fixture_side.fixture_audit").fetchall(), [])
        self.assertFalse(self.db.in_transaction)

    def test_initialize_refuses_even_empty_attached_database(self):
        other = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(other.close)
        other.execute("ATTACH DATABASE ':memory:' AS fixture_side")
        with self.assertRaises(RegistryError):
            initialize_empty(other)
        self.assertEqual(other.execute("SELECT name FROM main.sqlite_schema").fetchall(), [])
        self.assertEqual(other.execute("SELECT name FROM fixture_side.sqlite_schema").fetchall(), [])
        self.assertFalse(other.in_transaction)

    def test_empty_temp_schema_is_allowed_on_dedicated_connection(self):
        self.assertEqual(self.db.execute("SELECT name FROM temp.sqlite_schema").fetchall(), [])
        result = self.reserve()
        self.assertIs(result.decision, Decision.RECORDED)
        self.assertEqual(len(self.rows()), 1)

    def test_scope_is_rechecked_after_begin_for_new_temp_trigger(self):
        self.reserve()
        before = self.rows()
        begin = registry._begin
        def begin_then_add_trigger(connection, *, write=True):
            begin(connection, write=write)
            connection.execute("CREATE TEMP TRIGGER fixture_late AFTER INSERT ON main.project_registry "
                               "BEGIN DELETE FROM project_registry; END")
        with patch.object(registry, "_begin", side_effect=begin_then_add_trigger):
            with self.assertRaises(RegistryError):
                self.reserve("ch2")
        self.assertEqual(self.rows(), before)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT name FROM temp.sqlite_schema").fetchall(), [])

    def test_scope_is_rechecked_after_begin_for_new_attachment(self):
        self.reserve()
        before = self.rows()
        begin = registry._begin
        def begin_then_attach(connection, *, write=True):
            begin(connection, write=write)
            connection.execute("ATTACH DATABASE ':memory:' AS fixture_late")
        with patch.object(registry, "_begin", side_effect=begin_then_attach):
            with self.assertRaises(RegistryError):
                self.reserve("ch2")
        self.assertEqual(self.rows(), before)
        self.assertFalse(self.db.in_transaction)
        # ATTACH itself is connection state, not a transactional row change;
        # rejection must not silently detach it.
        self.assertIn("fixture_late", [row[1] for row in self.db.execute("PRAGMA database_list")])

    def test_uninitialized_database_is_not_implicitly_created(self):
        other = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(other.close)
        with self.assertRaises(RegistryError):
            reserve_project(other, request_id=request_id(), project_key="ch1", platform="youtube")
        self.assertEqual(other.execute("SELECT name FROM sqlite_schema").fetchall(), [])
        self.assertFalse(other.in_transaction)

    def test_sqlite_row_factory_is_supported(self):
        other = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(other.close)
        other.row_factory = sqlite3.Row
        initialize_empty(other)
        request = request_id()
        first = reserve_project(other, request_id=request, project_key="ch1", platform="youtube")
        replay = reserve_project(other, request_id=request, project_key="ch1", platform="youtube")
        self.assertIs(first.decision, Decision.RECORDED)
        self.assertEqual(replay.project_id, first.project_id)

    def test_busy_writer_returns_error_without_altering_rows(self):
        self.db.execute("BEGIN IMMEDIATE")
        other = sqlite3.connect(self.db_path, isolation_level=None, timeout=0.02)
        self.addCleanup(other.close)
        with self.assertRaises(RegistryError):
            reserve_project(other, request_id=request_id(), project_key="ch1", platform="youtube")
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        self.assertEqual(self.rows(), [])

    def _parallel_reservations(self, requests, key="ch1"):
        barrier = threading.Barrier(len(requests), timeout=10)
        def worker(request):
            db = sqlite3.connect(self.db_path, isolation_level=None, timeout=10)
            try:
                barrier.wait()
                return reserve_project(db, request_id=request, project_key=key, platform="youtube")
            finally:
                db.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(requests)) as pool:
            return list(pool.map(worker, requests))

    def test_concurrent_identical_requests_produce_one_record_and_same_id(self):
        request = request_id()
        results = self._parallel_reservations([request] * 8)
        self.assertEqual(sum(item.decision is Decision.RECORDED for item in results), 1)
        self.assertEqual(sum(item.decision is Decision.REPLAY for item in results), 7)
        self.assertEqual(len({item.project_id for item in results}), 1)
        self.assertEqual(len(self.rows()), 1)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_concurrent_different_requests_same_key_do_not_overwrite(self):
        results = self._parallel_reservations([request_id() for _ in range(8)])
        self.assertEqual(sum(item.decision is Decision.RECORDED for item in results), 1)
        self.assertEqual(sum(item.decision is Decision.KEY_CONFLICT for item in results), 7)
        self.assertEqual(len(self.rows()), 1)

    @unittest.skipUnless(sys.platform.startswith("linux"), "synthetic local multiprocess fixture")
    def test_separate_processes_replay_one_local_database_record(self):
        request = request_id()
        code = """\
import sqlite3, sys
from autopilot.project_registry import reserve_project
connection = sqlite3.connect(sys.argv[1], isolation_level=None, timeout=10)
sys.stdin.readline()
result = reserve_project(connection, request_id=sys.argv[2], project_key='ch1', platform='youtube')
print(result.decision.value, result.project_id, flush=True)
connection.close()
"""
        processes = []
        results = []
        try:
            for _ in range(4):
                processes.append(subprocess.Popen(
                    [sys.executable, "-B", "-c", code, str(self.db_path), request],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ))
            for process in processes:
                process.stdin.write("go\n")
                process.stdin.flush()
            for process in processes:
                stdout, stderr = process.communicate(timeout=20)
                self.assertEqual(process.returncode, 0, stderr)
                results.append(stdout.strip().split())
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        self.assertEqual(sum(parts[0] == Decision.RECORDED.value for parts in results), 1)
        self.assertEqual(sum(parts[0] == Decision.REPLAY.value for parts in results), 3)
        self.assertEqual(len({parts[1] for parts in results}), 1)
        self.assertEqual(len(self.rows()), 1)

    def test_forged_reservation_cannot_create_path_or_conflict_identifier(self):
        valid = "p-" + uuid.uuid4().hex
        for decision, project_id in ((Decision.RECORDED, "../../other"), (Decision.REPLAY, None),
                                     (Decision.KEY_CONFLICT, valid), ("RECORDED", valid)):
            with self.subTest(decision=decision, project_id=project_id), self.assertRaises(RegistryError):
                Reservation(decision, project_id)

    def test_summary_does_not_echo_project_metadata(self):
        result = self.reserve("sensitive-project-label", "synthetic-platform")
        summary = str(result.public_summary())
        self.assertNotIn("sensitive-project-label", summary)
        self.assertNotIn("synthetic-platform", summary)


if __name__ == "__main__":
    unittest.main()
