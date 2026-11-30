"""Exercise dashboard handlers without opening sockets or invoking real cycles."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from autopilot.agents import AgentResult
from autopilot.controller import Controller
from autopilot.safety import CycleBlocked, CycleStopped
from autopilot.server import Dashboard


def envelope():
    current = datetime.now(timezone.utc)
    return {"id": "cmd-dashboard-fixture-0001", "action": "safe_cycle",
            "issued_at": current.isoformat(), "expires_at": (current + timedelta(minutes=2)).isoformat(),
            "expected": {"external_publish": False}, "payload": {}}


class DashboardCycleSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "config").mkdir()
        self.path = self.root / "config/control-plane.json"
        self.safe_config = {"autonomy": {"safe_actions": True, "external_publish": False, "destructive_actions": False}}
        self.path.write_text(json.dumps(self.safe_config), encoding="utf-8")
        self.dashboard = Dashboard(self.root)
        with patch("autopilot.server.ThreadingHTTPServer") as server, contextlib.redirect_stdout(io.StringIO()):
            self.dashboard.serve("127.0.0.1", 0)
        self.handler_class = server.call_args.args[1]

    def test_local_security_status_handles_invalid_snapshot_shapes_without_crashing(self):
        state = self.root / 'state'; state.mkdir(exist_ok=True)
        laptop = state / 'laptop-installation-status.json'
        incidents = state / 'cloud-security-incidents.json'
        for raw in (b'[]', b'null', b'{"incidents":null}', b'{"incidents":[null,1,"bad"]}',
                    b'{"incidents":[{"id":"drive-bridge-laptop-2026-11-12","containment":null}]}',
                    b'{"incidents":[],"incidents":[1]}', b'{"extra":1e999}',
                    b'{}' + b' ' * 2_000_000):
            with self.subTest(size=len(raw)):
                laptop.write_bytes(raw); incidents.write_bytes(raw)
                status = self.dashboard.local_security_status()
                self.assertIs(status['remote_control_available'], False)
                self.assertIs(status['install_authorized'], False)
                self.assertIsNone(status['bridge_containment']['state'])
                self.assertEqual(incidents.read_bytes(), raw)
        laptop.write_bytes(b'{"fixture":true}')
        incidents.write_bytes(b'{"incidents":[{"id":"drive-bridge-laptop-2026-11-12",'
                              b'"containment":{"state":"fixture-contained"}}]}')
        self.assertEqual(self.dashboard.local_security_status()['bridge_containment']['state'], 'fixture-contained')

    def test_security_center_malformed_shapes_fail_closed(self):
        state = self.root / 'state'; state.mkdir(exist_ok=True)
        path = state / 'security-control-center.json'
        for doc in (None, [], {'services': None}, {'services': []},
                    {'services': {'google_drive': None}},
                    {'version': 1, 'services': {'laptop': {}, 'google_drive': {}, 'dropbox': {}},
                     'boundaries': [False]}):
            with self.subTest(doc=doc):
                raw = json.dumps(doc).encode(); path.write_bytes(raw)
                status = self.dashboard.security_control_center()
                self.assertEqual(status['status'], 'BLOCKED')
                self.assertIs(status['contract_valid'], False)
                self.assertIs(status['cloud_evidence_safe'], False)
                self.assertEqual(path.read_bytes(), raw)
        path.write_bytes(b'{"version":1,"services":{},"boundaries":{}}')
        lock = self.root / 'config/toonbaazi-channel-lock.json'
        for doc in (None, [], {'protected_google_drive_folder': None}):
            lock.write_text(json.dumps(doc))
            with self.subTest(lock=doc):
                self.assertEqual(self.dashboard.security_control_center()['status'], 'BLOCKED')

    def test_security_center_booleans_are_not_count_or_version_evidence(self):
        import copy
        from tests.test_control_plane import write_toonbaazi_lock
        write_toonbaazi_lock(self.root)
        state = self.root / 'state'; state.mkdir(exist_ok=True)
        path = state / 'security-control-center.json'
        clean = {'version': 1, 'boundaries': {'cloud_mutation': False}, 'services': {
            'laptop': {}, 'google_drive': {'credential_validation': 'PASS',
                'active_bridge_laptop_matches': 0, 'mutation_performed_in_refresh': False},
            'dropbox': {'credential_validation': 'PASS', 'used_bytes': 0,
                'active_recursive_items': 0, 'active_inventory_complete': True,
                'toonbaazi_backup_active_shared_links': 0, 'mutation_performed_in_refresh': False}}}
        path.write_text(json.dumps(clean))
        self.assertTrue(self.dashboard.security_control_center()['cloud_evidence_safe'])
        for service, field in (('google_drive', 'active_bridge_laptop_matches'),
                               ('dropbox', 'used_bytes'), ('dropbox', 'active_recursive_items'),
                               ('dropbox', 'toonbaazi_backup_active_shared_links')):
            doc = copy.deepcopy(clean); doc['services'][service][field] = False
            path.write_text(json.dumps(doc))
            with self.subTest(service=service, field=field):
                self.assertIs(self.dashboard.security_control_center()['cloud_evidence_safe'], False)
        doc = copy.deepcopy(clean); doc['version'] = True; path.write_text(json.dumps(doc))
        self.assertIs(self.dashboard.security_control_center()['contract_valid'], False)

    def test_owner_inbox_retains_128k_limit_for_every_snapshot(self):
        from autopilot import server as module
        reader = module.v1_release_evidence._read
        with patch.object(module.v1_release_evidence, '_read', wraps=reader) as read:
            status = self.dashboard.owner_approval_inbox()
        self.assertEqual(read.call_count, 4)
        for call in read.call_args_list:
            self.assertEqual(call.args[1], 128_000)
        self.assertIs(status['external_publish_authorized'], False)
        self.assertEqual(status['action_now_count'], 0)
        state = self.root / 'state'; state.mkdir(exist_ok=True)
        path = state / 'laptop-installation-status.json'
        raw = b'{"overall":"BLOCKED_BY_WINDOWS_POLICY"}' + b' ' * 128_000
        path.write_bytes(raw)
        self.assertEqual(self.dashboard._status_object('state/laptop-installation-status.json', limit=128_000), {})
        self.assertEqual(self.dashboard._status_object('state/laptop-installation-status.json')['overall'],
                         'BLOCKED_BY_WINDOWS_POLICY')
        self.assertEqual(path.read_bytes(), raw)

    def test_pillar_schedule_ambiguous_or_linked_json_is_unavailable(self):
        path = self.root / 'config/ch1-youtube-launch-schedule.json'
        valid = b'{"slots":[{"publish_authorized":false}]}'
        for raw in (b'{"slots":[{"publish_authorized":true,"publish_authorized":false}]}',
                    valid[:-1] + b',"extra":1e999}', valid + b' ' * 2_000_000):
            path.write_bytes(raw)
            with self.subTest(size=len(raw)):
                result = self.dashboard.pillar_status_snapshot()
                slot = next(row for row in result['pillars'] if row['name'] == 'CH1 scheduled slots')
                self.assertEqual(slot['status'], 'HELD_SCHEDULE_UNAVAILABLE')
                self.assertIs(result['publish_authority_verified'], False)
                self.assertEqual(path.read_bytes(), raw)
        path.write_bytes(valid)
        slot = next(row for row in self.dashboard.pillar_status_snapshot()['pillars']
                    if row['name'] == 'CH1 scheduled slots')
        self.assertEqual(slot['status'], 'HELD_NO_AUTHORIZED_SLOT')
        target = self.root / 'fixture-schedule.json'; target.write_bytes(valid)
        path.unlink(); path.symlink_to(target)
        result = self.dashboard.pillar_status_snapshot()
        slot = next(row for row in result['pillars'] if row['name'] == 'CH1 scheduled slots')
        self.assertEqual(slot['status'], 'HELD_SCHEDULE_UNAVAILABLE')
        self.assertEqual(target.read_bytes(), valid)

    def test_status_api_refuses_ambiguous_reports_and_redacts_audit_errors(self):
        reports = self.root / 'reports'; reports.mkdir(exist_ok=True)
        latest = reports / 'latest.json'
        memory = self.root / 'config/owner-operating-memory.json'
        ledger = self.root / 'config/locked-work-ledger.json'
        memory.write_bytes(b'{"value":1,"value":2}')
        ledger.write_bytes(b'{"fixture":"valid-independent-ledger"}')
        for raw in (b'{"value":1,"value":2}', b'{"value":1e999}', b'[]',
                    b'{}' + b' ' * 2_000_000):
            latest.write_bytes(raw)
            with self.subTest(size=len(raw)), patch('autopilot.server.toonbaazi_audit',
                    side_effect=ValueError('private-fixture-path-and-detail')):
                response = self.request('GET', '/api/status', token=self.dashboard.token)
                self.assertEqual(response['status'], 200)
                self.assertIsNone(response['body']['latest'])
                self.assertIsNone(response['body']['owner_operating_memory'])
                self.assertEqual(response['body']['locked_work_ledger'], {'fixture': 'valid-independent-ledger'})
                self.assertNotIn('private-fixture', json.dumps(response))
                self.assertEqual(latest.read_bytes(), raw)

    def request(self, method, path, *, token=None, cookie=None, body=None):
        handler = object.__new__(self.handler_class)
        payload = body if isinstance(body, bytes) else b"" if body is None else json.dumps(body).encode()
        handler.headers = {"Content-Length": str(len(payload))}
        if token is not None:
            handler.headers["X-Control-Token"] = token
        if cookie is not None:
            handler.headers["Cookie"] = cookie
        handler.path = path
        handler.rfile = io.BytesIO(payload)
        handler.wfile = io.BytesIO()
        response = {"headers": {}}
        handler.send_response = lambda status: response.update(status=status)
        handler.send_header = lambda name, value: response["headers"].update({name: value})
        handler.end_headers = lambda: None
        with contextlib.redirect_stdout(io.StringIO()):
            getattr(handler, "do_" + method)()
        raw = handler.wfile.getvalue().decode()
        try:
            response["body"] = json.loads(raw)
        except ValueError:
            response["body"] = raw
        return response

    def test_memory_read_failures_return_fixed_error_without_claiming_healthy_status(self):
        import sqlite3
        marker = 'fixture-private-database-path'
        for route, method in (('/api/memory', 'facts'), ('/api/status', 'snapshot')):
            for exception in (sqlite3.DatabaseError(marker), ValueError(marker), OSError(marker)):
                with self.subTest(route=route, kind=type(exception).__name__), \
                     patch('autopilot.memory.Memory.' + method, side_effect=exception):
                    response = self.request('GET', route, token=self.dashboard.token)
                    self.assertEqual(response['status'], 503)
                    self.assertEqual(response['body'], {'error': 'Local memory is unavailable.'})
                    self.assertNotIn(marker, json.dumps(response))
                    self.assertEqual(response['headers']['Cache-Control'], 'no-store')

    def test_json_response_rejects_nonfinite_and_recursive_payloads_with_fixed_error(self):
        recursive = []; recursive.append(recursive)
        for value in (float('nan'), float('inf'), float('-inf'), recursive):
            with self.subTest(kind=type(value).__name__), \
                 patch('autopilot.memory.Memory.facts', return_value=[{'value': value}]):
                response = self.request('GET', '/api/memory', token=self.dashboard.token)
            self.assertEqual(response['status'], 500)
            self.assertEqual(response['body'], {'error': 'Response data is invalid or unsafe.'})
            self.assertEqual(response['headers']['Cache-Control'], 'no-store')
        with patch('autopilot.memory.Memory.facts', return_value=[{'value': {'text': 'नमस्ते', 'zero': 0}}]):
            response = self.request('GET', '/api/memory', token=self.dashboard.token)
        self.assertEqual(response['status'], 200)
        self.assertEqual(response['body'], {'facts': [{'value': {'text': 'नमस्ते', 'zero': 0}}]})

    def test_ambiguous_or_deep_command_json_never_claims_or_runs_a_cycle(self):
        command = envelope()
        encoded = json.dumps(command).encode()
        variants = (encoded.replace(b'"action": "safe_cycle"', b'"action": "unsafe", "action": "safe_cycle"'),
                    encoded.replace(b'"external_publish": false', b'"external_publish": true, "external_publish": false'),
                    b'{"x":' + b'[' * 2000 + b'0' + b']' * 2000 + b'}',
                    b'{"x":NaN}', b'{"x":1e9999}', b'{"x":-1e9999}', b'[]')
        for raw in variants:
            with self.subTest(size=len(raw)), \
                 patch.object(self.dashboard.controller, 'assert_safe_cycle') as preflight, \
                 patch.object(self.dashboard.controller, 'run_once') as run:
                result = self.request('POST', '/api/run', token=self.dashboard.token, body=raw)
                self.assertEqual(result['status'], 400)
                preflight.assert_not_called(); run.assert_not_called()
        # Invalid parses do not consume the command ID; exact valid request still works.
        with patch.object(self.dashboard.controller, 'assert_safe_cycle'), \
             patch.object(self.dashboard.controller, 'run_once', return_value={'status': 'fixture'}) as run:
            self.assertEqual(self.request('POST', '/api/run', token=self.dashboard.token, body=command)['status'], 200)
        run.assert_called_once()

    def test_memory_and_status_require_process_token(self):
        for path in ("/api/status", "/api/memory"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path)["status"], 403)
                self.assertEqual(self.request("GET", path, token="wrong")["status"], 403)
        result = self.request("GET", "/api/memory", token=self.dashboard.token)
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["body"]["facts"], [])

    def test_linked_owner_pages_require_session_and_are_not_404(self):
        pages = ("animatic-review.html", "animatic-review-v1.html", "table-read.html", "retention-review.html",
                 "ch2-pre-voice.html", "voice-lab.html", "team-work.html", "score-proof.html",
                 "master-workboard.html", "ultimate-workboard.html", "rough-timing-player.html")
        directory = self.root / "dashboard"
        directory.mkdir()
        for page in pages:
            (directory / page).write_text("<p>fixture</p>")
        denied = self.request("POST", "/api/session", token="wrong")
        self.assertEqual(denied["status"], 403)
        session = self.request("POST", "/api/session", token=self.dashboard.token)
        self.assertEqual(session["status"], 200)
        cookie_header = session["headers"]["Set-Cookie"]
        self.assertIn("HttpOnly", cookie_header)
        self.assertIn("SameSite=Strict", cookie_header)
        cookie = cookie_header.split(";", 1)[0]
        for page in pages:
            with self.subTest(page=page):
                self.assertEqual(self.request("GET", "/" + page)["status"], 403)
                self.assertEqual(self.request("GET", "/" + page, cookie="dashboard_session=wrong")["status"], 403)
                self.assertEqual(self.request("GET", "/" + page, cookie=cookie)["status"], 200)
        # A page session alone never authorizes mutation commands or memory APIs.
        self.assertEqual(self.request("POST", "/api/run", cookie=cookie, body=envelope())["status"], 403)
        self.assertEqual(self.request("GET", "/api/memory", cookie=cookie)["status"], 403)
        cleared = self.request("POST", "/api/session/clear")
        self.assertIn("Max-Age=0", cleared["headers"]["Set-Cookie"])

    def test_historical_package_routes_are_held_before_any_file_read(self):
        # These are synthetic requests. The protected packages themselves are
        # neither created nor read, even with a valid local token or session.
        routes = ("/downloads/ch1-verifier-v10.zip", "/downloads/owner-safe-archive-v1.zip")
        identities = ({}, {"token": "wrong"}, {"token": self.dashboard.token},
                      {"cookie": "dashboard_session=" + self.dashboard._page_session})
        for path in routes:
            for identity in identities:
                with self.subTest(path=path, identity=tuple(identity)), \
                     patch.object(Path, "read_bytes", return_value=b"synthetic-only") as read:
                    response = self.request("GET", path + "?test=synthetic", **identity)
                    self.assertEqual(response["status"], 403)
                    self.assertEqual(response["body"], {"error": "package download held"})
                    read.assert_not_called()

    def test_stop_file_and_environment_block_post_before_cycle(self):
        with patch.object(self.dashboard.controller, "_run_once", return_value={"fixture": True}) as run:
            (self.root / "STOP").touch()
            response = self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())
            self.assertEqual(response["status"], 423)
            self.assertFalse(response["body"]["actions_started"])
            (self.root / "STOP").unlink()
            with patch.dict(os.environ, {"CONTROL_PLANE_STOP": "true"}):
                response = self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())
                self.assertEqual(response["status"], 423)
            run.assert_not_called()

    def test_runtime_and_disk_safety_state_are_rechecked(self):
        controller = self.dashboard.controller
        with patch.object(controller, "_run_once", return_value={"fixture": True}) as run:
            controller.config["autonomy"]["external_publish"] = True
            self.assertEqual(self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())["status"], 409)
            controller.config["autonomy"]["external_publish"] = False
            for invalid in (True, "false", 0, None):
                with self.subTest(external_publish=invalid):
                    config = {"autonomy": {**self.safe_config["autonomy"], "external_publish": invalid}}
                    self.path.write_text(json.dumps(config))
                    self.assertEqual(self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())["status"], 409)
            self.path.write_text(json.dumps({"autonomy": {}}))
            self.assertEqual(self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())["status"], 409)
            run.assert_not_called()

    def test_real_hold_blocks_before_dashboard_command_claim(self):
        with patch.object(self.dashboard.command_gate, "claim") as claim, \
             patch.object(self.dashboard.controller, "_run_once") as run:
            response = self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())
            self.assertEqual(response["status"], 409)
            self.assertIn("cycle writes held", response["body"]["error"])
            self.assertFalse(response["body"]["actions_started"])
            claim.assert_not_called()
            run.assert_not_called()
        self.assertFalse((self.root / "state").exists())
        self.assertFalse((self.root / "reports").exists())

    def test_valid_post_runs_once_and_replay_is_rejected(self):
        # Simulate a future release only to test the command ledger in a
        # disposable fixture; the real cycle hold is tested separately below.
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(self.dashboard.controller, "_run_once", return_value={"fixture": True}) as run:
            command = envelope()
            response = self.request("POST", "/api/run", token=self.dashboard.token, body=command)
            self.assertEqual(response["status"], 200)
            self.assertEqual(response["body"]["report"], {"fixture": True})
            self.assertEqual(self.request("POST", "/api/run", token=self.dashboard.token, body=command)["status"], 409)
            run.assert_called_once()

    def test_stop_between_claim_and_run_is_caught_again(self):
        original = self.dashboard.command_gate.claim
        def set_stop_after_claim(*args, **kwargs):
            result = original(*args, **kwargs)
            (self.root / "STOP").touch()
            return result
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(self.dashboard.command_gate, "claim", side_effect=set_stop_after_claim), \
             patch.object(self.dashboard.controller, "_run_once", return_value={}) as run:
            response = self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())
            self.assertEqual(response["status"], 423)
            run.assert_not_called()

    def test_interrupted_dashboard_cycle_does_not_claim_no_actions(self):
        def interrupt_after_fixture_action():
            (self.root / "synthetic-action").write_text("started", encoding="utf-8")
            raise CycleStopped("fixture stop after action")
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch.object(self.dashboard.controller, "_run_once", side_effect=interrupt_after_fixture_action):
            response = self.request("POST", "/api/run", token=self.dashboard.token, body=envelope())
        self.assertEqual(response["status"], 423)
        self.assertIsNone(response["body"]["actions_started"])
        self.assertTrue((self.root / "synthetic-action").is_file())

    def test_direct_controller_blocks_before_memory_seeding_and_serializes_runs(self):
        controller = self.dashboard.controller
        (self.root / "STOP").mkdir()  # Any STOP entry must block, not only regular files.
        with patch.object(controller, "seed_memory") as seed:
            with self.assertRaises(CycleStopped):
                controller.run_once()
            seed.assert_not_called()
        (self.root / "STOP").rmdir()
        controller._cycle_lock.acquire()
        try:
            with self.assertRaisesRegex(CycleBlocked, "already running"):
                controller.run_once()
        finally:
            controller._cycle_lock.release()

    def test_generated_report_only_uses_actual_creative_result(self):
        controller = self.dashboard.controller
        def agent(_root, _config):
            return AgentResult("creative_room", "ok", {"explored": 7})
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch("autopilot.controller.AGENTS", [agent]), \
             patch("autopilot.controller._pipeline_plan_locked", return_value={"actions": []}):
            controller.run_once()
        report = (self.root / "reports/OWNER-REPORT.md").read_text()
        self.assertIn("reported 7 structural options", report)
        self.assertNotIn("explored 200", report)
        self.assertIn("does not prove one is running", report)
        self.assertNotIn("System will repeat the safe cycle", report)

    def test_pipeline_blocks_and_waiting_make_run_attention(self):
        controller = self.dashboard.controller
        def agent(_root, _config):
            return AgentResult("fixture_agent", "ok", {})
        actions = [{"stage": "publish", "status": "disabled"},
                   {"stage": "backup", "status": "waiting-data"}]
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch("autopilot.controller.AGENTS", [agent]), \
             patch("autopilot.controller._pipeline_plan_locked", return_value={"actions": actions}):
            report = controller.run_once()
        self.assertEqual(report["status"], "attention")
        self.assertEqual(report["pipeline_blocked"], 1)
        self.assertEqual(report["pipeline_waiting"], 1)

    def test_invalid_agent_results_cannot_be_counted_as_green(self):
        controller = self.dashboard.controller
        bad_results = (None, {"status": "ok"}, AgentResult("fixture", "unknown", {}),
                       AgentResult("fixture", [], {}), AgentResult("fixture", "ok", []),
                       AgentResult("", "ok", {}))
        for value in bad_results:
            with self.subTest(value=value):
                def agent(_root, _config):
                    return value
                with patch("autopilot.controller.hold_cycle_writes"), \
                     patch("autopilot.controller.AGENTS", [agent]), \
                     patch("autopilot.controller._pipeline_plan_locked", return_value={"actions": []}):
                    report = controller.run_once()
                self.assertEqual(report["status"], "error")
                self.assertEqual(report["counts"]["error"], 1)
                self.assertEqual(report["counts"]["ok"], 0)

    def test_duplicate_agent_names_and_exceptions_fail_closed_without_echoing_data(self):
        controller = self.dashboard.controller
        def first(_root, _config):
            return AgentResult("same", "ok", {})
        def second(_root, _config):
            return AgentResult("same", "ok", {})
        def throws(_root, _config):
            raise RuntimeError("fixture-sensitive-exception-text")
        with patch("autopilot.controller.hold_cycle_writes"), \
             patch("autopilot.controller.AGENTS", [first, second, throws]), \
             patch("autopilot.controller._pipeline_plan_locked", return_value={"actions": []}):
            report = controller.run_once()
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["counts"]["error"], 2)
        self.assertNotIn("fixture-sensitive-exception-text", json.dumps(report))
        self.assertTrue(any(row["detail"].get("error") == "duplicate agent result name"
                            for row in report["agents"]))

    def test_dashboard_pages_send_the_token_and_offer_no_popup(self):
        root = Path(__file__).resolve().parents[1]
        script = (root / "dashboard/access.js").read_text()
        self.assertIn("sessionStorage", script)
        self.assertIn("X-Control-Token", script)
        self.assertNotIn("prompt(", script)
        for filename in ("index.html", "lock-screen.html"):
            page = (root / "dashboard" / filename).read_text()
            self.assertIn('/dashboard-access.js', page)
            self.assertIn('headers:window.dashboardAccess.headers()', page)
            self.assertIn('dashboardAccessForm', page)


if __name__ == "__main__":
    unittest.main()
