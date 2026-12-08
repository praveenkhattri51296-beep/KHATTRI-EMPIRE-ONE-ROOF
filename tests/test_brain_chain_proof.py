"""The brain-chain proof must never claim an answering hop that did not answer."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import brain_chain_proof as b  # noqa: E402


class OfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = b.build(network=False)

    def test_offline_build_returns_a_dict(self):
        self.assertIsInstance(self.doc, dict)

    def test_offline_probes_never_claim_success(self):
        blob = repr(self.doc).lower()
        self.assertNotIn("'ok': true, 'answered': true", blob)

    def test_offline_build_is_reproducible(self):
        self.assertEqual(b.build(network=False), b.build(network=False))

    def test_rendering_produces_text(self):
        text = b.render(self.doc)
        self.assertIsInstance(text, str)
        self.assertGreater(len(text), 20)

    def test_rendering_never_prints_a_token(self):
        text = b.render(self.doc).lower()
        for marker in ("ya29.", "eaag", "ghp_", "1//"):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, text)


class HopTests(unittest.TestCase):
    def _provider(self, **over):
        row = {"id": "gemini", "label": "Gemini", "model": "gemini-2.0-flash",
               "env": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
               "url": "https://example.invalid/{model}"}
        row.update(over)
        return row

    def test_a_hop_with_no_key_is_never_reported_as_working(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}, clear=False):
            doc = b.probe_hop(self._provider(), network=False)
        self.assertEqual(doc["state"], "WIRED_NO_KEY")
        self.assertFalse(doc["key_present"])

    def test_a_key_without_network_is_only_key_present(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "x"}, clear=False):
            doc = b.probe_hop(self._provider(), network=False)
        self.assertEqual(doc["state"], "KEY_PRESENT")
        self.assertNotEqual(doc["state"], "AVAILABLE")

    def test_a_dead_endpoint_with_a_key_fails_rather_than_passing(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "x"}, clear=False):
            doc = b.probe_hop(self._provider(url="http://127.0.0.1:1/{model}"),
                              network=True)
        self.assertEqual(doc["state"], "FAILED")

    def test_the_provider_id_and_key_env_are_reported(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "x"}, clear=False):
            doc = b.probe_hop(self._provider(), network=False)
        self.assertEqual(doc["id"], "gemini")
        self.assertEqual(doc["key_env"], "GEMINI_API_KEY")

    def test_the_key_itself_is_never_echoed(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "super-secret-value"}, clear=False):
            doc = b.probe_hop(self._provider(), network=False)
        self.assertNotIn("super-secret-value", repr(doc))

    def test_the_timeout_is_short(self):
        self.assertLessEqual(b.PROBE_TIMEOUT, 30.0)

    def test_http_ok_reports_a_pair(self):
        ok, detail = b._http_ok("http://127.0.0.1:1/nothing")
        self.assertIsInstance(ok, bool)
        self.assertIsInstance(detail, str)
        self.assertFalse(ok)


class CliTests(unittest.TestCase):
    def test_main_runs_without_network(self):
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out):
            code = b.main(["--probe-only", "--json"])
        self.assertIn(code, (0, 1))
        self.assertIn("BRAIN_CHAIN_PROOF_V1", out.getvalue())


if __name__ == "__main__":
    unittest.main()
