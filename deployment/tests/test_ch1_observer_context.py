#!/usr/bin/env python3
"""Disposable tests for the CH1-only, NOT-DEPLOYED context and templates."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import selectors
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "deployment/ch1_observer/stage_context.py"
spec = importlib.util.spec_from_file_location("ch1_context_stage", SOURCE)
assert spec is not None and spec.loader is not None
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux no-follow staging fixture")
class StageContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ch1-context-fixture-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "source"
        self.root.mkdir(mode=0o700)
        self.parent = self.base / "private-output"
        self.parent.mkdir(mode=0o700)
        self.dest = self.parent / "new-context"
        self.pin_bytes = b"synthetic baseline only"
        self.pin = hashlib.sha256(self.pin_bytes).hexdigest()
        for source, _ in stage.SOURCES:
            path = self.root / source
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic source " + source.encode())
        (self.root / "config/ch1-selected-assets.json").write_bytes(self.pin_bytes)
        (self.root / "scripts/ch1_continuity.py").write_text(
            f'PIN_SHA256 = "{self.pin}"\n', encoding="utf-8")
        self.pin_patch = mock.patch.object(stage, "PIN_SHA256", self.pin)
        self.pin_patch.start()
        self.addCleanup(self.pin_patch.stop)

    def test_exact_allowlist_new_private_directory_and_no_unrelated_read(self):
        unrelated = self.root / "unrelated-private-fixture.txt"
        unrelated.write_text("do not read or copy", encoding="utf-8")
        original = stage._read_exact
        observed = []
        def tracked(root, relative):
            observed.append(relative)
            return original(root, relative)
        with mock.patch.object(stage, "_read_exact", side_effect=tracked), \
             mock.patch.object(socket, "socket", side_effect=AssertionError("unexpected network")), \
             mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected process")):
            stage.prepare(self.root, self.dest)
        self.assertEqual(observed, [source for source, _ in stage.SOURCES])
        expected = {target for _, target in stage.SOURCES} | {"scripts/__init__.py"}
        actual = {str(p.relative_to(self.dest)) for p in self.dest.rglob("*") if p.is_file()}
        self.assertEqual(actual, expected)
        for source, target in stage.SOURCES:
            self.assertEqual((self.dest / target).read_bytes(), (self.root / source).read_bytes())
        self.assertEqual((self.dest / "scripts/__init__.py").read_bytes(), b"")
        self.assertEqual((self.dest.stat().st_mode & 0o077), 0)
        self.assertEqual(unrelated.read_text(), "do not read or copy")

    def test_existing_directory_and_its_contents_are_not_replaced(self):
        self.dest.mkdir()
        marker = self.dest / "keep"
        marker.write_text("untouched", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            stage.prepare(self.root, self.dest)
        self.assertEqual(marker.read_text(), "untouched")
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["keep"])

    def test_existing_file_and_symlink_destinations_are_not_followed(self):
        self.dest.write_text("untouched", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            stage.prepare(self.root, self.dest)
        self.assertEqual(self.dest.read_text(), "untouched")
        self.dest.unlink()  # fixture-owned file only
        other = self.parent / "other"
        other.mkdir()
        marker = other / "keep"
        marker.write_text("still here", encoding="utf-8")
        self.dest.symlink_to(other, target_is_directory=True)
        with self.assertRaises(FileExistsError):
            stage.prepare(self.root, self.dest)
        self.assertEqual(marker.read_text(), "still here")
        self.assertEqual(sorted(p.name for p in other.iterdir()), ["keep"])

    def test_symlink_parent_is_rejected(self):
        linked_parent = self.base / "linked-output"
        linked_parent.symlink_to(self.parent, target_is_directory=True)
        with self.assertRaises(OSError):
            stage.prepare(self.root, linked_parent / "new")
        self.assertFalse((self.parent / "new").exists())

    def test_nonprivate_parent_is_rejected(self):
        self.parent.chmod(0o755)
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.dest)
        self.assertFalse(self.dest.exists())

    def test_output_inside_source_and_traversal_are_rejected(self):
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.root / "out")
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.parent / ".." / "other")
        with self.assertRaises(ValueError):
            stage.prepare(self.root, Path("relative-output"))
        self.assertFalse((self.root / "out").exists())

    def test_missing_source_does_not_create_destination(self):
        (self.root / "autopilot/safety.py").unlink()  # synthetic file only
        with self.assertRaises(OSError):
            stage.prepare(self.root, self.dest)
        self.assertFalse(self.dest.exists())

    def test_linked_source_does_not_create_destination(self):
        source = self.root / "autopilot/safety.py"
        source.unlink()  # synthetic file only
        unrelated = self.root / "synthetic-target"
        unrelated.write_text("keep")
        source.symlink_to(unrelated)
        with self.assertRaises(OSError):
            stage.prepare(self.root, self.dest)
        self.assertEqual(unrelated.read_text(), "keep")
        self.assertFalse(self.dest.exists())

    def test_hardlinked_source_does_not_create_destination(self):
        source = self.root / "autopilot/safety.py"
        os.link(source, self.root / "second-link")
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.dest)
        self.assertFalse(self.dest.exists())

    def test_oversized_source_does_not_create_destination(self):
        (self.root / "autopilot/safety.py").write_bytes(b"x" * (stage.MAX_SOURCE_BYTES + 1))
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.dest)
        self.assertFalse(self.dest.exists())

    def test_changed_pin_and_watcher_constant_are_rejected_before_output(self):
        (self.root / "config/ch1-selected-assets.json").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.dest)
        self.assertFalse(self.dest.exists())
        (self.root / "config/ch1-selected-assets.json").write_bytes(self.pin_bytes)
        (self.root / "scripts/ch1_continuity.py").write_text("no matching pin")
        with self.assertRaises(ValueError):
            stage.prepare(self.root, self.dest)
        self.assertFalse(self.dest.exists())

    def test_source_replaced_during_read_is_rejected(self):
        source = self.root / "autopilot/safety.py"
        previous = self.root / "autopilot/synthetic-old"
        original_read = os.read
        replaced = False
        def swap_then_read(fd, amount):
            nonlocal replaced
            if not replaced:
                replaced = True
                source.rename(previous)  # synthetic fixture files only
                source.write_bytes(b"different synthetic file")
            return original_read(fd, amount)
        with mock.patch.object(stage.os, "read", side_effect=swap_then_read):
            with self.assertRaises(ValueError):
                stage._read_exact(self.root, "autopilot/safety.py")
        self.assertTrue(replaced)
        self.assertTrue(previous.exists())

    def test_short_writes_are_completed_without_touching_other_files(self):
        real_write = os.write
        keep = self.parent / "untouched"
        keep.write_text("keep", encoding="utf-8")
        with mock.patch.object(stage.os, "write", side_effect=lambda fd, value: real_write(fd, value[:2])):
            stage.prepare(self.root, self.dest)
        self.assertEqual((self.dest / "config/ch1-selected-assets.json").read_bytes(), self.pin_bytes)
        self.assertEqual(keep.read_text(), "keep")

    def test_write_new_does_not_follow_an_existing_output_link(self):
        victim = self.parent / "victim"
        victim.write_text("keep", encoding="utf-8")
        (self.parent / "link").symlink_to(victim)
        directory = stage._directory(self.parent)
        try:
            with self.assertRaises(FileExistsError):
                stage._write_new(directory, "link", b"replace")
        finally:
            os.close(directory)
        self.assertEqual(victim.read_text(), "keep")

    def test_write_failure_leaves_only_a_new_partial_folder_and_no_cleanup(self):
        keep = self.parent / "untouched"
        keep.write_text("keep", encoding="utf-8")
        with mock.patch.object(stage, "_write_new", side_effect=OSError("synthetic failure")):
            with self.assertRaises(OSError):
                stage.prepare(self.root, self.dest)
        self.assertTrue(self.dest.is_dir())
        self.assertEqual(keep.read_text(), "keep")

    def test_cli_error_is_fixed_does_not_echo_path_or_exception(self):
        output = io.StringIO()
        with mock.patch.object(stage, "prepare", side_effect=OSError("private fixture detail")), \
             contextlib.redirect_stderr(output):
            result = stage.main(["--output", "/synthetic-private/path"])
        self.assertEqual(result, 2)
        self.assertNotIn("synthetic-private", output.getvalue())
        self.assertNotIn("private fixture detail", output.getvalue())
        self.assertIn("CH1_CONTEXT_BLOCKED", output.getvalue())

    def test_prepared_real_worker_observes_only_synthetic_media_then_stops(self):
        # Copy only the known source files from this disposable fixture tree.
        for source, _ in stage.SOURCES:
            if source != "config/ch1-selected-assets.json":
                (self.root / source).write_bytes((ROOT / source).read_bytes())
        keys = ("A_video", "A_voice", "B_video", "B_voice", "C_video", "C_voice")
        media = self.base / "synthetic-media"
        media.mkdir(mode=0o700)
        original_media = {}
        rows = []
        for key in keys:
            data = ("synthetic-media-" + key).encode()
            name = "test_" + key + (".mp4" if key.endswith("video") else ".mp3")
            (media / name).write_bytes(data)
            original_media[name] = data
            rows.append({"key": key, "name": name, "bytes": len(data),
                         "sha256": hashlib.sha256(data).hexdigest(),
                         "dropbox_content_hash": hashlib.sha256(hashlib.sha256(data).digest()).hexdigest(),
                         "drive_id": "fixture-" + key, "dropbox_id": "id:fixture-" + key})
        pin_doc = {"schema": 1, "channel": "CH1", "scope": "selected_preview_media_only",
                   "source": "owner-selected-lock-record", "source_drive_id": "1RigpheV8ukCKQnp5TzPYxkKclMFhGBnR",
                   "source_record_sha256": "a" * 64, "assets": rows}
        pin_bytes = json.dumps(pin_doc, separators=(",", ":")).encode()
        new_pin = hashlib.sha256(pin_bytes).hexdigest()
        (self.root / "config/ch1-selected-assets.json").write_bytes(pin_bytes)
        watcher = self.root / "scripts/ch1_continuity.py"
        code = watcher.read_text(encoding="utf-8")
        # setUp patches stage.PIN_SHA256 to a different synthetic pin, so find
        # the one source constant without reading any actual selected media.
        matches = re.findall(r'PIN_SHA256 = "[a-f0-9]{64}"', code)
        self.assertEqual(len(matches), 1)
        watcher.write_text(code.replace(matches[0], f'PIN_SHA256 = "{new_pin}"'), encoding="utf-8")
        with mock.patch.object(stage, "PIN_SHA256", new_pin):
            stage.prepare(self.root, self.dest)
        command = [sys.executable, "-I", "-B", str(self.dest / "scripts/ch1_session_observer.py"),
                   "--media-dir", str(media), "--interval", "30", "--max-silence", "60"]
        env = {"PATH": os.defpath, "SYNTHETIC_PRIVATE_TOKEN": "must-not-appear"}
        process = subprocess.Popen(command, cwd=self.dest, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True, bufsize=0)
        chunks = bytearray()
        try:
            deadline = time.monotonic() + 5
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while b'"FIRST_LOCAL_MATCH"' not in chunks and time.monotonic() < deadline:
                    for _key, _mask in selector.select(max(0, deadline - time.monotonic())):
                        chunk = os.read(process.stdout.fileno(), 4096)
                        if not chunk:
                            break
                        chunks.extend(chunk)
                        self.assertLess(len(chunks), 8192)
                    if process.poll() is not None:
                        break
            self.assertIn(b'"FIRST_LOCAL_MATCH"', chunks)
            process.send_signal(signal.SIGTERM)
            rest, _ = process.communicate(timeout=5)
            chunks.extend(rest)
            self.assertEqual(process.returncode, 2)
            events = [json.loads(line) for line in chunks.splitlines()]
            self.assertEqual([(e["state"], e["reason"]) for e in events],
                             [("STARTING", "WAITING_FOR_LOCAL_PROBE"), ("OBSERVED", "FIRST_LOCAL_MATCH"),
                              ("STOPPED", "STOP_REQUESTED")])
            self.assertNotIn(b"must-not-appear", chunks)
            self.assertTrue(all(e["external_alert_delivered"] is False and e["independent_host"] is False
                                for e in events))
            for name, data in original_media.items():
                self.assertEqual((media / name).read_bytes(), data)
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()


class ObserverTemplateTests(unittest.TestCase):
    def test_dockerfile_copies_only_runtime_code_and_selection_metadata(self):
        text = (ROOT / "deployment/ch1_observer/Dockerfile").read_text(encoding="utf-8")
        commands = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        copies = [line for line in commands if line.upper().startswith(("COPY ", "ADD "))]
        self.assertEqual(copies, [
            "COPY --chown=65532:65532 autopilot/__init__.py autopilot/safety.py /app/autopilot/",
            "COPY --chown=65532:65532 scripts/__init__.py scripts/ch1_continuity.py scripts/ch1_session_observer.py /app/scripts/",
            "COPY --chown=65532:65532 config/ch1-selected-assets.json /app/config/ch1-selected-assets.json",
        ])
        self.assertIn("USER 65532:65532", commands)
        self.assertIn('"/app/scripts/ch1_session_observer.py"', text)
        self.assertIn('"/mnt/ch1-input"', text)
        self.assertNotIn("main.py", text)
        self.assertNotIn("RUN ", "\n".join(commands))

    def test_dockerignore_contains_only_expected_inclusions(self):
        lines = [line.strip() for line in (ROOT / "deployment/ch1_observer/.dockerignore").read_text().splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(lines, ["**", "!Dockerfile", "!autopilot", "!autopilot/__init__.py", "!autopilot/safety.py",
                                 "!scripts", "!scripts/__init__.py", "!scripts/ch1_continuity.py",
                                 "!scripts/ch1_session_observer.py", "!config", "!config/ch1-selected-assets.json"])

    def test_railway_worker_is_separate_single_replica_with_restart_held(self):
        text = (ROOT / "deployment/railway/ch1-observer.ts").read_text(encoding="utf-8")
        for expected in ('export const partial = "creator-ch1-local-observer"',
                         'service("creator-ch1-local-observer"', 'builder: "DOCKERFILE"',
                         'numReplicas: 1', 'restartPolicyType: "NEVER"'):
            self.assertIn(expected, text)
        for absent in ('source:', 'volumeMounts:', 'domains:', 'env:', 'healthcheckPath:', 'main.py'):
            self.assertNotIn(absent, text)

    def test_vps_unit_runs_only_ch1_observer_and_holds_attention(self):
        text = (ROOT / "deployment/vps/ch1-local-observer.service.example").read_text(encoding="utf-8")
        for expected in ("User=creator-ch1", "Group=creator-ch1", "PrivateNetwork=true",
                         "ReadOnlyPaths=/opt/creator-ch1 /var/lib/creator-ch1/input", "ProtectSystem=strict",
                         "RestrictAddressFamilies=AF_UNIX", "Restart=on-abnormal", "RestartPreventExitStatus=1 2",
                         "SuccessExitStatus=2", "StartLimitBurst=3", "KillMode=control-group",
                         "ExecStart=/usr/bin/python3 -I -B /opt/creator-ch1/scripts/ch1_session_observer.py"):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        self.assertNotIn("main.py", text)
        self.assertNotIn("ExecStartPre=", text)
        self.assertEqual(sum(line.startswith("ExecStart=") for line in text.splitlines()), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
