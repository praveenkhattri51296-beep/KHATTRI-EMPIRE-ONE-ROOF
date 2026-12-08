#!/usr/bin/env python3
"""Ask the AI chain one real question and record who actually answered.

The point is not the answer. The point is proof that a model replied without a
new credential, so the empire's writing, judging and repair lanes stop depending
on an interactive session.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import free_llm_adapter as adapter  # noqa: E402

QUESTION = ("Reply with exactly one word: GREEN")
PROMPT = ("You are a status check for the Khattri Empire build. "
          "Answer in one word.")


def provider_states() -> list[dict]:
    """Reuse the adapter's own report so this file cannot drift from it."""
    return adapter.provider_states()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write")
    args = ap.parse_args()

    started = time.time()
    result: dict
    try:
        outcome = adapter.generate(QUESTION, PROMPT)
        text = (outcome or {}).get("text") or ""
        result = {"answered": bool(text.strip()),
                  "answer": text.strip()[:200],
                  "provider": (outcome or {}).get("provider"),
                  "trail": (outcome or {}).get("trail"),
                  "reason": (outcome or {}).get("reason")}
    except Exception as exc:  # noqa: BLE001 - the failure is the finding
        result = {"answered": False, "error": type(exc).__name__,
                  "detail": str(exc)[:300]}

    report = {
        "schema": "EMPIRE_AI_BRAIN_PROOF_V1",
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "question": QUESTION,
        "latency_seconds": round(time.time() - started, 2),
        "result": result,
        "providers": provider_states(),
        "free_chain": ["github_models (GITHUB_TOKEN)", "gemini", "groq", "qwen_local"],
        "new_secret_required": False,
        "truth": ("A proof of one answer at one moment. It does not establish "
                  "quality, uptime, or that every provider in the chain works."),
    }
    if args.write:
        out = Path(args.write)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if result.get("answered") else 1


if __name__ == "__main__":
    raise SystemExit(main())
