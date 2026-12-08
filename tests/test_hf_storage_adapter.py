#!/usr/bin/env python3
"""Tests for the Hugging Face storage adapter.

The guard rails that matter: no token ever leaves the Hub host, no secret is
printed, nothing is uploaded by accident, and a failure returns a reason
instead of raising into the pipeline.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import hf_storage_adapter as hf  # noqa: E402


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in ("HF_TOKEN", "HUGGINGFACE_TOKEN", "HF_REPO")}
        for key in self._saved:
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_probe_is_wired_no_key_without_credentials(self):
        os.environ["HF_REPO"] = "someone/empire-assets"
        hf.DEFAULT_REPO = "someone/empire-assets"
        doc = hf.probe()
        self.assertEqual(doc["state"], "WIRED_NO_KEY")
        self.assertFalse(doc["card_required"])
        self.assertEqual(doc["network_calls"], 0)

    def test_probe_available_with_token_and_repo_and_never_echoes_token(self):
        os.environ["HF_TOKEN"] = "hf_secret_value"
        hf.DEFAULT_REPO = "someone/empire-assets"
        doc = hf.probe()
        self.assertEqual(doc["state"], "AVAILABLE")
        self.assertNotIn("hf_secret_value", json.dumps(doc))

    def test_probe_makes_no_network_call(self):
        with mock.patch.object(hf.urllib.request, "urlopen", side_effect=AssertionError("network")):
            self.assertEqual(hf.main(["--probe"]), 0)


class SafetyTests(unittest.TestCase):
    def test_request_refuses_offhost_path(self):
        with self.assertRaises(ValueError):
            hf._request("https://evil.example/upload", "token")

    def test_no_token_means_no_upload_and_nonzero_exit(self):
        for name in ("HF_TOKEN", "HUGGINGFACE_TOKEN"):
            os.environ.pop(name, None)
        with mock.patch.object(hf.urllib.request, "urlopen", side_effect=AssertionError("network")):
            self.assertEqual(hf.main(["--upload", "README.md", "--repo", "a/b"]), 1)

    def test_oversize_file_is_refused_before_any_call(self):
        with mock.patch.object(hf, "MAX_SINGLE_FILE_BYTES", 1):
            result = hf.upload_file(ROOT / "README.md", "a/b", "token")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "file_too_large_for_plain_commit")

    def test_missing_file_is_a_clean_failure(self):
        result = hf.upload_file(ROOT / "does-not-exist.bin", "a/b", "token")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "not_a_regular_file")

    def test_repo_not_owned_by_token_is_refused(self):
        def fake(path, key, **kwargs):
            return {"name": "real-owner"}

        with mock.patch.object(hf, "_request", side_effect=fake):
            result = hf.ensure_repo("other-owner/x", "token")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "repo_owner_is_not_the_token_owner")

    def test_http_error_becomes_a_reason_not_an_exception(self):
        def boom(*args, **kwargs):
            raise urllib.error.HTTPError("u", 403, "forbidden", {}, None)

        with mock.patch.object(hf, "_request", side_effect=boom), \
                mock.patch.object(hf, "MAX_SINGLE_FILE_BYTES", 10 ** 9):
            result = hf.upload_file(ROOT / "README.md", "a/b", "token")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "http_403")

    def test_list_failure_returns_empty_list_not_exception(self):
        def boom(*args, **kwargs):
            raise OSError("down")

        with mock.patch.object(hf, "_request", side_effect=boom):
            result = hf.list_files("a/b", "token")
        self.assertFalse(result["ok"])
        self.assertEqual(result["files"], [])


class ChainIntegrationTests(unittest.TestCase):
    def test_storage_chain_sees_huggingface_as_wired_not_missing(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "chains_mod", ROOT / "scripts" / "free_tool_fallback_chains.py")
        chains = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(chains)
        hop = next(h for h in chains.CHAINS["storage_backup"]["hops"] if h["id"] == "huggingface")
        self.assertIsNotNone(hop["adapter"])
        self.assertTrue((ROOT / hop["adapter"]).is_file())


if __name__ == "__main__":
    unittest.main()

class RedactionTests(unittest.TestCase):
    """A pasted token must never survive into output, arguments or receipts."""

    def test_known_token_shapes_are_masked(self):
        samples = ["hf_" + "a" * 30, "ghp_" + "b" * 30, "sk-" + "c" * 30,
                   "AIza" + "d" * 35, "AKIA" + "E" * 16, "xoxb-" + "1" * 12]
        for sample in samples:
            out = hf.redact(f"failed with {sample} here")
            self.assertNotIn(sample, out)
            self.assertIn(hf.REDACTED, out)

    def test_normal_text_is_untouched(self):
        self.assertEqual(hf.redact("owner/repo main 200"), "owner/repo main 200")

    def test_token_pasted_as_repo_is_refused_and_not_echoed(self):
        import io
        from contextlib import redirect_stdout
        os.environ["HF_TOKEN"] = "hf_" + "z" * 30
        buffer = io.StringIO()
        try:
            with redirect_stdout(buffer):
                rc = hf.main(["--list", "--repo", "hf_" + "z" * 30])
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertEqual(rc, 1)
        self.assertIn("argument_looks_like_a_token", buffer.getvalue())
        self.assertNotIn("z" * 30, buffer.getvalue())

    def test_probe_output_is_redacted(self):
        import io
        from contextlib import redirect_stdout
        os.environ["HF_TOKEN"] = "hf_" + "q" * 30
        buffer = io.StringIO()
        try:
            with redirect_stdout(buffer):
                hf.main(["--probe"])
        finally:
            os.environ.pop("HF_TOKEN", None)
        self.assertNotIn("q" * 30, buffer.getvalue())
