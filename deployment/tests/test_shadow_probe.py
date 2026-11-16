#!/usr/bin/env python3
"""Synthetic loopback tests for the NOT-DEPLOYED hosting shadow.

This file does not start the existing dashboard/controller, read project data,
contact a provider, build a container, or verify real hosting.
"""
from __future__ import annotations

import ast
import contextlib
import http.client
import importlib.util
import io
import json
import os
import select
import socket
import subprocess
import sys
import threading
import tomllib
import unittest
from pathlib import Path
from unittest import mock

DEPLOY = Path(__file__).resolve().parents[1]
SHADOW = DEPLOY / "shadow"
SOURCE = SHADOW / "shadow_probe.py"
spec = importlib.util.spec_from_file_location("hosting_shadow_probe", SOURCE)
assert spec is not None and spec.loader is not None
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class SettingsTests(unittest.TestCase):
    def test_mode_must_be_explicit(self):
        for mode in (None, "", "true", "0", "production", "1 "):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                probe.settings({"SHADOW_PROBE_MODE": mode})

    def test_defaults_are_loopback_and_unprivileged_port(self):
        self.assertEqual(probe.settings({"SHADOW_PROBE_MODE": "1"}), ("127.0.0.1", 8080))

    def test_railway_bind_and_port_can_be_supplied(self):
        self.assertEqual(probe.settings({"SHADOW_PROBE_MODE": "1", "SHADOW_BIND": "0.0.0.0",
                                         "PORT": "65535"}), ("0.0.0.0", 65535))
        self.assertEqual(probe.settings({"SHADOW_PROBE_MODE": "1", "PORT": "1"})[1], 1)

    def test_other_bind_names_are_rejected_without_echo(self):
        for host in ("localhost", "::1", "10.0.0.1", "", "127.0.0.1 ", "secret-test-host"):
            with self.subTest(host=host), self.assertRaises(ValueError) as caught:
                probe.settings({"SHADOW_PROBE_MODE": "1", "SHADOW_BIND": host})
            if host:
                self.assertNotIn(host, str(caught.exception))

    def test_invalid_ports_are_rejected_without_echo(self):
        for port in ("", "0", "65536", "-1", "+1", " 42", "42\n", "001000",
                     "1e3", "\u0661", "secret-port", None, 8080, True):
            with self.subTest(port=port), self.assertRaises(ValueError) as caught:
                probe.settings({"SHADOW_PROBE_MODE": "1", "PORT": port})
            if isinstance(port, str) and port:
                self.assertNotIn(port, str(caught.exception))

    def test_only_three_config_keys_are_consulted(self):
        class Guarded(dict):
            def get(self, key, default=None):
                if key not in {"SHADOW_PROBE_MODE", "SHADOW_BIND", "PORT"}:
                    raise AssertionError("unexpected environment access")
                return super().get(key, default)
        self.assertEqual(probe.settings(Guarded(SHADOW_PROBE_MODE="1", SECRET="synthetic")),
                         ("127.0.0.1", 8080))

    def test_invalid_mode_stops_before_server_and_does_not_echo_values(self):
        errors = io.StringIO()
        with mock.patch.dict(os.environ, {"SHADOW_PROBE_MODE": "sentinel-private"}, clear=True), \
             mock.patch.object(probe, "ProbeServer") as server, \
             contextlib.redirect_stderr(errors):
            self.assertEqual(probe.main(), 2)
        server.assert_not_called()
        self.assertEqual(errors.getvalue().strip(), "SHADOW_PROBE_START_BLOCKED")
        self.assertNotIn("sentinel-private", errors.getvalue())

    def test_bind_error_is_fixed_and_does_not_echo_exception(self):
        errors = io.StringIO()
        with mock.patch.dict(os.environ, {"SHADOW_PROBE_MODE": "1"}, clear=True), \
             mock.patch.object(probe, "ProbeServer", side_effect=OSError("synthetic-private-detail")), \
             contextlib.redirect_stderr(errors):
            self.assertEqual(probe.main(), 2)
        self.assertEqual(errors.getvalue().strip(), "SHADOW_PROBE_START_BLOCKED")
        self.assertNotIn("synthetic-private-detail", errors.getvalue())


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = probe.ProbeServer(("127.0.0.1", 0), probe.ProbeHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        if cls.thread.is_alive():
            raise RuntimeError("synthetic probe did not stop")

    def request(self, method: str, path: str, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_liveness_only_reports_this_probe(self):
        status, headers, body = self.request("GET", "/livez")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        data = json.loads(body)
        self.assertEqual(data["scope"], "probe-only")
        self.assertIs(data["automation_started"], False)
        self.assertIs(data["ecosystem_verified"], False)

    def test_readiness_stays_held(self):
        status, _, body = self.request("GET", "/readyz")
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body)["reason"], "ECOSYSTEM_NOT_VERIFIED")
        self.assertIs(json.loads(body)["automation_started"], False)

    def test_head_keeps_status_without_response_body(self):
        status, headers, body = self.request("HEAD", "/readyz")
        self.assertEqual(status, 503)
        self.assertEqual(body, b"")
        self.assertEqual(int(headers["Content-Length"]), len(probe.HELD))

    def test_unknown_path_and_query_are_not_reflected_or_logged(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            status, _, body = self.request("GET", "/livez?key=synthetic-private",
                                           headers={"X-Test": "synthetic-private"})
        self.assertEqual(status, 404)
        self.assertNotIn(b"synthetic-private", body)
        self.assertNotIn("synthetic-private", stderr.getvalue())

    def test_unrelated_paths_have_no_handler(self):
        for path in ("/", "/api/status", "/downloads/test.zip", "/health"):
            with self.subTest(path=path):
                status, _, body = self.request("GET", path)
                self.assertEqual((status, body), (404, probe.NOT_FOUND))

    def test_write_methods_are_rejected(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"):
            with self.subTest(method=method):
                status, headers, body = self.request(method, "/livez", body=b"synthetic-private")
                self.assertEqual(status, 405)
                self.assertEqual(headers["Allow"], "GET, HEAD")
                self.assertNotIn(b"synthetic-private", body)

    def test_unknown_method_returns_fixed_error(self):
        status, _, body = self.request("SYNTHETICSECRET", "/livez")
        self.assertEqual(status, 501)
        self.assertEqual(body, probe.ERROR)
        self.assertNotIn(b"SYNTHETICSECRET", body)

    def test_actual_process_uses_only_synthetic_environment(self):
        with socket.socket() as candidate:
            candidate.bind(("127.0.0.1", 0))
            port = candidate.getsockname()[1]
        env = {"PATH": os.defpath, "SHADOW_PROBE_MODE": "1", "SHADOW_BIND": "127.0.0.1",
               "PORT": str(port), "SYNTHETIC_SECRET": "do-not-print-test-value"}
        process = subprocess.Popen([sys.executable, "-I", "-B", str(SOURCE)], env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        output = errors = ""
        try:
            readable, _, _ = select.select([process.stdout], [], [], 5)
            self.assertTrue(readable, "synthetic shadow process did not start")
            output = process.stdout.readline()
            self.assertIn("SHADOW_PROBE_ONLY", output)
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                connection.request("GET", "/readyz")
                response = connection.getresponse()
                self.assertEqual(response.status, 503)
                self.assertNotIn(b"do-not-print-test-value", response.read())
            finally:
                connection.close()
        finally:
            process.terminate()
            try:
                remaining, errors = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                remaining, errors = process.communicate(timeout=5)
            output += remaining
        self.assertNotIn("do-not-print-test-value", output + errors)


class TemplateTests(unittest.TestCase):
    def test_source_imports_only_standard_library_and_no_project_worker(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertLessEqual(imported, {"__future__", "os", "re", "sys", "http", "typing"})
        self.assertFalse(any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                             and node.func.id in {"open", "exec", "eval", "__import__"}
                             for node in ast.walk(tree)))

    def test_railway_iac_draft_is_named_partial_and_liveness_only(self):
        text = (DEPLOY / "railway/railway.ts").read_text(encoding="utf-8")
        for expected in (
            'from "railway/iac"', 'export const partial = "creator-hosting-shadow"',
            'service("creator-hosting-shadow"', 'builder: "DOCKERFILE"',
            'dockerfilePath: "Dockerfile"', 'numReplicas: 1',
            'healthcheckPath: "/livez"', 'healthcheckTimeout: 30',
            'restartPolicyType: "ON_FAILURE"', 'restartPolicyMaxRetries: 3',
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, text)
        for unrequested in ('source:', 'configFile:', 'volumeMounts:', 'domains:', 'env:',
                            'healthcheckPath: "/readyz"', 'main.py', 'autopilot'):
            with self.subTest(unrequested=unrequested):
                self.assertNotIn(unrequested, text)

    def test_deprecated_config_is_reference_only_outside_deploy_root(self):
        self.assertFalse((SHADOW / "railway.toml").exists())
        self.assertFalse((SHADOW / "railway.json").exists())
        reference = DEPLOY / "legacy/railway.toml.example"
        text = reference.read_text(encoding="utf-8")
        self.assertIn("deprecated", text)
        self.assertIn("Do not put this file at a deploy root", text)
        document = tomllib.loads(text)
        self.assertEqual(document["build"], {"builder": "DOCKERFILE", "dockerfilePath": "Dockerfile"})
        self.assertEqual(document["deploy"]["healthcheckPath"], "/livez")

    def test_container_copies_only_shadow_script_as_nonroot(self):
        text = (SHADOW / "Dockerfile").read_text(encoding="utf-8")
        commands = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        copy_lines = [line for line in commands if line.upper().startswith(("COPY ", "ADD "))]
        self.assertEqual(copy_lines, ["COPY --chown=65532:65532 shadow_probe.py /app/shadow_probe.py"])
        self.assertIn("USER 65532:65532", commands)
        self.assertTrue(any('"/app/shadow_probe.py"' in line for line in commands if line.startswith("CMD ")))
        self.assertNotIn("main.py", text)
        self.assertNotIn("autopilot", text)

    def test_container_context_allowlist_is_narrow(self):
        lines = [line.strip() for line in (SHADOW / ".dockerignore").read_text().splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(lines, ["*", "!Dockerfile", "!shadow_probe.py"])

    def test_vps_example_is_loopback_nonroot_and_bounded(self):
        text = (DEPLOY / "vps/creator-shadow.service.example").read_text(encoding="utf-8")
        for line in ("User=creator-shadow", "Group=creator-shadow", "Environment=SHADOW_PROBE_MODE=1",
                     "Environment=SHADOW_BIND=127.0.0.1", "StartLimitBurst=3", "Restart=on-failure",
                     "NoNewPrivileges=true", "ProtectSystem=strict", "CapabilityBoundingSet=",
                     "ExecStart=/usr/bin/python3 -I -B /opt/creator-shadow/shadow_probe.py"):
            with self.subTest(line=line):
                self.assertIn(line, text)
        self.assertNotIn("main.py", text)
        self.assertNotIn("sudo", text)
        self.assertNotIn("ExecStartPre=", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
