#!/usr/bin/env python3
"""Read-only CH2 (Toonbaazi) owner-control / autonomy readiness gate.

This is CH2's analogue of scripts/ch1_control_gate.py, but it does NOT copy
CH1's checks verbatim: CH1's gate encodes a specific, already-completed
history of owner identity verification (Windows policy diagnostics, a
hashed branding pack, a verifier package) that CH2 has never gone through
and must not pretend to have gone through. Inventing an equivalent fake
history for CH2 would be dishonest. Instead this gate checks exactly what
actually exists for CH2 today:

  1. config/toonbaazi-channel-lock.json -- channel identity is locked and
     external_publish_authorized is true (the owner, not this script, must
     flip that flag once CH2 is really ready to go live; see that file's
     own boundaries).
  2. toonbaazi/production/owner-autonomy-grant.json -- the three owner
     checkpoints (voice_selection, character_image_and_branding,
     episode_1_sample_clip) exist and episode_1_sample_clip has actually
     been accepted (checked live via ch2_telegram_clip_gate.autonomy_unlocked(),
     not just by reading a status string, so a stale or hand-edited string
     in the grant file can never substitute for the real Telegram record).
  3. Branding assets (DP + banner) are present on disk if and only if the
     owner has approved character_image_and_branding -- this gate will not
     claim readiness while that checkpoint is still open.

Nothing here authorizes a YouTube upload by itself. scripts/ch2_youtube_publish.py
additionally requires its own per-episode (or, post-autonomy-unlock,
automated) Telegram approval record before it will call the network.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "reports/ch2-control-gate.json"
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from scripts import ch2_telegram_clip_gate as clip_gate  # noqa: E402

REQUIRED_CHECKPOINT_IDS = (
    "voice_selection",
    "character_image_and_branding",
    "episode_1_sample_clip",
)
BRANDING_ASSET_CANDIDATES = (
    ROOT / "toonbaazi/branding/toonbaazi-profile.png",
    ROOT / "toonbaazi/branding/toonbaazi-banner.png",
)


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate(root: Path = ROOT) -> tuple[dict[str, Any], list[str]]:
    failures: list[str] = []
    checks: dict[str, Any] = {}

    try:
        lock = _load(root / "config/toonbaazi-channel-lock.json")
    except (OSError, json.JSONDecodeError):
        return _blocked(root, "channel lock file missing or unreadable")
    identity_locked = lock.get("identity_locked") is True
    publish_authorized = lock.get("external_publish_authorized") is True
    checks["channel_identity"] = {
        "state": "PASS" if identity_locked else "BLOCKED",
        "channel_identity": lock.get("channel_identity"),
        "identity_locked": identity_locked,
    }
    if not identity_locked:
        failures.append("CH2 channel identity is not locked")
    checks["external_publish_flag"] = {
        "state": "PASS" if publish_authorized else "BLOCKED",
        "external_publish_authorized": publish_authorized,
        "note": "Owner-only flag in config/toonbaazi-channel-lock.json. This gate never flips it.",
    }
    if not publish_authorized:
        failures.append("CH2 external_publish_authorized is false -- owner has not flipped it on yet")

    try:
        grant = _load(root / "toonbaazi/production/owner-autonomy-grant.json")
    except (OSError, json.JSONDecodeError):
        return _blocked(root, "owner-autonomy-grant.json missing or unreadable", prior_failures=failures)
    checkpoints = {c.get("checkpoint"): c for c in grant.get("owner_retained_checkpoints", []) if isinstance(c, dict)}
    missing_ids = [cid for cid in REQUIRED_CHECKPOINT_IDS if cid not in checkpoints]
    if missing_ids:
        failures.append(f"owner-autonomy-grant.json is missing checkpoint(s): {missing_ids}")

    clip_unlocked = False
    try:
        clip_unlocked = bool(clip_gate.autonomy_unlocked())
    except Exception:  # fail closed on any unexpected gate error, never assume unlocked
        clip_unlocked = False
    checks["episode_1_sample_clip_checkpoint"] = {
        "state": "PASS" if clip_unlocked else "OPEN",
        "verified_via": "ch2_telegram_clip_gate.autonomy_unlocked() live state, not a status string",
        "unlocked": clip_unlocked,
    }
    if not clip_unlocked:
        failures.append("episode_1_sample_clip checkpoint not yet accepted -- CH2 autonomy is not unlocked")

    branding_checkpoint = checkpoints.get("character_image_and_branding", {})
    branding_approved_claim = branding_checkpoint.get("status", "").upper().startswith("APPROVED")
    branding_assets_present = all(p.is_file() for p in BRANDING_ASSET_CANDIDATES)
    checks["branding_assets"] = {
        "state": "PASS" if (branding_approved_claim and branding_assets_present) else "OPEN",
        "owner_claims_approved": branding_approved_claim,
        "assets_present_on_disk": branding_assets_present,
        "checked_paths": [str(p.relative_to(root)) for p in BRANDING_ASSET_CANDIDATES],
    }
    if not (branding_approved_claim and branding_assets_present):
        failures.append("character image / DP / banner checkpoint not yet approved with assets on disk")

    voice_checkpoint = checkpoints.get("voice_selection", {})
    voice_status = str(voice_checkpoint.get("status", ""))
    voice_open = voice_status.upper().startswith("OPEN")
    checks["voice_selection"] = {
        "state": "OPEN" if voice_open else "PASS",
        "status_text": voice_status,
    }
    if voice_open:
        failures.append("voice_selection checkpoint still open (GOLU has no accepted Drive candidate)")

    ready = not failures
    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "channel": "Toonbaazi (CH2)",
        "overall": "READY" if ready else "BLOCKED",
        "readonly_control_ready": ready,
        "checks": checks,
        "failures": failures,
        "boundaries": {
            "oauth_bypassed": False,
            "youtube_write_authorized": False,
            "branding_changed": False,
            "flips_external_publish_authorized": False,
            "credentials_or_tokens_included": False,
        },
    }
    return report, failures


def _blocked(root: Path, reason: str, prior_failures: list[str] | None = None) -> tuple[dict[str, Any], list[str]]:
    failures = (prior_failures or []) + [reason]
    report = {
        "version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "channel": "Toonbaazi (CH2)",
        "overall": "BLOCKED",
        "readonly_control_ready": False,
        "checks": {},
        "failures": failures,
        "boundaries": {
            "oauth_bypassed": False,
            "youtube_write_authorized": False,
            "branding_changed": False,
            "flips_external_publish_authorized": False,
            "credentials_or_tokens_included": False,
        },
    }
    return report, failures


def main() -> int:
    report, failures = evaluate()
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
