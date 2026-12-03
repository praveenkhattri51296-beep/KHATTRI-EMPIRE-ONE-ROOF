"""Synthetic-only tests for the session-local CH1 heartbeat observer."""
import hashlib
import io
import json
import os
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import ch1_continuity as ch1
from scripts import ch1_session_observer as observer

NOW = datetime(2026, 11, 13, 12, 0, tzinfo=timezone.utc)


def event(sequence=1, now=NOW):
    return {"schema": 1, "event": "ch1_probe", "sequence": sequence,
            "observed_at": now.isoformat(), "clock": ch1.CLOCK, "scope": ch1.SCOPE,
            "pins": "MATCH", "assets": {key: "MATCH" for key in ch1.ASSET_KEYS},
            "status": "MATCH"}


def raw(value):
    return json.dumps(value).encode("utf-8")


class EventClassificationTests(unittest.TestCase):
    def classify(self, value, seq=1, now=NOW):
        return observer.classify_event(raw(value), seq, max_age_seconds=60, now=now)

    def test_matching_event_and_exact_sequence(self):
        self.assertEqual(self.classify(event()), "MATCH")
        self.assertEqual(self.classify(event(2), seq=2), "MATCH")

    def test_duplicate_or_gapped_sequence_is_not_a_new_heartbeat(self):
        self.assertEqual(self.classify(event(1), seq=2), "SEQUENCE_ERROR")
        self.assertEqual(self.classify(event(3), seq=2), "SEQUENCE_ERROR")
        self.assertEqual(self.classify(event(), seq=True), "INVALID_EVENT")

    def test_drift_missing_and_blocked_are_attention(self):
        drift = event()
        drift["assets"]["B_voice"] = "DRIFT"
        drift["status"] = "ATTENTION"
        missing = event()
        missing["assets"]["A_video"] = "MISSING"
        missing["status"] = "ATTENTION"
        blocked = event()
        blocked["pins"] = "BLOCKED"
        blocked["assets"] = {key: "UNAVAILABLE" for key in ch1.ASSET_KEYS}
        blocked["status"] = "BLOCKED"
        for value in (drift, missing, blocked):
            with self.subTest(value=value):
                self.assertEqual(self.classify(value), "CHECK_ATTENTION")

    def test_fake_match_inconsistent_with_assets_is_invalid(self):
        value = event()
        value["assets"]["C_video"] = "DRIFT"
        self.assertEqual(self.classify(value), "INVALID_EVENT")

    def test_stale_and_future_clock_are_not_matches(self):
        self.assertEqual(self.classify(event(now=NOW - timedelta(seconds=61))), "CLOCK_OR_STALE")
        self.assertEqual(self.classify(event(now=NOW + timedelta(seconds=31))), "CLOCK_OR_STALE")

    def test_bad_schema_values_and_extra_fields_fail_closed(self):
        variants = []
        value = event(); value["schema"] = True; variants.append(value)
        value = event(); value["sequence"] = True; variants.append(value)
        value = event(); value["scope"] = "all-cloud"; variants.append(value)
        value = event(); value["observed_at"] = "2026-11-13T00:00:00"; variants.append(value)
        value = event(); value["untrusted"] = "fixture-secret"; variants.append(value)
        value = event(); del value["assets"]["C_voice"]; variants.append(value)
        for value in variants:
            with self.subTest(value=value):
                self.assertEqual(self.classify(value), "INVALID_EVENT")

    def test_duplicate_json_fields_oversize_and_nonfinite_fail_closed(self):
        for value in (b'{"schema":1,"schema":1}', b'{"x":NaN}', b"a" * (observer.MAX_LINE + 1)):
            with self.subTest(size=len(value)):
                self.assertEqual(observer.classify_event(value, 1, now=NOW), "INVALID_EVENT")

    def test_stop_event_has_exact_shape_and_timezone(self):
        stopped = {"schema": 1, "event": "ch1_worker_stopped", "observed_at": NOW.isoformat(),
                   "clock": ch1.CLOCK, "scope": ch1.SCOPE}
        self.assertEqual(self.classify(stopped), "STOP_REQUESTED")
        stopped["observed_at"] = "2026-11-13T12:00:00"
        self.assertEqual(self.classify(stopped), "INVALID_EVENT")
        stopped["observed_at"] = NOW.isoformat(); stopped["extra"] = "ignored?"
        self.assertEqual(self.classify(stopped), "INVALID_EVENT")

    def test_status_diagnostics_have_only_fixed_fields(self):
        output = io.StringIO()
        with patch("sys.stdout", output):
            observer._emit("fixture-secret", "https://fixture.invalid/private")
        data = json.loads(output.getvalue())
        self.assertEqual((data["state"], data["reason"]), ("ATTENTION", "OBSERVER_UNAVAILABLE"))
        self.assertFalse(data["source_authenticated"])
        self.assertFalse(data["independent_host"])
        self.assertFalse(data["external_alert_delivered"])
        self.assertFalse(data["cloud_uptime_verified"])
        self.assertNotIn("fixture-secret", output.getvalue())
        self.assertNotIn("https://", output.getvalue())


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux pipe selector fixture")
class SyntheticChildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ch1-observer-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {"CONTROL_PLANE_STOP": "", "SYNTHETIC_PRIVATE_TOKEN": "never-copy"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.events = []

    def supervise(self, code, timeout=0.35):
        command = [sys.executable, "-B", "-u", "-c", code]
        result = observer.supervise(command, root=self.root, max_silence=timeout,
                                    max_age_seconds=60, emit=lambda *args: self.events.append(args))
        return result

    def live_event(self, seq=1):
        return event(seq, datetime.now(timezone.utc))

    def test_quiet_hung_child_triggers_one_timeout_and_is_reaped(self):
        captured = []
        real_popen = subprocess.Popen
        def start(*args, **kwargs):
            child = real_popen(*args, **kwargs)
            captured.append(child)
            return child
        start_time = time.monotonic()
        with patch.object(observer.subprocess, "Popen", side_effect=start):
            code = self.supervise("import time; time.sleep(30)", timeout=0.2)
        self.assertEqual(code, 1)
        self.assertLess(time.monotonic() - start_time, 5)
        self.assertEqual(self.events, [("STARTING", "WAITING_FOR_LOCAL_PROBE"),
                                       ("ATTENTION", "HEARTBEAT_MISSED")])
        self.assertEqual(len(captured), 1)
        self.assertIsNotNone(captured[0].poll())

    def test_healthy_events_are_silent_after_first_and_deadline_uses_monotonic(self):
        lines = "".join(json.dumps(self.live_event(i)) + "\n" for i in range(1, 4))
        code = f"import sys,time; sys.stdout.write({lines!r}); sys.stdout.flush(); time.sleep(30)"
        self.assertEqual(self.supervise(code, timeout=0.2), 1)
        self.assertEqual(self.events, [("STARTING", "WAITING_FOR_LOCAL_PROBE"),
                                       ("OBSERVED", "FIRST_LOCAL_MATCH"),
                                       ("ATTENTION", "HEARTBEAT_MISSED")])

    def test_exited_worker_is_attention_not_green(self):
        self.assertEqual(self.supervise("pass"), 1)
        self.assertIn(self.events[-1], (("ATTENTION", "WORKER_STREAM_CLOSED"),
                                       ("ATTENTION", "WORKER_EXITED")))

    def test_closed_stream_does_not_claim_child_has_exited(self):
        code = "import os,time; os.close(1); time.sleep(30)"
        self.assertEqual(self.supervise(code), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "WORKER_STREAM_CLOSED"))

    def test_exited_direct_child_with_silently_inherited_pipe_is_detected(self):
        read_fd, write_fd = os.pipe()
        read_stream = os.fdopen(read_fd, "rb", buffering=0)
        class ExitedWithOpenPipe:
            stdout = read_stream
            def poll(self): return 0
        try:
            with patch.object(observer, "POLL_SECONDS", 0.02):
                result = observer._read_worker(ExitedWithOpenPipe(), self.root, 1.0, 60,
                                               lambda *args: self.events.append(args))
            self.assertEqual(result, ("WORKER_EXITED", 1))
        finally:
            read_stream.close()
            os.close(write_fd)

    def test_exited_child_cannot_use_inherited_pipe_to_report_a_match(self):
        read_fd, write_fd = os.pipe()
        read_stream = os.fdopen(read_fd, "rb", buffering=0)
        class ExitedWithBufferedPipe:
            stdout = read_stream
            def poll(self): return 0
        try:
            os.write(write_fd, raw(self.live_event()) + b"\n")
            result = observer._read_worker(ExitedWithBufferedPipe(), self.root, 1.0, 60,
                                           lambda *args: self.events.append(args))
            self.assertEqual(result, ("WORKER_EXITED", 1))
            self.assertEqual(self.events, [])
        finally:
            read_stream.close()
            os.close(write_fd)

    def test_partial_output_never_refreshes_the_heartbeat(self):
        code = "import sys,time; [(sys.stdout.write('x'), sys.stdout.flush(), time.sleep(.04)) for _ in range(50)]"
        self.assertEqual(self.supervise(code, timeout=0.25), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "HEARTBEAT_MISSED"))

    def test_truncated_line_is_attention(self):
        code = "import os,sys,time; sys.stdout.write('{'); sys.stdout.flush(); os.close(1); time.sleep(30)"
        self.assertEqual(self.supervise(code), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "TRUNCATED_EVENT"))

    def test_oversized_line_is_attention_and_child_is_stopped(self):
        code = "import sys,time; sys.stdout.write('x'*20000+'\\n'); sys.stdout.flush(); time.sleep(30)"
        self.assertEqual(self.supervise(code), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "INVALID_EVENT"))

    def test_malformed_child_output_is_not_echoed(self):
        secret = "fixture-private-token"
        code = f"import time; print({secret!r}, flush=True); time.sleep(30)"
        self.assertEqual(self.supervise(code), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "INVALID_EVENT"))
        self.assertNotIn(secret, repr(self.events))

    def test_replayed_sequence_stops_observer(self):
        line = json.dumps(self.live_event()) + "\n"
        code = f"import sys,time; sys.stdout.write({(line * 2)!r}); sys.stdout.flush(); time.sleep(30)"
        self.assertEqual(self.supervise(code), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "SEQUENCE_ERROR"))
        self.assertEqual(self.events.count(("OBSERVED", "FIRST_LOCAL_MATCH")), 1)

    def test_drift_event_stops_observer_without_touching_files(self):
        value = self.live_event()
        value["assets"]["A_voice"] = "DRIFT"; value["status"] = "ATTENTION"
        code = f"import sys,time; print({json.dumps(value)!r}, flush=True); time.sleep(30)"
        marker = self.root / "synthetic-original"
        marker.write_bytes(b"preserve")
        self.assertEqual(self.supervise(code), 1)
        self.assertEqual(self.events[-1], ("ATTENTION", "CHECK_ATTENTION"))
        self.assertEqual(marker.read_bytes(), b"preserve")

    def test_stop_marker_is_inert_and_worker_still_starts(self):
        # Owner policy (safety.stop_requested): stop markers never halt continuous runs.
        (self.root / "STOP").write_text("fixture")
        self.assertEqual(self.supervise("pass"), 1)
        self.assertNotIn(("STOPPED", "STOP_REQUESTED"), self.events)
        self.assertEqual(self.events[0], ("STARTING", "WAITING_FOR_LOCAL_PROBE"))

    def test_stop_marker_during_watch_is_inert_and_never_reports_stopped(self):
        marker = self.root / "STOP"
        timer = threading.Timer(0.1, lambda: marker.write_text("fixture"))
        timer.start()
        self.addCleanup(timer.cancel)
        try:
            self.assertEqual(self.supervise("import time; time.sleep(30)", timeout=3), 1)
        finally:
            timer.join(timeout=2)
        self.assertNotIn(("STOPPED", "STOP_REQUESTED"), self.events)

    def test_child_environment_does_not_inherit_sensitive_variables(self):
        value = self.live_event()
        line = json.dumps(value)
        code = ("import os,sys,time; "
                f"print({line!r} if 'SYNTHETIC_PRIVATE_TOKEN' not in os.environ else 'leaked', flush=True); "
                "time.sleep(30)")
        self.assertEqual(self.supervise(code, timeout=0.2), 1)
        self.assertIn(("OBSERVED", "FIRST_LOCAL_MATCH"), self.events)
        self.assertNotIn("never-copy", repr(self.events))

    def test_no_shell_and_no_parent_credentials_in_child_options(self):
        captured = []
        real_popen = subprocess.Popen
        def start(*args, **kwargs):
            captured.append(kwargs)
            return real_popen(*args, **kwargs)
        with patch.object(observer.subprocess, "Popen", side_effect=start):
            self.assertEqual(self.supervise("pass"), 1)
        self.assertFalse(captured[0].get("shell", False))
        self.assertNotIn("SYNTHETIC_PRIVATE_TOKEN", captured[0]["env"])
        self.assertEqual(captured[0]["stdin"], subprocess.DEVNULL)
        self.assertEqual(captured[0]["stderr"], subprocess.DEVNULL)

    def test_unsupported_platform_and_invalid_timeout_do_not_spawn(self):
        for silence in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(silence=silence), patch.object(observer.subprocess, "Popen") as start:
                self.assertEqual(observer.supervise([sys.executable], root=self.root, max_silence=silence,
                                                   max_age_seconds=60, emit=lambda *x: self.events.append(x)), 1)
                start.assert_not_called()
        with patch.object(observer.sys, "platform", "win32"), patch.object(observer.subprocess, "Popen") as start:
            self.assertEqual(self.supervise("pass"), 1)
            start.assert_not_called()

    def test_unconfirmed_child_termination_is_not_reported_as_success(self):
        class Stuck:
            def poll(self): return None
            def terminate(self): pass
            def kill(self): pass
            def wait(self, timeout): raise subprocess.TimeoutExpired("synthetic", timeout)
        self.assertFalse(observer._stop_child(Stuck()))

    def test_spawn_failure_is_fixed_diagnostic(self):
        with patch.object(observer.subprocess, "Popen", side_effect=OSError("private fixture path")):
            self.assertEqual(self.supervise("pass"), 1)
        self.assertEqual(self.events, [("ATTENTION", "OBSERVER_UNAVAILABLE")])
        self.assertNotIn("private fixture path", repr(self.events))


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux synthetic integration fixture")
class RealWatcherIntegrationTests(unittest.TestCase):
    """Run the actual CLI against six synthetic files and a synthetic pin file.

    Only the temporary copy of the pin digest is changed. No selected owner
    media or provider is accessed by these tests.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ch1-observer-integration-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        source = Path(__file__).resolve().parents[1]
        for relative in ("scripts/ch1_continuity.py", "scripts/ch1_session_observer.py",
                         "autopilot/__init__.py", "autopilot/safety.py"):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / relative, target)
        (self.root / "scripts/__init__.py").write_text("", encoding="utf-8")
        self.media = self.root / "synthetic-media"
        self.media.mkdir()
        assets = []
        self.content = {}
        for key in ch1.ASSET_KEYS:
            data = ("disposable-fixture-" + key).encode()
            name = "fixture_" + key + (".mp4" if key.endswith("video") else ".mp3")
            (self.media / name).write_bytes(data)
            self.content[name] = data
            assets.append({"key": key, "name": name, "bytes": len(data),
                           "sha256": hashlib.sha256(data).hexdigest(),
                           "dropbox_content_hash": hashlib.sha256(hashlib.sha256(data).digest()).hexdigest(),
                           "drive_id": "fixture-" + key, "dropbox_id": "id:fixture-" + key})
        pin_doc = {"schema": 1, "channel": "CH1", "scope": "selected_preview_media_only",
                   "source": "owner-selected-lock-record",
                   "source_drive_id": "1RigpheV8ukCKQnp5TzPYxkKclMFhGBnR",
                   "source_record_sha256": "a" * 64, "assets": assets}
        pin_bytes = raw(pin_doc)
        (self.root / "config").mkdir()
        (self.root / "config/ch1-selected-assets.json").write_bytes(pin_bytes)
        watcher = self.root / "scripts/ch1_continuity.py"
        code = watcher.read_text(encoding="utf-8")
        old_pin = f'PIN_SHA256 = "{ch1.PIN_SHA256}"'
        self.assertEqual(code.count(old_pin), 1)
        watcher.write_text(code.replace(old_pin, f'PIN_SHA256 = "{hashlib.sha256(pin_bytes).hexdigest()}"'),
                           encoding="utf-8")
        self.command = [sys.executable, "-B", str(self.root / "scripts/ch1_session_observer.py"),
                        "--media-dir", str(self.media), "--interval", "30", "--max-silence", "60"]
        self.environment = {"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}

    def test_actual_cli_and_worker_read_synthetic_files_then_sigterm_cleanly(self):
        process = subprocess.Popen(self.command, cwd=self.root, env=self.environment, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True, bufsize=0)
        chunks = bytearray()
        try:
            deadline = time.monotonic() + 5
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while b'"FIRST_LOCAL_MATCH"' not in chunks and time.monotonic() < deadline:
                    for _key, _mask in selector.select(max(0, deadline - time.monotonic())):
                        data = os.read(process.stdout.fileno(), 4096)
                        if not data:
                            break
                        chunks.extend(data)
                        self.assertLess(len(chunks), 8192)
                    if process.poll() is not None:
                        break
            self.assertIn(b'"FIRST_LOCAL_MATCH"', chunks)
            process.send_signal(signal.SIGTERM)
            rest, _ = process.communicate(timeout=5)
            chunks.extend(rest)
            self.assertEqual(process.returncode, 2)
            values = [json.loads(line) for line in chunks.splitlines()]
            self.assertEqual([(value["state"], value["reason"]) for value in values],
                             [("STARTING", "WAITING_FOR_LOCAL_PROBE"),
                              ("OBSERVED", "FIRST_LOCAL_MATCH"), ("STOPPED", "STOP_REQUESTED")])
            self.assertTrue(all(value["source_authenticated"] is False
                                and value["independent_host"] is False
                                and value["external_alert_delivered"] is False for value in values))
            self.assertNotIn(b"disposable-fixture", chunks)
            for name, data in self.content.items():
                self.assertEqual((self.media / name).read_bytes(), data)
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()

    def test_actual_worker_detects_drift_without_repair(self):
        target = self.media / "fixture_B_voice.mp3"
        target.write_bytes(b"different-synthetic-bytes")
        result = subprocess.run(self.command, cwd=self.root, env=self.environment, capture_output=True, timeout=5)
        values = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(result.returncode, 1)
        self.assertEqual([(value["state"], value["reason"]) for value in values],
                         [("STARTING", "WAITING_FOR_LOCAL_PROBE"), ("ATTENTION", "CHECK_ATTENTION")])
        self.assertEqual(target.read_bytes(), b"different-synthetic-bytes")
        self.assertNotIn(b"fixture_B_voice", result.stdout)

    def test_actual_worker_reports_missing_without_deletion_claim(self):
        # The missing file is synthetic and exists only in this private fixture.
        (self.media / "fixture_C_video.mp4").unlink()
        result = subprocess.run(self.command, cwd=self.root, env=self.environment, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1])["reason"], "CHECK_ATTENTION")
        self.assertNotIn(b"deleted", result.stdout.lower())

    def test_cli_rejects_deadline_not_larger_than_interval(self):
        command = self.command.copy()
        command[-3] = "60"
        result = subprocess.run(command, cwd=self.root, env=self.environment, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
