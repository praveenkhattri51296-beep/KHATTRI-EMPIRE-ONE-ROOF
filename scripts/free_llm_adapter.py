#!/usr/bin/env python3
"""Free LLM adapters — the door, not the receipt.

Owner rule: a key alone is nothing. A provider is *wired* only when code that
can actually call it exists in this repository. This module is that code for
the free text chain, in fallback order:

  gemini        Google AI Studio free tier   GEMINI_API_KEY    (or GOOGLE_API_KEY)
  groq          Groq free tier               GROQ_API_KEY
  github_models GitHub Models                GITHUB_TOKEN
  huggingface   HF Inference Providers       HF_TOKEN          (already present)
  qwen_local    owner's T4 tunnel            QWEN_LOCAL_URL    (URL, not a key)
  freellmapi    owner's FreeLLMAPI gateway   FREELLMAPI_URL    (URL, not a key)

Design constraints (all enforced here, not in prose):
  * standard library only — urllib.request, no SDK, no new dependency, no card
  * key is read from the environment and never written, logged or returned
  * every call is bounded by a timeout; a failure returns (None, reason) so the
    caller falls to the next hop instead of raising into the pipeline
  * .strip() the result and reject empty text — an empty answer is a failure
  * no retry-with-pay behaviour: these providers are free tier only
  * GITHUB_TOKEN is never sent to a non-GitHub host

Read-only with respect to the repository: this module writes nothing.

Usage
-----
    python -I -B scripts/free_llm_adapter.py --probe
    python -I -B scripts/free_llm_adapter.py --prompt "one line about focus"

`--probe` reports which providers are WIRED / AVAILABLE / WIRED_NO_KEY without
calling any network endpoint, so it is safe to run in CI and in the heartbeat.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Callable

TIMEOUT_SECONDS = 20.0
USER_AGENT = "KhattriEmpireBrain/1.0 (+https://github.com/praveenkhattri51296-beep/KHATTRI-EMPIRE-ONE-ROOF)"
MAX_TOKENS = 700

# Ordered fallback chain. `env` is the credential each hop needs; the first
# present key wins, so a user with every key set only ever pays for the call
# to the provider that answers.
PROVIDERS: tuple[dict[str, Any], ...] = (
    {
        "id": "gemini",
        "label": "Google AI Studio (Gemini free tier)",
        "env": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        # gemini-2.0-flash was shut down on 2026-06-01; a call to that ID now
        # returns 404 regardless of tier. The candidates below are the current
        # free-tier Flash line, newest first, so the hop survives the next rename.
        "model": os.environ.get("FREE_LLM_GEMINI_MODEL", ""),
        "model_candidates": (
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.5-flash-lite",
            "gemini-2.5-flash",
        ),
        "use_candidates": True,
        "url": "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        "credit_url": "https://aistudio.google.com/apikey",
    },
    {
        "id": "groq",
        "label": "Groq (free tier)",
        "env": ("GROQ_API_KEY",),
        # llama-3.3-70b-versatile was shut down for free and developer tiers on
        # 2026-08-16; Groq now names openai/gpt-oss-120b as its replacement.
        "model": os.environ.get("FREE_LLM_GROQ_MODEL", ""),
        "model_candidates": (
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
        ),
        "use_candidates": True,
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "credit_url": "https://console.groq.com/keys",
    },
    {
        "id": "github_models",
        "label": "GitHub Models (free with a GitHub account)",
        "env": ("GITHUB_MODELS_TOKEN", "GITHUB_TOKEN"),
        "model": os.environ.get("FREE_LLM_GITHUB_MODEL", "openai/gpt-4o-mini"),
        "url": "https://models.github.ai/inference/chat/completions",
        "credit_url": "https://github.com/settings/tokens",
    },
    {
        # Hugging Face free Inference Providers. HF_TOKEN is already present in
        # this repository, so this hop needs no new credential at all.
        "id": "huggingface",
        "label": "Hugging Face Inference Providers (free tier)",
        "env": ("HF_TOKEN", "HUGGINGFACE_TOKEN"),
        # Order matters and is now free-first. A token with no pre-paid credits
        # gets 402 ("Purchase pre-paid credits") on the gated Llama/Qwen repos,
        # and a 402 must not end the hop while a free model is still standing.
        # Small open weights on public inference are served without credits, so
        # they run ahead of the gated ones. This is the "keep going, take it
        # where it is free" rule applied to the fallback list itself.
        "model": os.environ.get("FREE_LLM_HF_MODEL", ""),
        "model_candidates": (
            "HuggingFaceTB/SmolLM3-3B",
            "google/gemma-2-2b-it",
            "microsoft/Phi-3.5-mini-instruct",
            "Qwen/Qwen2.5-7B-Instruct",
            "mistralai/Mistral-7B-Instruct-v0.3",
            "meta-llama/Llama-3.1-8B-Instruct",
        ),
        "url": "https://router.huggingface.co/v1/chat/completions",
        "credit_url": "https://huggingface.co/settings/tokens",
    },
    {
        # 4th brain: an OpenAI-compatible server running the Qwen weights on a
        # free Kaggle/Colab T4. This hop is *your own tunnel*, not a hosted
        # provider, so it is keyed by a URL instead of an API key. The weights
        # themselves are verified separately (see scripts/qwen_local_brain.py)
        # because they live on Hugging Face, not in this repository.
        "id": "qwen_local",
        "label": "Qwen on free Kaggle/Colab T4 (your own tunnel)",
        "env": ("QWEN_LOCAL_URL",),
        "env_kind": "url",
        "model": os.environ.get("QWEN_LOCAL_MODEL", "strata-engine/Qwen4-35B-A3B-Strata"),
        "url": "https://api.example.invalid/v1/chat/completions",  # replaced at call time
        "credit_url": "https://colab.research.google.com/",
    },
    {
        # 6th hop: the owner's self-hosted FreeLLMAPI gateway (MIT,
        # github.com/tashfeenahmed/freellmapi). One local OpenAI-compatible
        # endpoint in front of ~87 free-tier providers with automatic
        # failover. The gateway holds every provider key itself, so no Empire
        # credential ever travels here — only the prompt and, when the owner
        # sets FREELLMAPI_KEY, the unified gateway key. `auto:balanced` lets
        # the router rank its whole enabled pool instead of pinning one model
        # id that a provider may rename next month. Inert unless FREELLMAPI_URL
        # is set, so the default chain behaves exactly as before.
        "id": "freellmapi",
        "label": "FreeLLMAPI gateway (self-hosted, free providers)",
        "env": ("FREELLMAPI_URL",),
        "env_kind": "url",
        "model": os.environ.get("FREE_LLM_FREELLMAPI_MODEL", "auto:balanced"),
        "url": "https://api.example.invalid/v1/chat/completions",  # replaced at call time
        "credit_url": "https://github.com/tashfeenahmed/freellmapi",
    },
)


def _key_for(provider: dict[str, Any]) -> tuple[str | None, str | None]:
    """Return (key, env_name). Never echo the key itself."""
    for name in provider["env"]:
        value = os.environ.get(name, "").strip()
        if value:
            return value, name
    return None, None


def provider_states() -> list[dict[str, Any]]:
    """Static wiring report — no network, no secret material."""
    rows = []
    for provider in PROVIDERS:
        key, env_name = _key_for(provider)
        rows.append({
            "id": provider["id"],
            "label": provider["label"],
            # No network call happens here, so a key alone can only ever mean
            # KEY_PRESENT. Calling it AVAILABLE would be a lie about a probe
            # that never ran -- the whole chain once read that way.
            "state": "KEY_PRESENT" if key else "WIRED_NO_KEY",
            "env_present": env_name,
            "env_expected": list(provider["env"]),
            "model": provider["model"],
            "get_key_free": provider["credit_url"],
        })
    return rows


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    # Groq sits behind Cloudflare, which answers Error 1010 ("Access denied")
    # to urllib's default Python-urllib/3.x signature before the request ever
    # reaches the API. That is a browser check, not a key check: the same key
    # works from a normal client. A plain product User-Agent is what the edge
    # expects. It identifies no secret and changes no permission.
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json",
        "User-Agent": USER_AGENT, **headers})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read().decode("utf-8", "replace")
            if response.status != 200:
                raise OSError(f"http_{response.status}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise OSError(f"http_{exc.code}:{raw[:200]}") from exc
    try:
        return json.loads(raw)
    except ValueError as exc:
        # A non-JSON body is a real answer (an HTML error page, a proxy block).
        # Keep a snippet so the trail names what came back instead of guessing.
        raise ValueError(f"non_json_body:{raw[:160]!r}") from exc


def _extract_gemini(data: dict[str, Any]) -> str:
    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("no_candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(part.get("text", "") for part in parts)


def _extract_openai(data: dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices:
        raise ValueError("no_choices")
    return (choices[0].get("message") or {}).get("content", "") or ""


def _call_gemini(provider: dict[str, Any], key: str, prompt: str, system: str) -> str:
    models = ([provider["model"]] if provider.get("model")
              else list(provider.get("model_candidates") or ()))
    if not models:
        raise ValueError("no_model_configured")
    attempts: list[str] = []
    for name in models:
        url = provider["url"].format(model=name) + "?key=" + key
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": MAX_TOKENS},
        }
        try:
            text = _extract_gemini(_post_json(url, payload, {}))
        except (OSError, ValueError) as exc:
            attempts.append(f"{name}: {exc}")
            continue
        if text.strip():
            provider["model"] = name
            return text
        attempts.append(f"{name}: empty_response")
    raise ValueError("no_candidate_model_answered: " + " | ".join(attempts)[:400])


def _call_openai_style(provider: dict[str, Any], key: str, prompt: str, system: str) -> str:
    # GITHUB_TOKEN must never travel to a third-party host.
    if provider["id"] == "github_models" and not provider["url"].startswith("https://models.github.ai/"):
        raise ValueError("refusing_offhost_github_token")
    models = ([provider["model"]] if provider.get("model")
              else list(provider.get("model_candidates") or ()))
    last: str = "no_model_configured"
    attempts: list[str] = []
    for name in models:
        payload = {
            "model": name,
            "temperature": 0.7,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": prompt}],
        }
        try:
            text = _extract_openai(
                _post_json(provider["url"], payload, {"Authorization": "Bearer " + key}))
        except (OSError, ValueError) as exc:
            detail = str(exc)
            if "http_402" in detail or "pre-paid credits" in detail:
                # Billing wall, not a dead model: say so, then keep walking.
                detail = "billing_wall_402 (free tier exhausted, model skipped): " + detail[:160]
            attempts.append(f"{name}: {detail}")
            last = attempts[-1]
            continue
        if text.strip():
            # Remember the model that actually answered so the next call is one hop.
            os.environ["FREE_LLM_HF_MODEL" if provider["id"] == "huggingface"
                      else "FREE_LLM_MODEL"] = name
            provider["model"] = name
            return text
    raise ValueError("no_candidate_model_answered: " + " | ".join(attempts)[:400])


def _call_qwen_local(provider: dict[str, Any], key: str, prompt: str, system: str) -> str:
    """Talk to the owner's own OpenAI-compatible tunnel on a free T4."""
    base = (key or "").strip().rstrip("/")
    if not (base.startswith("https://") or base.startswith("http://")):
        raise ValueError("qwen_local_url_invalid")
    payload = {
        "model": provider["model"],
        "temperature": 0.7,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    # The tunnel carries no secret of ours; it must be reachable and answer 200.
    return _extract_openai(_post_json(base + "/v1/chat/completions", payload, {}))


def _call_freellmapi(provider: dict[str, Any], key: str, prompt: str, system: str) -> str:
    """Talk to the owner's self-hosted FreeLLMAPI gateway (their own tunnel).

    The gateway authenticates /v1 with its unified key; that key is read from
    FREELLMAPI_KEY at call time and never logged. No other Empire credential
    is in scope for this caller — the gateway holds its own provider keys.
    """
    base = (key or "").strip().rstrip("/")
    if not (base.startswith("https://") or base.startswith("http://")):
        raise ValueError("freellmapi_url_invalid")
    headers: dict[str, str] = {}
    gateway_key = os.environ.get("FREELLMAPI_KEY", "").strip()
    if gateway_key:
        headers["Authorization"] = "Bearer " + gateway_key
    payload = {
        "model": provider["model"],
        "temperature": 0.7,
        "max_tokens": MAX_TOKENS,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    return _extract_openai(_post_json(base + "/v1/chat/completions", payload, headers))


CALLERS: dict[str, Callable[[dict[str, Any], str, str, str], str]] = {
    "gemini": _call_gemini,
    "groq": _call_openai_style,
    "github_models": _call_openai_style,
    "huggingface": _call_openai_style,
    "qwen_local": _call_qwen_local,
    "freellmapi": _call_freellmapi,
}


def generate(prompt: str, system: str = "", *, max_hops: int | None = None) -> dict[str, Any]:
    """Try each wired provider in order. Returns text plus an honest trail.

    Never raises: a dead chain returns ok=False with the reason per hop, so the
    caller can fall back to the deterministic local writer instead of crashing.
    """
    prompt = (prompt or "").strip()
    if not prompt:
        return {"ok": False, "text": "", "provider": None, "trail": [], "reason": "empty_prompt"}
    trail: list[dict[str, Any]] = []
    chain = PROVIDERS if max_hops is None else PROVIDERS[:max_hops]
    for provider in chain:
        key, env_name = _key_for(provider)
        if not key:
            trail.append({"id": provider["id"], "state": "WIRED_NO_KEY"})
            continue
        try:
            text = (CALLERS[provider["id"]](provider, key, prompt, system) or "").strip()
        except urllib.error.HTTPError as exc:  # quota, 401, 429 …
            trail.append({"id": provider["id"], "state": "FAILED", "reason": f"http_{exc.code}"})
            continue
        except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            # Keep what the provider actually said. A bare exception class name
            # hides the one fact that makes a failure actionable.
            detail = str(exc).strip() or type(exc).__name__
            trail.append({"id": provider["id"], "state": "FAILED",
                          "reason": detail[:300], "error": type(exc).__name__})
            continue
        if not text:
            trail.append({"id": provider["id"], "state": "FAILED", "reason": "empty_text"})
            continue
        trail.append({"id": provider["id"], "state": "OK", "env_present": env_name})
        return {"ok": True, "text": text, "provider": provider["id"], "model": provider["model"],
                "trail": trail, "paid": False}
    return {"ok": False, "text": "", "provider": None, "trail": trail, "reason": "no_provider_answered"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="Report wiring only; no network call.")
    parser.add_argument("--prompt", default="", help="Generate one short answer using the free chain.")
    args = parser.parse_args(argv)

    if args.probe or not args.prompt:
        print(json.dumps({"providers": provider_states(), "network_calls": 0,
                          "writes": 0, "paid": False}, indent=2, sort_keys=True))
        return 0

    result = generate(args.prompt)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
