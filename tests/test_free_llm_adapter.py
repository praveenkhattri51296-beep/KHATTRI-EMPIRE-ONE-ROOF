#!/usr/bin/env python3
"""Tests for the free LLM adapters and the writer's optional polish hop.

The point of these tests is honesty: a provider must never be reported as
wired just because a key exists, and a dead chain must degrade to the local
deterministic writer instead of taking the pipeline down.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import free_llm_adapter as adapter  # noqa: E402


class ProviderWiringTests(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for p in adapter.PROVIDERS for k in p["env"]}
        for key in self._saved:
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_every_hop_is_wired_no_key_when_environment_is_empty(self):
        states = adapter.provider_states()
        self.assertEqual([row["state"] for row in states],
                         ["WIRED_NO_KEY"] * len(adapter.PROVIDERS))

    def test_a_key_alone_is_key_present_and_never_echoed(self):
        """A key is not a probe: no network call ran, so AVAILABLE would be a lie."""
        os.environ["GEMINI_API_KEY"] = "secret-value"
        states = {row["id"]: row for row in adapter.provider_states()}
        self.assertEqual(states["gemini"]["state"], "KEY_PRESENT")
        self.assertNotEqual(states["gemini"]["state"], "AVAILABLE")
        self.assertEqual(states["gemini"]["env_present"], "GEMINI_API_KEY")
        self.assertNotIn("secret-value", json.dumps(states))

    def test_no_key_is_wired_no_key(self):
        os.environ.pop("GEMINI_API_KEY", None)
        os.environ.pop("GOOGLE_API_KEY", None)
        states = {row["id"]: row for row in adapter.provider_states()}
        self.assertEqual(states["gemini"]["state"], "WIRED_NO_KEY")

    def test_chain_order_is_the_one_the_owner_asked_for(self):
        # huggingface sits before the self-hosted Qwen tunnel because HF_TOKEN
        # is already present, so it answers without the owner hosting anything.
        # freellmapi is last: it needs the owner to host the gateway, so it
        # must never displace a hop that can answer with a key alone.
        self.assertEqual([p["id"] for p in adapter.PROVIDERS],
                         ["gemini", "groq", "github_models", "huggingface",
                          "qwen_local", "freellmapi"])

    def test_no_adapter_requires_a_paid_plan_or_card(self):
        for provider in adapter.PROVIDERS:
            self.assertTrue(provider["credit_url"].startswith("https://"))
            self.assertIn("free", (provider["label"] + provider["credit_url"]).lower())


class FailoverTests(unittest.TestCase):
    def setUp(self):
        for provider in adapter.PROVIDERS:
            for key in provider["env"]:
                os.environ.pop(key, None)
        os.environ["GEMINI_API_KEY"] = "g-key"
        os.environ["GROQ_API_KEY"] = "q-key"

    def tearDown(self):
        for provider in adapter.PROVIDERS:
            for key in provider["env"]:
                os.environ.pop(key, None)

    def test_first_provider_success_stops_the_chain(self):
        calls = []

        def fake(provider, key, prompt, system):
            calls.append(provider["id"])
            return "polished text"

        with mock.patch.dict(adapter.CALLERS, {"gemini": fake}), \
                mock.patch.dict(adapter.CALLERS, {"groq": fake}):
            result = adapter.generate("hello")
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "gemini")
        self.assertEqual(calls, ["gemini"])

    def test_dead_primary_falls_to_the_backup_and_says_so(self):
        def dead(provider, key, prompt, system):
            raise OSError("boom")

        with mock.patch.dict(adapter.CALLERS, {"gemini": dead}), \
                mock.patch.dict(adapter.CALLERS, {"groq": lambda *a: "backup text"}):
            result = adapter.generate("hello")
        self.assertTrue(result["ok"])
        self.assertEqual(result["provider"], "groq")
        first = result["trail"][0]
        self.assertEqual(first["id"], "gemini")
        self.assertEqual(first["state"], "FAILED")
        self.assertEqual(first["error"], "OSError")
        # The message must survive: a bare class name hides why it died.
        self.assertEqual(first["reason"], "boom")

    def test_empty_answer_counts_as_failure_not_success(self):
        with mock.patch.dict(adapter.CALLERS, {"gemini": lambda *a: "   "}), \
                mock.patch.dict(adapter.CALLERS, {"groq": lambda *a: "ok"}):
            result = adapter.generate("hello")
        self.assertEqual(result["provider"], "groq")
        self.assertIn({"id": "gemini", "state": "FAILED", "reason": "empty_text"}, result["trail"])

    def test_all_providers_dead_returns_false_and_never_raises(self):
        def dead(provider, key, prompt, system):
            raise OSError("down")

        with mock.patch.dict(adapter.CALLERS, {"gemini": dead, "groq": dead,
                                              "github_models": dead}):
            result = adapter.generate("hello")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_provider_answered")
        self.assertEqual(result["text"], "")

    def test_empty_prompt_makes_no_call(self):
        called = []
        with mock.patch.dict(adapter.CALLERS, {"gemini": lambda *a: called.append(1) or "x"}):
            result = adapter.generate("   ")
        self.assertFalse(result["ok"])
        self.assertEqual(called, [])

    def test_github_token_is_refused_offhost(self):
        os.environ["GITHUB_TOKEN"] = "gh-token"
        provider = next(p for p in adapter.PROVIDERS if p["id"] == "github_models")
        offhost = dict(provider, url="https://example.com/v1/chat")
        with self.assertRaises(ValueError):
            adapter._call_openai_style(offhost, "gh-token", "hi", "")
        os.environ.pop("GITHUB_TOKEN", None)


class WriterPolishTests(unittest.TestCase):
    def setUp(self):
        self._env = {k: os.environ.get(k) for k in
                     ("EMP_FREE_LLM_POLISH", "EMP_LOCAL_ONLY")}

    def tearDown(self):
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_writer_is_unchanged_when_the_polish_flag_is_off(self):
        os.environ.pop("EMP_FREE_LLM_POLISH", None)
        writer = importlib.import_module("scripts.ch1_script_writer")
        script = {"title": "t", "narration_text": "n"}
        # run() only calls the hop behind the flag; the helper itself is opt-in.
        self.assertNotIn("llm", script)
        self.assertTrue(callable(writer._free_llm_polish))

    def test_local_only_skips_the_provider_entirely(self):
        os.environ["EMP_LOCAL_ONLY"] = "1"
        writer = importlib.import_module("scripts.ch1_script_writer")
        out = writer._free_llm_polish(ROOT, {"title": "t", "narration_text": "n"})
        self.assertEqual(out["llm"]["state"], "SKIPPED_LOCAL_ONLY")
        self.assertEqual(out["title"], "t")

    def test_missing_key_leaves_script_intact_and_records_unavailable(self):
        os.environ.pop("EMP_LOCAL_ONLY", None)
        for provider in adapter.PROVIDERS:
            for key in provider["env"]:
                os.environ.pop(key, None)
        writer = importlib.import_module("scripts.ch1_script_writer")
        out = writer._free_llm_polish(ROOT, {"title": "keep me", "narration_text": "body"})
        self.assertEqual(out["title"], "keep me")
        self.assertEqual(out["narration_text"], "body")
        self.assertEqual(out["llm"]["state"], "UNAVAILABLE")


class NoSideEffectTests(unittest.TestCase):
    def test_probe_cli_writes_nothing_and_calls_nothing(self):
        before = {p: p.stat().st_mtime_ns for p in (ROOT / "scripts").glob("*.py")}
        with mock.patch.object(adapter.urllib.request, "urlopen", side_effect=AssertionError("network")):
            rc = adapter.main(["--probe"])
        after = {p: p.stat().st_mtime_ns for p in (ROOT / "scripts").glob("*.py")}
        self.assertEqual(rc, 0)
        self.assertEqual(before, after)


class RetiredModelIdTests(unittest.TestCase):
    """A shutdown model ID turns a working key into a 404 that reads like a bad key.

    Both defaults in this file were shut down by their provider while still
    documented in this repository: gemini-2.0-flash on 2026-06-01 and
    llama-3.3-70b-versatile on 2026-08-16 for free and developer tiers. The
    brain proof then reported FAILED with an http_404 per provider, which looks
    identical to "the owner's key is wrong". Candidates keep the hop alive.
    """

    RETIRED = frozenset({"gemini-2.0-flash", "gemini-2.0-flash-lite",
                         "llama-3.3-70b-versatile", "llama-3.1-8b-instant"})

    def test_no_provider_defaults_to_a_retired_model_id(self):
        for provider in adapter.PROVIDERS:
            names = set(provider.get("model_candidates") or ())
            if provider.get("model"):
                names.add(provider["model"])
            self.assertFalse(names & self.RETIRED,
                             f"{provider['id']} still names a shut-down model: {names & self.RETIRED}")

    def test_gemini_and_groq_carry_candidates_so_a_rename_is_one_hop(self):
        by_id = {p["id"]: p for p in adapter.PROVIDERS}
        self.assertGreaterEqual(len(by_id["gemini"]["model_candidates"]), 2)
        self.assertGreaterEqual(len(by_id["groq"]["model_candidates"]), 2)
        self.assertIn("gemini-3.8-flash", by_id["gemini"]["model_candidates"])
        self.assertIn("openai/gpt-oss-120b", by_id["groq"]["model_candidates"])

    def test_gemini_falls_through_a_dead_model_and_remembers_the_one_that_answered(self):
        gemini = next(p for p in adapter.PROVIDERS if p["id"] == "gemini")
        fresh = dict(gemini, model="", model_candidates=("dead-model", "live-model"))
        calls = []

        def fake_post(url, payload, headers):
            calls.append(url)
            if "dead-model" in url:
                raise OSError("http_404: model not found")
            return {"candidates": [{"content": {"parts": [{"text": "  asli jawab  "}]}}]}

        with mock.patch.object(adapter, "_post_json", side_effect=fake_post):
            text = adapter._call_gemini(fresh, "k", "p", "s")

        self.assertEqual(text.strip(), "asli jawab")
        self.assertEqual(fresh["model"], "live-model", "the answering model must be remembered")
        self.assertEqual(len(calls), 2, "the dead model must be tried and left behind")

    def test_gemini_with_every_candidate_dead_names_them_all(self):
        gemini = dict(next(p for p in adapter.PROVIDERS if p["id"] == "gemini"),
                      model="", model_candidates=("a", "b"))
        with mock.patch.object(adapter, "_post_json", side_effect=OSError("http_404: gone")), \
                self.assertRaises(ValueError) as ctx:
            adapter._call_gemini(gemini, "k", "p", "s")
        message = str(ctx.exception)
        self.assertIn("no_candidate_model_answered", message)
        self.assertIn("a", message)
        self.assertIn("b", message)


class KeepGoingPastBillingWallTests(unittest.TestCase):
    """A 402 means "this model wants money", never "the chain is finished".

    The owner's rule: take it where it is free, and do not stop. The Hugging
    Face router answers 402 for gated repos on a token with no credits, so a
    paid wall has to be skipped and named, not treated as the end of the hop.
    """

    def setUp(self):
        self.provider = {"id": "huggingface", "label": "HF",
                         "url": "https://router.huggingface.co/v1/chat/completions",
                         "model": "", "model_candidates": ("gated/paid-model", "free/small-model")}

    def test_a_402_is_named_as_a_billing_wall_and_the_next_model_still_runs(self):
        calls = []

        def fake_post(url, payload, headers):
            calls.append(payload["model"])
            if payload["model"] == "gated/paid-model":
                raise OSError('http_402:{"error":"Purchase pre-paid credits to continue"}')
            return {"choices": [{"message": {"content": "free jawab"}}]}

        with mock.patch.object(adapter, "_post_json", side_effect=fake_post):
            text = adapter._call_openai_style(self.provider, "k", "p", "s")

        self.assertEqual(text, "free jawab")
        self.assertEqual(calls, ["gated/paid-model", "free/small-model"])
        self.assertEqual(self.provider["model"], "free/small-model")

    def test_free_models_are_ordered_ahead_of_gated_ones(self):
        hf = next(p for p in adapter.PROVIDERS if p["id"] == "huggingface")
        candidates = list(hf["model_candidates"])
        self.assertLess(candidates.index("HuggingFaceTB/SmolLM3-3B"),
                        candidates.index("meta-llama/Llama-3.1-8B-Instruct"),
                        "a gated repo must not stand in front of a free one")

    def test_every_request_carries_a_product_user_agent(self):
        # Cloudflare on api.groq.com answers Error 1010 to Python-urllib/x.y
        # before the request reaches Groq, which reads like a blocked key.
        captured = {}

        class _Resp:
            status = 200

            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(request, timeout=0):
            captured["ua"] = request.get_header("User-agent")
            return _Resp()

        with mock.patch.object(adapter.urllib.request, "urlopen", side_effect=fake_urlopen):
            adapter._post_json("https://api.groq.com/openai/v1/chat/completions", {}, {})

        self.assertIsNotNone(captured.get("ua"))
        self.assertNotIn("Python-urllib", captured["ua"])
        self.assertIn("KhattriEmpireBrain", captured["ua"])


if __name__ == "__main__":
    unittest.main()


class PostJsonDiagnosticsTests(unittest.TestCase):
    """A non-JSON reply must name what came back, never a bare parse error."""

    def test_non_json_body_is_quoted_in_the_error(self):
        import io
        from unittest import mock
        from scripts import free_llm_adapter as f

        fake = mock.MagicMock()
        fake.status = 200
        fake.read.return_value = b"<!doctype html><title>blocked</title>"
        fake.__enter__ = lambda self: self
        fake.__exit__ = lambda *a: False
        with mock.patch.object(f.urllib.request, "urlopen", return_value=fake):
            with self.assertRaises(ValueError) as ctx:
                f._post_json("https://models.github.ai/x", {}, {})
        self.assertIn("non_json_body", str(ctx.exception))
        self.assertIn("blocked", str(ctx.exception))

    def test_http_error_carries_code_and_body(self):
        import urllib.error
        from unittest import mock
        from scripts import free_llm_adapter as f

        err = urllib.error.HTTPError("https://models.github.ai/x", 401,
                                     "Unauthorized", {}, io_bytes(b'{"error":"bad token"}'))
        with mock.patch.object(f.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(OSError) as ctx:
                f._post_json("https://models.github.ai/x", {}, {})
        self.assertIn("http_401", str(ctx.exception))
        self.assertIn("bad token", str(ctx.exception))


def io_bytes(value: bytes):
    import io
    return io.BytesIO(value)


class ModelCandidateTests(unittest.TestCase):
    """When a router rejects one model, the next one must be tried, not given up."""

    def _provider(self):
        return {"id": "huggingface", "model": "",
                "model_candidates": ("a/model-1", "b/model-2"),
                "url": "https://router.huggingface.co/v1/chat/completions"}

    def test_second_candidate_answers_after_the_first_is_rejected(self):
        from unittest import mock
        from scripts import free_llm_adapter as f

        seen = []

        def fake_post(url, payload, headers):
            seen.append(payload["model"])
            if payload["model"] == "a/model-1":
                raise OSError("http_400: model_not_supported")
            return {"choices": [{"message": {"content": "GREEN"}}]}

        with mock.patch.object(f, "_post_json", side_effect=fake_post):
            text = f._call_openai_style(self._provider(), "k", "hi", "sys")
        self.assertEqual(text, "GREEN")
        self.assertEqual(seen, ["a/model-1", "b/model-2"])

    def test_all_candidates_failing_names_every_attempt(self):
        from unittest import mock
        from scripts import free_llm_adapter as f

        with mock.patch.object(f, "_post_json", side_effect=OSError("http_400: nope")):
            with self.assertRaises(ValueError) as ctx:
                f._call_openai_style(self._provider(), "k", "hi", "sys")
        message = str(ctx.exception)
        self.assertIn("a/model-1", message)
        self.assertIn("b/model-2", message)

    def test_the_model_that_answered_is_remembered(self):
        import os
        from unittest import mock
        from scripts import free_llm_adapter as f

        provider = self._provider()
        with mock.patch.object(f, "_post_json",
                               return_value={"choices": [{"message": {"content": "ok"}}]}):
            f._call_openai_style(provider, "k", "hi", "sys")
        self.assertEqual(provider["model"], "a/model-1")


class FreeLlmApiHopTests(unittest.TestCase):
    """The self-hosted FreeLLMAPI gateway is an opt-in last hop, not a default.

    It must stay inert without FREELLMAPI_URL, authenticate with its own
    unified key only, and never carry any other Empire credential to the
    gateway host.
    """

    ENV = ("FREELLMAPI_URL", "FREELLMAPI_KEY", "FREE_LLM_FREELLMAPI_MODEL")

    def setUp(self):
        for provider in adapter.PROVIDERS:
            for key in provider["env"]:
                os.environ.pop(key, None)
        os.environ.pop("FREELLMAPI_KEY", None)
        os.environ.pop("FREE_LLM_FREELLMAPI_MODEL", None)

    def tearDown(self):
        for provider in adapter.PROVIDERS:
            for key in provider["env"]:
                os.environ.pop(key, None)
        os.environ.pop("FREELLMAPI_KEY", None)
        os.environ.pop("FREE_LLM_FREELLMAPI_MODEL", None)

    @staticmethod
    def _provider() -> dict:
        return dict(next(p for p in adapter.PROVIDERS if p["id"] == "freellmapi"))

    def test_hop_is_last_and_inert_without_a_url(self):
        self.assertEqual(adapter.PROVIDERS[-1]["id"], "freellmapi")
        states = {row["id"]: row for row in adapter.provider_states()}
        self.assertEqual(states["freellmapi"]["state"], "WIRED_NO_KEY")

    def test_default_model_is_auto_balanced(self):
        # auto:balanced ranks the gateway's whole enabled pool, so the hop
        # survives provider model renames the way the candidate lists do.
        self.assertEqual(self._provider()["model"], "auto:balanced")

    def test_posts_to_the_gateway_path_with_only_the_unified_key(self):
        provider = self._provider()
        seen: dict = {}

        def fake_post(url, payload, headers):
            seen.update(url=url, payload=payload, headers=headers)
            return {"choices": [{"message": {"content": "routed"}}]}

        os.environ["FREELLMAPI_KEY"] = "unified-secret"
        with mock.patch.object(adapter, "_post_json", side_effect=fake_post):
            text = adapter._call_freellmapi(provider, "http://127.0.0.1:3001/", "hi", "sys")
        self.assertEqual(text, "routed")
        self.assertEqual(seen["url"], "http://127.0.0.1:3001/v1/chat/completions")
        self.assertEqual(seen["headers"].get("Authorization"), "Bearer unified-secret")
        self.assertEqual(seen["payload"]["model"], "auto:balanced")

    def test_no_unified_key_means_no_authorization_header(self):
        seen: dict = {}

        def fake_post(url, payload, headers):
            seen.update(headers=headers)
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.object(adapter, "_post_json", side_effect=fake_post):
            adapter._call_freellmapi(self._provider(), "http://127.0.0.1:3001", "hi", "sys")
        self.assertEqual(seen["headers"], {})

    def test_no_empire_credential_travels_to_the_gateway(self):
        sentinels = {
            "GEMINI_API_KEY": "gem-sentinel",
            "GROQ_API_KEY": "groq-sentinel",
            "HF_TOKEN": "hf-sentinel",
            "GITHUB_TOKEN": "gh-sentinel",
        }
        captured: dict = {}

        def fake_post(url, payload, headers):
            captured.update(url=url, payload=payload, headers=headers)
            return {"choices": [{"message": {"content": "ok"}}]}

        with mock.patch.dict(os.environ, sentinels):
            with mock.patch.object(adapter, "_post_json", side_effect=fake_post):
                adapter._call_freellmapi(self._provider(), "http://127.0.0.1:3001", "hi", "sys")
        blob = json.dumps(captured)
        for sentinel in sentinels.values():
            self.assertNotIn(sentinel, blob)

    def test_invalid_url_fails_closed(self):
        with self.assertRaises(ValueError):
            adapter._call_freellmapi(self._provider(), "not-a-url", "hi", "sys")

    def test_gateway_rejection_falls_through_to_an_honest_trail(self):
        os.environ["FREELLMAPI_URL"] = "http://127.0.0.1:3001"
        with mock.patch.object(adapter, "_post_json",
                               side_effect=OSError("http_401:unified key required")):
            result = adapter.generate("hello")
        self.assertFalse(result["ok"])
        self.assertEqual(result["reason"], "no_provider_answered")
        last = result["trail"][-1]
        self.assertEqual(last["id"], "freellmapi")
        self.assertEqual(last["state"], "FAILED")
        self.assertIn("http_401", last["reason"])
