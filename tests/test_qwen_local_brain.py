#!/usr/bin/env python3
"""The 4th brain must never be claimed until its weights are really verified."""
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

from scripts import free_llm_adapter as adapter  # noqa: E402
from scripts import qwen_local_brain as qwen  # noqa: E402


def models_doc(**over):
    doc = {"id": "strata-engine/Qwen4-35B-A3B-Strata", "gated": False,
           "cardData": {"license": "apache-2.0"}}
    doc.update(over)
    return doc


def tree(total_gb=11.49, files=3):
    per = int(total_gb * 1_000_000_000 / files)
    return [{"type": "file", "path": f"model-{i}.safetensors", "size": per} for i in range(files)]


class QwenVerifyTests(unittest.TestCase):
    def test_real_weights_verify(self):
        with mock.patch.object(qwen, "_get", side_effect=[models_doc(), tree()]):
            doc = qwen.verify(token="x")
        self.assertEqual(doc["verdict"], "WEIGHTS_VERIFIED")
        self.assertTrue(doc["fits_free_t4"])
        self.assertTrue(doc["matches_stated_size"])
        self.assertFalse(doc["paid_service_used"])

    def test_404_is_reported_not_raised(self):
        def boom(*a, **k):
            raise urllib.error.HTTPError("u", 404, "not found", {}, None)
        with mock.patch.object(qwen, "_get", side_effect=boom):
            doc = qwen.verify(token="x")
        self.assertEqual(doc["verdict"], "UNVERIFIED")
        self.assertIn("repo_http_404", doc["reasons"])

    def test_no_weight_files_is_not_verified(self):
        with mock.patch.object(qwen, "_get", side_effect=[models_doc(), [{"type": "file", "path": "README.md", "size": 10}]]):
            doc = qwen.verify(token="x")
        self.assertEqual(doc["verdict"], "WEIGHTS_NOT_FOUND")
        self.assertIn("no_weight_files_listed", doc["reasons"])

    def test_too_big_for_free_t4_is_its_own_verdict(self):
        with mock.patch.object(qwen, "_get", side_effect=[models_doc(), tree(total_gb=40)]):
            doc = qwen.verify(token="x")
        self.assertEqual(doc["verdict"], "TOO_BIG_FOR_FREE_T4")
        self.assertFalse(doc["fits_free_t4"])

    def test_token_is_never_in_the_report(self):
        with mock.patch.object(qwen, "_get", side_effect=[models_doc(), tree()]):
            doc = qwen.verify(token="hf_supersecretvalue")
        self.assertNotIn("hf_supersecretvalue", json.dumps(doc))

    def test_gpu_is_only_attested_by_the_owner_runtime(self):
        os.environ.pop("QWEN_TUNNEL_PROOF", None)
        with mock.patch.object(qwen, "_get", side_effect=[models_doc(), tree()]):
            doc = qwen.verify(token="x")
        self.assertFalse(doc["gpu_attested"])


class ChainTests(unittest.TestCase):
    def test_fourth_brain_is_last_in_the_chain(self):
        self.assertEqual([p["id"] for p in adapter.PROVIDERS],
                         ["gemini", "groq", "github_models", "qwen_local"])

    def test_qwen_hop_needs_a_url_not_a_key(self):
        provider = next(p for p in adapter.PROVIDERS if p["id"] == "qwen_local")
        self.assertEqual(provider["env"], ("QWEN_LOCAL_URL",))
        self.assertEqual(provider["env_kind"], "url")

    def test_qwen_url_must_be_http(self):
        provider = next(p for p in adapter.PROVIDERS if p["id"] == "qwen_local")
        with self.assertRaises(ValueError):
            adapter._call_qwen_local(provider, "ftp://nope", "hi", "")

    def test_qwen_call_hits_openai_compatible_path(self):
        provider = next(p for p in adapter.PROVIDERS if p["id"] == "qwen_local")
        captured = {}

        def fake_post(url, payload, headers):
            captured["url"] = url
            captured["payload"] = payload
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.object(adapter, "_post_json", side_effect=fake_post):
            text = adapter._call_qwen_local(provider, "http://127.0.0.1:8000", "hi", "sys")
        self.assertEqual(text, "ok")
        self.assertTrue(captured["url"].endswith("/v1/chat/completions"))
        self.assertEqual(captured["payload"]["model"], provider["model"])

    def test_no_key_anywhere_gives_an_honest_four_hop_trail(self):
        cleared = {name: "" for p in adapter.PROVIDERS for name in p["env"]}
        with mock.patch.dict(os.environ, cleared):
            for name in cleared:
                os.environ.pop(name, None)
            result = adapter.generate("hello")
        self.assertFalse(result["ok"])
        self.assertEqual([r["state"] for r in result["trail"]], ["WIRED_NO_KEY"] * 4)


if __name__ == "__main__":
    unittest.main()
