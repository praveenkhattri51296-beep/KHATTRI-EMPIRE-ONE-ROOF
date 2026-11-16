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

    def request(self, method, path, *, token=None, cookie=None, body=None):
        handler = object.__new__(self.handler_class)
        payload = b"" if body is None else json.dumps(body).encode()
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
