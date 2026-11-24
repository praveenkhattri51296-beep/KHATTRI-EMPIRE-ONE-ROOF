"""Kit v11.39: read-only phone PWA served from the worker over Tailscale/Wi-Fi.

The old phone screen went black because the worker never exposed the PWA or
its readiness feed. These tests pin the visible fallback, the real asset path,
the fail-closed readiness payload and the bounded local self-heal.
"""
import json
import socket
import tempfile
import threading
import unittest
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
            self.assertIs(payload["laptop_live"], False)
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
            pwa = app / worker.PWA_SUBDIR
            pwa.mkdir()
            (pwa / "live-status.html").write_text(
                "<html><body>PHONE-PWA-READY</body></html>", encoding="utf-8"
            )
            (pwa / "manifest.json").write_text(
                json.dumps({"name": "test", "start_url": "/phone", "icons": []}),
                encoding="utf-8",
            )
            state = {
                "ok": True,
                "cycle": 9,
                "phone_pwa_state": "PWA_READY",
                "live_readiness": {"generated_utc": "2026-11-25T02:00:00Z",
                                   "publish_authorized": False, "cycle": 9},
            }
            port = _free_port()
            server = worker._start_health_server(
                "127.0.0.1", port, state, worker.Lock(), pwa_dir=app
            )
            try:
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
                self.assertEqual(state["phone_readiness_source"], "worker_cycle")
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/inspector", timeout=5) as resp:
                    inspector = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(inspector["phone_pwa_url"], "/phone")
                self.assertEqual(inspector["phone_pwa_state"], "PWA_READY")
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/apple-touch-icon.png", timeout=5
                ) as resp:
                    self.assertEqual(resp.headers.get("Content-Type"), "image/png")
                    self.assertTrue(resp.read().startswith(b"\x89PNG"))
            finally:
                server.shutdown()
                server.server_close()

    def test_self_heal_restores_assets_from_kit_root_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit_root = Path(tmp) / "kit"
            app = kit_root / "app"
            app.mkdir(parents=True)
            (kit_root / "live-status.html").write_text("<html>ok</html>", encoding="utf-8")
            (kit_root / "manifest.json").write_text('{"start_url":"/phone"}', encoding="utf-8")
            self.assertEqual(worker._ensure_pwa_assets(app), "PWA_READY")
            self.assertIn("ok", (app / worker.PWA_SUBDIR / "live-status.html").read_text())
            # Re-running is idempotent and does not create duplicates.
            self.assertEqual(worker._ensure_pwa_assets(app), "PWA_READY")

            oversize = kit_root / "manifest.json"
            oversize.write_text("x" * (worker.PWA_ASSET_LIMIT_BYTES + 1), encoding="utf-8")
            dest = app / worker.PWA_SUBDIR / "manifest.json"
            dest.unlink()
            self.assertEqual(
                worker._ensure_pwa_assets(app),
                "PWA_ASSET_MISSING_FALLBACK_VISIBLE",
            )
            self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
