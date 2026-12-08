#!/usr/bin/env python3
"""Record which required secrets exist in the runtime environment.

Never reads, prints, hashes or stores a value. Only the boolean presence of a
non-empty string is recorded, because that is the only fact the readiness probes
need and the only fact that is safe to commit.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

REQUIRED = {
    "TELEGRAM_BOT_TOKEN": "owner notifications and gate acceptances",
    "TELEGRAM_CHAT_ID": "destination chat for those messages",
    "YT_CREDENTIALS": "CH1 YouTube OAuth client",
    "YT_TOKENS_MAIN": "CH1 YouTube upload token",
    "EXPECTED_CHANNEL_ID": "CH1 channel identity (the name envcheck already uses)",
    "DROPBOX_TOKEN": "runner-side Dropbox backup sync",
    "GOOGLE_DRIVE_SA_JSON": "runner-side Drive backup sync",
    "GOOGLE_DRIVE_FOLDER_ID": "Drive destination folder",
    "HF_TOKEN": "model and dataset storage",
    "KAGGLE_KEY": "Kaggle GPU notebooks",
    "GEMINI_API_KEY": "Gemini reasoning fallback",
    "GROQ_API_KEY": "Groq fast inference",
    "CH2_YOUTUBE_TOKEN": "CH2 upload token",
    "CH3_YOUTUBE_TOKEN": "CH3 upload token",
    "RENDER_API_KEY": "Render deploy control",
}
OPTIONAL = {"GOOGLE_DRIVE_SA_JSON", "GOOGLE_DRIVE_FOLDER_ID", "RENDER_API_KEY"}


def presence() -> dict[str, bool]:
    return {name: bool(os.environ.get(name, "").strip()) for name in REQUIRED}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write")
    args = ap.parse_args()
    found = presence()
    present = sorted(k for k, v in found.items() if v)
    missing_required = sorted(k for k, v in found.items() if not v and k not in OPTIONAL)
    missing_optional = sorted(k for k, v in found.items() if not v and k in OPTIONAL)
    total = len(REQUIRED)
    report = {
        "schema": "EMPIRE_ENV_PRESENCE_V1",
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "present": found,
        "present_count": len(present),
        "total": total,
        "percent": round(100.0 * len(present) / total, 1),
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "values_recorded": False,
        "truth": ("Presence only. A present secret is not a working secret: it "
                  "has not been exercised here. Absent means the runner could not "
                  "see it, which is also what happens on a fork or a PR."),
    }
    if args.write:
        out = Path(args.write)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
