"""Kit v11.39: read-only phone PWA served from the worker over Tailscale/Wi-Fi.

The old phone screen went black because the worker never exposed the PWA or
its readiness feed. These tests pin the visible fallback, the real asset path,
the fail-closed readiness payload and the absence of a repair fallback.
"""
import json
import socket
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

from deployment.ch1_ch2_worker import worker

ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class PhonePwaBridgeTests(unittest.TestCase):
    def test_builder_refuses_phone_asset_mutation_or_replacement_during_read(self):
        import os
        from tools import build_laptop_kit as builder
        for replace in (False, True):
            with self.subTest(replace=replace), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'asset.html'; path.write_bytes(b'original')
                other = Path(tmp) / 'replacement.html'; other.write_bytes(b'replaced')
                real_fdopen = os.fdopen
                class ChangingReader:
                    def __init__(self, stream): self.stream = stream
                    def __enter__(self): return self
                    def __exit__(self, *args): return self.stream.__exit__(*args)
                    def fileno(self): return self.stream.fileno()
                    def read(self, count):
                        raw = self.stream.read(count)
                        if replace: other.replace(path)
                        else:
                            before = path.stat()
                            path.write_bytes(b'modified')
                            # Make the observed mutation deterministic even on
                            # filesystems with coarse timestamp resolution.
                            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                        return raw
                with mock.patch.object(builder.os, 'fdopen', side_effect=lambda *a, **kw: ChangingReader(real_fdopen(*a, **kw))):
                    with self.assertRaises(RuntimeError):
                        builder._read_phone_input(path)
                self.assertEqual(path.read_bytes(), b'replaced' if replace else b'modified')
                self.assertEqual(builder._read_phone_input(path), path.read_bytes())

    def test_live_status_is_boot_safe_and_fast(self):
        html = (ROOT / "live-status.html").read_text(encoding="utf-8")
        self.assertIn("REFRESH_MS = 2000", html)
        self.assertIn("setInterval(refresh, REFRESH_MS)", html)
        self.assertIn("showBootError", html)
        self.assertIn("window.addEventListener('error', showBootError)", html)
        self.assertIn("window.addEventListener('unhandledrejection', showBootError)", html)
        self.assertIn("<noscript>", html)
        self.assertIn("PWA ERROR · CHECK BRIDGE", html)
        # Existing truth guards stay intact.
        self.assertIn("MAX_STATUS_AGE_MS = 15 * 60 * 1000", html)
        self.assertIn("d.cycle_ok === true", html)

    def test_missing_assets_render_visible_fallback_not_black(self):
        port = _free_port()
        server = worker._start_health_server("127.0.0.1", port, {}, worker.Lock())
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/phone", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertIn("default-src 'self'", resp.headers.get("Content-Security-Policy", ""))
                html = resp.read().decode("utf-8")
            self.assertIn("KHATTRI SOVEREIGN CORE", html)
            self.assertIn("PWA assets missing", html)
            self.assertIn("health UNKNOWN", html)

            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/live-readiness.json", timeout=5
            ) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            self.assertIsNone(payload["generated_utc"])
            self.assertEqual(payload["health"], "UNKNOWN")
            self.assertIsNone(payload["laptop_live"])
            self.assertIs(payload["publish_authorized"], False)

            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/phone", data=b"{}", method="POST"
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 405)
        finally:
            server.shutdown()
            server.server_close()

    def test_real_assets_are_served_and_inspector_proves_the_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            (app / "live-status.html").write_text(
                "<html><body>PHONE-PWA-READY</body></html>", encoding="utf-8"
            )
            (app / "manifest.json").write_text(
                json.dumps({"name": "test", "start_url": "/phone", "icons": []}),
                encoding="utf-8",
            )
            state = {
                "ok": True,
                "cycle": 9,
                "live_readiness": {"schema": "KHATTRI_LIVE_READINESS_V1",
                                   "generated_utc": datetime.now(timezone.utc).isoformat(),
                                   "publish_authorized": False, "cycle": 9},
            }
            port = _free_port()
            server = worker._start_health_server(
                "127.0.0.1", port, state, worker.Lock(), pwa_dir=app
            )
            try:
                with mock.patch.object(worker, "ROOT", app):
                    self._assert_source_routes(port)
            finally:
                server.shutdown()
                server.server_close()

    def _assert_source_routes(self, port):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/phone", timeout=5) as resp:
            self.assertIn("PHONE-PWA-READY", resp.read().decode("utf-8"))
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/manifest.json", timeout=5
        ) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(manifest["start_url"], "/phone")
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/live-readiness.json", timeout=5
        ) as resp:
            readiness = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(readiness["cycle"], 9)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/inspector", timeout=5) as resp:
            inspector = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(inspector["phone_pwa_url"], "/phone")
        self.assertEqual(inspector["phone_pwa_state"], "PWA_SOURCE_AVAILABLE")
        self.assertEqual(inspector["phone_readiness_source"], "worker_cycle")
        with urllib.request.urlopen(
            f"http://127.0.0.1:{port}/apple-touch-icon.png", timeout=5
        ) as resp:
            self.assertEqual(resp.headers.get("Content-Type"), "image/png")
            self.assertTrue(resp.read().startswith(b"\x89PNG"))

    def test_phone_and_inspector_recheck_cycle_and_clock_not_cached_success(self):
        fixed = datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc)
        clock = mock.Mock(wraps=datetime)
        clock.now.return_value = fixed
        fresh = {"schema": "KHATTRI_LIVE_READINESS_V1", "cycle": 9,
                 "generated_utc": fixed.isoformat(), "publish_authorized": False}
        state = {"ok": True, "cycle": 9, "live_readiness": fresh}
        lock = worker.Lock()
        port = _free_port()
        server = worker._start_health_server("127.0.0.1", port, state, lock)

        def get(route):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/{route}", timeout=5) as response:
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                return json.load(response)

        try:
            with mock.patch.object(worker, "datetime", clock):
                self.assertEqual(get("inspector")["phone_readiness_source"], "worker_cycle")
                self.assertEqual(get("live-readiness.json"), fresh)
                for changes in (
                    {"cycle": 8}, {"cycle": True}, {"schema": "other"},
                    {"generated_utc": fixed.replace(tzinfo=None).isoformat()},
                    {"generated_utc": fixed.isoformat().replace("+00:00", "-00:00")},
                    {"generated_utc": (fixed + timedelta(microseconds=1)).isoformat()},
                    {"generated_utc": (fixed - timedelta(seconds=900, microseconds=1)).isoformat()},
                ):
                    with self.subTest(changes=changes):
                        with lock:
                            state["live_readiness"] = {**fresh, **changes}
                        # Inspector must not preserve the source from the prior GET.
                        self.assertEqual(get("inspector")["phone_readiness_source"], "fail_closed_unknown")
                        doc = get("live-readiness.json")
                        self.assertIsNone(doc["generated_utc"])
                        self.assertEqual(doc["health"], "UNKNOWN")
                        self.assertIs(doc["publish_authorized"], False)
                # Resume only on evidence from the actual current cycle.
                with lock:
                    state["cycle"] = 10
                    state["live_readiness"] = {**fresh, "cycle": 10,
                        "generated_utc": (fixed - timedelta(seconds=900)).isoformat()}
                self.assertEqual(get("live-readiness.json")["cycle"], 10)
                self.assertEqual(get("inspector")["phone_readiness_source"], "worker_cycle")
        finally:
            server.shutdown()
            server.server_close()

    def test_missing_sources_do_not_use_or_repair_a_second_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp).resolve() / "kit"
            app = kit / "app"
            pwa = app / worker.PWA_SUBDIR
            pwa.mkdir(parents=True)
            alternates = {root / name: b"ignored alternate route" for root in (kit, pwa)
                          for name in worker.PWA_ASSET_NAMES}
            for path, data in alternates.items():
                path.write_bytes(data)
            real_open = worker.os.open

            def guarded_open(path, *args, **kwargs):
                self.assertNotIn(path, alternates)
                return real_open(path, *args, **kwargs)

            with (mock.patch.object(worker, "ROOT", app),
                  mock.patch.object(worker.os, "open", side_effect=guarded_open)):
                self.assertEqual(worker._phone_asset_state(app), "PWA_ASSET_MISSING_FALLBACK_VISIBLE")
                self.assertIsNone(worker._read_pwa_asset(app, "live-status.html"))
                self.assertIsNone(worker._read_pwa_asset(kit, "manifest.json"))
            self.assertEqual(list(app.iterdir()), [pwa])
            self.assertEqual({p: p.read_bytes() for p in alternates}, alternates)


if __name__ == "__main__":
    unittest.main()
