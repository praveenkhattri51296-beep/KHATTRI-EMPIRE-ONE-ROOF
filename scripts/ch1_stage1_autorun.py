#!/usr/bin/env python3
"""CH1 Stage-1 autorun -- runs every --produce cycle automatically, zero gate.

Wires the four report-only Stage-1 modules (ported from the standby laptop
kit, kit-source-v11.23/app/scripts/) into the GitHub-Actions CH1 pipeline so
they run on their own, every day, with no extra Owner tap and no change to
the existing Telegram publish-approval gate:

  * ch1_pillar_package -- turns today's topic into a 10x cross-pillar
    content package (CH1/CH2/Instagram/Facebook variants).
  * ch1_igfb_prep      -- pre-formats an Instagram + Facebook spec for
    today's topic so it is ready the moment those pillars get real API
    credentials. No Instagram/Facebook account is connected today, so this
    never posts anywhere -- it only prepares the spec in advance.
  * ch1_ctr_doctor     -- reads runtime/ch1-autopilot/analytics.json if the
    Owner has dropped one in and plans a thumbnail/title rescue for
    underperforming videos. With no analytics file (today's default; the
    CH1 OAuth token only has `youtube.upload` scope) it honestly reports
    `unknown`, never a fabricated result.
  * ch1_exif_scrubber  -- strips identifying metadata from any JPEG/PNG
    sitting in runtime/ch1-autopilot/images/. CH1 has no thumbnail-image
    step yet, so this is a no-op today and activates itself the moment one
    is added -- no further wiring required then.

Every module is prep/report-only: zero network calls, zero publish, zero
upload, nothing shared across pillars (Zero-Mix). A failure in any one
module is caught and recorded in the returned summary -- it NEVER raises,
NEVER blocks, and NEVER fails video production or publishing. This file
adds capability; it does not touch ch1_control_gate.py, the Telegram
approval gate, or anything YouTube-publish related.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import ch1_pillar_package as pillar_package  # noqa: E402
from scripts import ch1_igfb_prep as igfb_prep  # noqa: E402
from scripts import ch1_ctr_doctor as ctr_doctor  # noqa: E402
from scripts import ch1_exif_scrubber as exif_scrubber  # noqa: E402

_FILLER_WORDS = ("Daily", "Story", "Explained", "Moment", "Signal", "Pattern")


def derive_three_word_idea(topic_title: str) -> str:
    """Pillar package requires EXACTLY 3 plain-English words. Topic titles
    are rarely exactly 3 words, so this deterministically pads/trims them
    instead of inventing unrelated content."""
    words = [w for w in re.findall(r"[A-Za-z]+", topic_title or "")]
    if len(words) >= 3:
        return " ".join(words[:3])
    filler = iter(w for w in _FILLER_WORDS if w.lower() not in {x.lower() for x in words})
    while len(words) < 3:
        words.append(next(filler, "Topic"))
    return " ".join(words)


def _write_json(path: Path, payload: dict) -> None:
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def run(runtime_dir: Path, topic_title: str) -> dict[str, Any]:
    """Runs all four Stage-1 modules for one day's topic. Never raises --
    every module's failure is caught and recorded as its own result entry
    so one broken module can never take the others (or video production)
    down with it."""
    stage1_dir = runtime_dir / "stage1"
    idea = derive_three_word_idea(topic_title)
    results: dict[str, Any] = {"idea": idea, "topic_title": topic_title}

    try:
        package, reason = pillar_package.build_package(idea)
        if package is not None:
            _write_json(stage1_dir / "pillar-package.json", package)
            results["pillar_package"] = {"ok": True, "assets_generated": package["assets_generated"]}
        else:
            results["pillar_package"] = {"ok": False, "reason": reason}
    except Exception as exc:  # pragma: no cover - defensive, must never block the run
        results["pillar_package"] = {"ok": False, "reason": f"exception:{type(exc).__name__}"}

    try:
        spec, reason = igfb_prep.build_spec(topic_title)
        if spec is not None:
            _write_json(stage1_dir / "igfb-prep.json", spec)
            results["igfb_prep"] = {"ok": True, "shortfalls": spec["hashtag_shortfalls"]}
        else:
            results["igfb_prep"] = {"ok": False, "reason": reason}
    except Exception as exc:  # pragma: no cover
        results["igfb_prep"] = {"ok": False, "reason": f"exception:{type(exc).__name__}"}

    try:
        analytics_path = runtime_dir / "analytics.json"
        plan = ctr_doctor.build_plan(analytics_path)
        _write_json(stage1_dir / "ctr-rescue-plan.json", plan)
        results["ctr_doctor"] = {
            "ok": True,
            "analytics_state": plan["analytics_state"],
            "rescues_needed": plan["rescues_needed"],
        }
    except Exception as exc:  # pragma: no cover
        results["ctr_doctor"] = {"ok": False, "reason": f"exception:{type(exc).__name__}"}

    try:
        images_dir = runtime_dir / "images"
        out_dir = stage1_dir / "scrubbed"
        if images_dir.is_dir():
            files = sorted(p for p in images_dir.iterdir()
                            if p.is_file() and p.name.lower().endswith((".jpg", ".jpeg", ".png")))
        else:
            files = []
        records = [exif_scrubber.scrub_file(f, out_dir) for f in files]
        scrubbed = [r for r in records if r["state"] == "scrubbed"]
        _write_json(stage1_dir / "exif-scrub-receipts.json", {
            "schema": exif_scrubber.SCHEMA,
            "receipts": scrubbed,
            "files_seen": len(files),
        })
        results["exif_scrubber"] = {"ok": True, "files_seen": len(files), "scrubbed": len(scrubbed)}
    except Exception as exc:  # pragma: no cover
        results["exif_scrubber"] = {"ok": False, "reason": f"exception:{type(exc).__name__}"}

    return results


if __name__ == "__main__":  # pragma: no cover - manual diagnostic entry point
    import argparse
    import json

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runtime", default=str(ROOT / "runtime" / "ch1-autopilot"))
    ap.add_argument("--topic-title", required=True)
    args = ap.parse_args()
    print(json.dumps(run(Path(args.runtime), args.topic_title), indent=2, default=str))
