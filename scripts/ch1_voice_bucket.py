#!/usr/bin/env python3
"""CH1 voice A/B/C — the three takes the owner picked, and nothing else.

The owner picked three voices by ear, as three variations of one dark narrator
(A, B, C), and said plainly that a CH1 render must never use a voice outside
that set. Before this file existed the only recorded decision was a single
approved voice plus three "alternatives for review", and the code locked to the
single one -- so variation was not possible, and any drift toward a voice the
owner never chose had nothing to fail against.

Rules kept here:
  * exactly three slots: A, B, C;
  * every slot must be an owner-picked variation;
  * a voice the owner has rejected can never be a slot;
  * an unknown or empty slate is a refusal, never a guess;
  * no other channel's voice may appear here (bucket stays CH1-only).

This is data plus a check. It renders nothing and uploads nothing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BUCKET_REL = Path("config") / "ch1-voice-bucket.json"
PREFERENCES_REL = Path("config") / "owner-voice-theme-preferences.json"

SLOTS = ("A", "B", "C")


class VoiceBucketError(RuntimeError):
    """The CH1 voice slate is missing, malformed, or contains a forbidden voice."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


def _load(root: Path) -> dict[str, Any]:
    path = root / BUCKET_REL
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise VoiceBucketError("CH1_VOICE_BUCKET_MISSING", str(BUCKET_REL)) from None
    except (OSError, ValueError) as exc:
        raise VoiceBucketError("CH1_VOICE_BUCKET_UNREADABLE", str(exc)) from None
    if not isinstance(doc, dict):
        raise VoiceBucketError("CH1_VOICE_BUCKET_MALFORMED", "not an object")
    return doc


def rejected_voice_ids(root: Path = ROOT) -> frozenset[str]:
    """Voices the owner refused. They may never appear in the bucket."""
    try:
        prefs = json.loads((root / PREFERENCES_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    rejected = prefs.get("rejected_voice_ids") if isinstance(prefs, dict) else None
    if not isinstance(rejected, list):
        return frozenset()
    return frozenset(str(item) for item in rejected if isinstance(item, str))


def load_bucket(root: Path = ROOT) -> dict[str, dict[str, Any]]:
    """Return {A: {...}, B: {...}, C: {...}} or raise VoiceBucketError."""
    doc = _load(root)
    if doc.get("channel") != "CH1":
        raise VoiceBucketError("CH1_VOICE_BUCKET_WRONG_CHANNEL", str(doc.get("channel")))
    if doc.get("scope") != "CH1_ONLY":
        raise VoiceBucketError("CH1_VOICE_BUCKET_NOT_CH1_SCOPED", str(doc.get("scope")))
    voices = doc.get("voices")
    if not isinstance(voices, dict):
        raise VoiceBucketError("CH1_VOICE_BUCKET_MALFORMED", "voices must be an object")
    if set(voices) != set(SLOTS):
        raise VoiceBucketError("CH1_VOICE_BUCKET_INCOMPLETE", f"need exactly {list(SLOTS)}")

    banned = rejected_voice_ids(root)
    seen: dict[str, str] = {}
    out: dict[str, dict[str, Any]] = {}
    for slot in SLOTS:
        row = voices.get(slot)
        if not isinstance(row, dict):
            raise VoiceBucketError("CH1_VOICE_BUCKET_MALFORMED", f"slot {slot} is not an object")
        voice_id = str(row.get("voice_id") or "").strip()
        if not voice_id:
            raise VoiceBucketError("CH1_VOICE_SLOT_EMPTY", slot)
        if row.get("owner_picked") is not True:
            # A slot the owner never picked is not a variation, it is a guess.
            raise VoiceBucketError("CH1_VOICE_NOT_OWNER_PICKED", f"{slot}={voice_id}")
        if voice_id in banned:
            raise VoiceBucketError("CH1_VOICE_IS_OWNER_REJECTED", f"{slot}={voice_id}")
        if voice_id.casefold() in seen:
            raise VoiceBucketError(
                "CH1_VOICE_SLOT_DUPLICATE", f"{slot} repeats {seen[voice_id.casefold()]}"
            )
        seen[voice_id.casefold()] = slot
        out[slot] = {"voice_id": voice_id, **{k: v for k, v in row.items() if k != "voice_id"}}
    return out


def voice_for(slot: str, root: Path = ROOT) -> str:
    """Exact provider voice id for one slot, or raise. Never falls back."""
    wanted = str(slot or "").strip().upper()
    if wanted not in SLOTS:
        raise VoiceBucketError("CH1_VOICE_SLOT_UNKNOWN", str(slot))
    return load_bucket(root)[wanted]["voice_id"]


def is_bucket_voice(voice_id: str, root: Path = ROOT) -> bool:
    """True only for a voice that is one of the three owner-picked takes."""
    wanted = str(voice_id or "").strip().casefold()
    if not wanted:
        return False
    try:
        bucket = load_bucket(root)
    except VoiceBucketError:
        return False
    return any(row["voice_id"].casefold() == wanted for row in bucket.values())


# ---------------------------------------------------------------------------
# Published takes: the owner's rule is that a video already uploaded must not be
# uploaded again. CH1 drifts toward the same few narration scripts, so a re-render
# that says the same words is the same video to an audience even when the file
# hash differs. This ledger remembers what was actually published, by narration
# text, so a repeat is refused and the factory has to write something new.
# ---------------------------------------------------------------------------

PUBLISHED_LOG_REL = Path("state") / "ch1-published-takes.json"
MAX_PUBLISHED_TAKES = 500


def narration_fingerprint(text: str) -> str:
    """Stable identity of what the video SAYS, ignoring spacing and case."""
    import hashlib
    import re

    normalised = re.sub(r"\s+", " ", str(text or "")).strip().casefold()
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _published_log(root: Path) -> dict[str, Any]:
    try:
        doc = json.loads((root / PUBLISHED_LOG_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        return {"schema": "KHATTRI_CH1_PUBLISHED_TAKES_V1", "entries": []}
    return doc


def already_published(text: str, root: Path = ROOT) -> dict[str, Any] | None:
    """Return the earlier published entry for this narration, or None."""
    fingerprint = narration_fingerprint(text)
    if not text or not str(text).strip():
        return None
    for entry in _published_log(root).get("entries", []):
        if isinstance(entry, dict) and entry.get("narration_sha256") == fingerprint:
            return entry
    return None


def record_published(text: str, *, video_id: str = "", title: str = "",
                     root: Path = ROOT) -> None:
    """Remember a published narration so the next cycle cannot repeat it.

    Append-only and bounded. Best-effort: a failure to write must never fail a
    publish that already succeeded.
    """
    from datetime import datetime, timezone

    fingerprint = narration_fingerprint(text)
    if not text or not str(text).strip():
        return
    try:
        doc = _published_log(root)
        entries = [e for e in doc["entries"] if isinstance(e, dict)]
        if any(e.get("narration_sha256") == fingerprint for e in entries):
            return
        entries.append({
            "narration_sha256": fingerprint,
            "video_id": str(video_id or ""),
            "title": str(title or "")[:200],
            "published_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        doc = {
            "schema": "KHATTRI_CH1_PUBLISHED_TAKES_V1",
            "entries": entries[-MAX_PUBLISHED_TAKES:],
        }
        path = root / PUBLISHED_LOG_REL
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError:
        return


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else ROOT
    try:
        bucket = load_bucket(root)
    except VoiceBucketError as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1
    print(json.dumps({"ok": True, "channel": "CH1", "voices": bucket}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
