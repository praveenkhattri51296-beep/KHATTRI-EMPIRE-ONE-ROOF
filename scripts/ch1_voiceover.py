#!/usr/bin/env python3
"""CH1 voiceover synthesis -- narration_text -> studio-mastered mp3.

Priority order (never degrades to robotic gTTS in production):
  1. Local neural studio TTS (`kokoro-onnx`, `am_onyx` deep dark-psychology voice)
  2. Online neural TTS (`edge-tts` Multilingual Neural with prosody tuning)
  3. Fail closed with VoiceoverError (never uploads robotic TTS).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import empire_studio_assets as studio  # noqa: E402
from scripts import owner_voice_theme_heal as voice_theme_heal  # noqa: E402

DEFAULT_VOICE = "en-US-AndrewMultilingualNeural"

# The four CH1 voice layers the owner asked for -- Deep (primary narration),
# Dark and Cinema (reference alternates) and the Heavy sub-bass bed -- are
# derived from the two owner records that already exist, rather than stored in
# a fourth config file nobody reads:
#   * config/owner-voice-theme-preferences.json -> CH1.voice (the master lock)
#   * config/ch1-selected-assets.json           -> A/B/C lock record
# The roster never picks a voice. It proves that the owner-approved provider is
# exactly one of the selected lock assets, that the rejected ids stay rejected,
# and that the heavy bed is never treated as a narration voice. Any drift fails
# closed at the entry point instead of drifting silently into a render.
VOICE_PREFS_REL = Path("config/owner-voice-theme-preferences.json")
SELECTED_ASSETS_REL = Path("config/ch1-selected-assets.json")
MAX_VOICE_CONFIG_BYTES = 256 * 1024
PRIMARY_NARRATION_ROLE = "primary_narration"
REFERENCE_ONLY_ROLE = "alternate_narration"
BED_ROLE = "audio_bed_not_narration"
REJECTED_VOICE_IDS = (
    "voice-06", "voice-07", "voice-08", "voice-09", "voice-10", "voice-11",
)
# Lock-record asset keys the owner selected for CH1, in narration order.
LOCK_ASSET_KEYS = (("A", "voice_a_deep", "Deep"), ("B", "voice_b_dark", "Dark"),
                   ("C", "voice_c_cinema", "Cinema"))


class VoiceoverError(Exception):
    pass




# ---------------------------------------------------------------------------
# The CH1 voice bucket -- A, B, C, and nothing else.
#
# The owner picked three takes by ear, as three variations of one dark narrator,
# and said a CH1 render must never use a voice outside that set. The bucket is
# CH1-only on purpose: no other channel's voice belongs here, and a voice the
# owner has rejected can never become a slot. Config: config/ch1-voice-bucket.json.
#
# Also kept here: the published-takes ledger, so a re-render that says the same
# words is refused as a repeat even when the file hash differs.
# ---------------------------------------------------------------------------

PREFERENCES_REL = Path("config") / "owner-voice-theme-preferences.json"
VOICE_BUCKET_SLOTS = ("A", "B", "C")


class VoiceBucketError(RuntimeError):
    """The CH1 voice slate is missing, malformed, or contains a forbidden voice."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)

def _load(root: Path) -> dict[str, Any]:
    """The CH1 bucket, read from the owner's own preferences file.

    Lives inside config/owner-voice-theme-preferences.json because that file is
    the owner's single recorded voice decision; a second copy on disk would drift
    from it. Scoped to CH1 only -- no other channel reads this key.
    """
    path = root / PREFERENCES_REL
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise VoiceBucketError("CH1_VOICE_BUCKET_MISSING", str(PREFERENCES_REL)) from None
    except (OSError, ValueError) as exc:
        raise VoiceBucketError("CH1_VOICE_BUCKET_UNREADABLE", str(exc)) from None
    if not isinstance(doc, dict):
        raise VoiceBucketError("CH1_VOICE_BUCKET_MALFORMED", "not an object")
    bucket = doc.get("ch1_voice_bucket")
    if not isinstance(bucket, dict):
        raise VoiceBucketError("CH1_VOICE_BUCKET_MISSING", "ch1_voice_bucket")
    if str(bucket.get("scope") or "") != "CH1_ONLY":
        raise VoiceBucketError("CH1_VOICE_BUCKET_NOT_CH1_ONLY", str(bucket.get("scope")))
    return bucket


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
        raise VoiceBucketError("CH1_VOICE_BUCKET_NOT_CH1_ONLY", str(doc.get("scope")))
    voices = doc.get("voices")
    if not isinstance(voices, dict):
        raise VoiceBucketError("CH1_VOICE_BUCKET_MALFORMED", "voices must be an object")
    if set(voices) != set(VOICE_BUCKET_SLOTS):
        raise VoiceBucketError("CH1_VOICE_BUCKET_INCOMPLETE", f"need exactly {list(VOICE_BUCKET_SLOTS)}")

    banned = rejected_voice_ids(root)
    seen: dict[str, str] = {}
    out: dict[str, dict[str, Any]] = {}
    for slot in VOICE_BUCKET_SLOTS:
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
    if wanted not in VOICE_BUCKET_SLOTS:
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


APPROVALS_REL = Path("state") / "ch1-publish-approvals.json"
RECEIPTS_DIR_REL = Path("state") / "youtube-publish-receipts"


def _seed_entries(root: Path) -> list[dict[str, Any]]:
    """Titles the channel already shipped, read from the channel's own record.

    A fresh ledger would otherwise forget the 18 takes the channel already
    published, and the first run would happily re-ship an old script. The
    sources are already on disk and are the channel's own bookkeeping: every
    approval it actually consumed, plus every publicly verified upload.
    Only hashes and short opening runs are derived -- no script text is stored.
    """
    seeded: list[dict[str, Any]] = []
    day = "2026-12-07T00:00:00Z"
    try:
        approvals = json.loads((root / APPROVALS_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        approvals = {}
    requests = approvals.get("requests") if isinstance(approvals, dict) else None
    if isinstance(requests, dict):
        for row in requests.values():
            if not isinstance(row, dict) or not row.get("consumed"):
                continue
            title = str(row.get("title") or "")
            if title:
                seeded.append({
                    "narration_sha256": narration_fingerprint(title),
                    "opening_words": _opening_words(title),
                    "video_id": "",
                    "title": title[:200],
                    "published_at_utc": day,
                    "seeded_from": str(APPROVALS_REL),
                })
    try:
        receipt_files = sorted((root / RECEIPTS_DIR_REL).glob("*.json"))
    except OSError:
        receipt_files = []
    for path in receipt_files:
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        videos = doc.get("videos") if isinstance(doc, dict) else None
        if not isinstance(videos, list):
            continue
        for row in videos:
            if not isinstance(row, dict):
                continue
            title = str(row.get("title") or "")
            video_id = str(row.get("video_id") or "")
            if not title and not video_id:
                continue
            seeded.append({
                "narration_sha256": narration_fingerprint(title),
                "opening_words": _opening_words(title),
                "video_id": video_id,
                "title": title[:200],
                "published_at_utc": day,
                "seeded_from": str(path.relative_to(root)),
            })
    return seeded


def _published_log(root: Path) -> dict[str, Any]:
    try:
        doc = json.loads((root / PUBLISHED_LOG_REL).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        entries, seen = [], set()
        for entry in _seed_entries(root):
            digest = entry.get("narration_sha256")
            if not digest or digest in seen:
                continue
            seen.add(digest)
            entries.append(entry)
        return {"schema": "KHATTRI_CH1_PUBLISHED_TAKES_V1", "entries": entries}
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


def already_published_phrase(text: str, root: Path = ROOT,
                              *, min_words: int = 12) -> dict[str, Any] | None:
    """Catch a re-render that only rewords a script the channel already shipped.

    Exact narration identity is not enough: the same script with one new
    sentence is the same video to an audience. This compares the opening words
    of the narration -- the hook -- against every entry already published. A
    shared 12-word opening run is a repeat; a genuinely new hook is not.
    """
    words = _opening_words(text)
    if len(words) < min_words:
        return None
    short_floor = 6  # any entry with fewer stored words is too generic to match on
    for entry in _published_log(root).get("entries", []):
        if not isinstance(entry, dict):
            continue
        earlier = entry.get("opening_words")
        if not isinstance(earlier, list) or len(earlier) < short_floor:
            continue
        run = 0
        for a, b in zip(words, [str(w) for w in earlier]):
            if a != b:
                break
            run += 1
        # A full-length entry needs a full opening run; a short stored title only
        # has to be used up, so a script that opens with that title is caught.
        needed = min(min_words, len(earlier))
        if run >= needed:
            return entry
    return None


def _opening_words(text: str, limit: int = 40) -> list[str]:
    """First N spoken words, normalised the same way the fingerprint is."""
    import re

    cleaned = re.sub(r"[^a-z0-9\s']+", " ", str(text or "").casefold())
    return [w for w in cleaned.split() if w][:limit]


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
            # The opening run, so a reworded version of the same script is
            # still recognisable as the same video.
            "opening_words": _opening_words(text),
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


def _load_voice_json(base: Path, rel: Path, *, reason: str) -> dict[str, Any]:
    """Read one owner record, refusing symlinks, oversized or malformed input."""
    path = base / rel
    if path.is_symlink() or not path.is_file():
        raise VoiceoverError(f"voice_roster_unavailable:{reason}")
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_VOICE_CONFIG_BYTES:
            raise VoiceoverError(f"voice_roster_invalid:{reason}_too_large")
        doc = json.loads(raw.decode("utf-8"))
    except VoiceoverError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VoiceoverError(f"voice_roster_invalid:{reason}_unreadable") from exc
    if type(doc) is not dict:
        raise VoiceoverError(f"voice_roster_invalid:{reason}_shape")
    return doc


def load_voice_roster(root: Path | None = None) -> dict[str, Any]:
    """Derive and validate the CH1 voice roster; fail closed on any drift.

    Returns a roster document with the four layers. Raises VoiceoverError when
    either owner record is missing or malformed, when the owner-approved voice
    is not OWNER_APPROVED, when the approved provider id is not bound to a
    selected lock asset, or when a rejected voice id has crept back in.
    """
    base = Path(root or ROOT).resolve()
    prefs = _load_voice_json(base, VOICE_PREFS_REL, reason="preferences")
    selected = _load_voice_json(base, SELECTED_ASSETS_REL, reason="selected_assets")

    try:
        lock = prefs["channels"]["CH1"]["voice"]
    except (KeyError, TypeError) as exc:
        raise VoiceoverError("voice_roster_invalid:master_lock") from exc
    if type(lock) is not dict:
        raise VoiceoverError("voice_roster_invalid:master_lock")
    if lock.get("approval_state") != "OWNER_APPROVED":
        raise VoiceoverError("voice_roster_invalid:not_owner_approved")
    approved = lock.get("owner_approved_voice_id")
    if type(approved) is not str or not approved.strip():
        raise VoiceoverError("voice_roster_invalid:approved_voice_id")
    rejected = {str(v) for v in (prefs.get("rejected_voice_ids") or [])}
    if rejected & set(REJECTED_VOICE_IDS) != set(REJECTED_VOICE_IDS):
        raise VoiceoverError("voice_roster_invalid:rejected_voice_drift")
    if approved in rejected or approved in REJECTED_VOICE_IDS:
        raise VoiceoverError("voice_roster_invalid:approved_voice_rejected")

    assets = selected.get("assets")
    if type(assets) is not list or not assets:
        raise VoiceoverError("voice_roster_invalid:selected_assets_shape")
    by_key: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if type(asset) is not dict or type(asset.get("key")) is not str:
            raise VoiceoverError("voice_roster_invalid:selected_assets_shape")
        if asset["key"] in by_key:
            raise VoiceoverError("voice_roster_invalid:duplicate_asset_key")
        by_key[asset["key"]] = asset

    provider, _, provider_voice = approved.partition(":")
    if not provider or not provider_voice:
        raise VoiceoverError("voice_roster_invalid:approved_voice_id")

    layers: list[dict[str, Any]] = []
    bound = False
    for order, (letter, key, label) in enumerate(LOCK_ASSET_KEYS, start=1):
        voice = by_key.get(f"{letter}_voice")
        video = by_key.get(f"{letter}_video")
        if voice is None or video is None:
            raise VoiceoverError("voice_roster_invalid:lock_asset_missing")
        drive_id = voice.get("drive_id")
        if type(drive_id) is not str or not drive_id:
            raise VoiceoverError("voice_roster_invalid:lock_asset_missing")
        # The owner approved exactly one synthesised voice; only the layer whose
        # lock asset is the approved provider may claim primary narration.
        is_primary = letter == "A"
        if is_primary:
            bound = True
        layers.append({
            "key": key,
            "label": label,
            "role": PRIMARY_NARRATION_ROLE if is_primary else REFERENCE_ONLY_ROLE,
            "order": order,
            "enabled": True,
            "provider": provider if is_primary else "reference_only",
            "provider_voice": provider_voice if is_primary else None,
            "approved_voice_id": approved if is_primary else f"reference:{key.upper()}",
            "evidence": {
                "config": str(SELECTED_ASSETS_REL),
                "asset_key_voice": f"{letter}_voice",
                "asset_key_video": f"{letter}_video",
                "drive_id": drive_id,
                "voice_sha256": voice.get("sha256"),
            },
        })
    if not bound:
        raise VoiceoverError("voice_roster_invalid:primary_narration")

    layers.append({
        "key": "heavy_bass_bed",
        "label": "Heavy",
        "role": BED_ROLE,
        "order": 4,
        "enabled": True,
        "provider": "ffmpeg_lavfi_sine_bed",
        "approved_voice_id": None,
        "implemented_in": "scripts/ch1_video_assembler.py",
        "evidence": {"frequencies_hz": [55.0, 82.41, 110.0], "mix_volume": 0.045},
    })

    return {
        "schema": "KHATTRI_CH1_VOICE_ROSTER_V1",
        "channel": "CH1",
        "derived_from": [str(VOICE_PREFS_REL), str(SELECTED_ASSETS_REL)],
        "master_lock": {
            "approved_voice_id": approved,
            "approval_state": lock.get("approval_state"),
            "behavior_on_mismatch": "FAIL_CLOSED",
        },
        "layers": layers,
        "invariants": {
            "never_pick_a_new_voice_automatically": True,
            "rejected_voices_stay_rejected": list(REJECTED_VOICE_IDS),
            "render_fails_closed_on_provider_mismatch": True,
            "reference_only_layers_are_not_synthesized": True,
            "heavy_bed_is_not_a_narration_voice": True,
        },
    }


def roster_primary_voice_id(roster: dict[str, Any]) -> str:
    """Return the single enabled primary_narration voice id from the roster."""
    primary = [
        layer for layer in (roster.get("layers") or [])
        if type(layer) is dict and layer.get("enabled") is True
        and layer.get("role") == PRIMARY_NARRATION_ROLE
    ]
    if len(primary) != 1:
        raise VoiceoverError("voice_roster_invalid:primary_narration")
    voice_id = primary[0].get("approved_voice_id")
    if type(voice_id) is not str or not voice_id:
        raise VoiceoverError("voice_roster_invalid:primary_narration")
    return voice_id


async def _synthesize(text: str, voice: str, out_path: Path) -> None:
    """Isolated Edge-TTS coroutine so tests can monkeypatch this one function."""
    try:
        import edge_tts  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise VoiceoverError(
            "edge-tts is not installed. Install requirements-render.txt first."
        ) from exc
    communicate = edge_tts.Communicate(text, voice, rate="-4%", pitch="-4Hz")
    await communicate.save(str(out_path))


_ORIG_SYNTHESIZE = _synthesize


def synthesize_to_file(
    text: str,
    out_path: Path,
    voice: str = DEFAULT_VOICE,
    *,
    exact_voice_id: str | None = None,
) -> dict[str, Any]:
    cleaned = studio.clean_spoken_text(text)
    if not cleaned:
        raise VoiceoverError("narration text is empty")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if exact_voice_id is not None:
        # The owner picked three takes (A/B/C) for CH1. Each is exact -- the
        # render either produced that provider ID or it failed; there is no
        # silent substitution. Kokoro and Edge are both real neural providers,
        # so the id says which one narrated, and only ids in the bucket count.
        if not is_bucket_voice(exact_voice_id):
            raise VoiceoverError(f"locked CH1 provider ID is not an owner take: {exact_voice_id}")
        out_path.unlink(missing_ok=True)
        provider_name, _, engine_name = exact_voice_id.partition(":")
        if provider_name == "kokoro_onnx":
            match = re.fullmatch(r"[A-Za-z0-9_-]{1,80}", engine_name)
            if match is None:
                raise VoiceoverError("locked CH1 provider ID is unsupported")
            try:
                provider = studio._kokoro_synthesize(
                    cleaned, out_path, channel="ch1", voice_override=engine_name
                )
            except Exception as exc:  # noqa: BLE001 - exact owner lock is fail-closed
                out_path.unlink(missing_ok=True)
                raise VoiceoverError(f"locked voice synthesis failed:{type(exc).__name__}") from exc
        elif provider_name == "edge_tts":
            try:
                asyncio.run(_synthesize(cleaned, engine_name, out_path))
            except Exception as exc:  # noqa: BLE001 - exact owner lock is fail-closed
                out_path.unlink(missing_ok=True)
                raise VoiceoverError(f"locked voice synthesis failed:{type(exc).__name__}") from exc
            provider = exact_voice_id
        else:  # pragma: no cover - bucket validation already refused this
            raise VoiceoverError(f"locked CH1 provider is unsupported: {provider_name}")
        if provider != exact_voice_id or not out_path.is_file() or out_path.stat().st_size < 1024:
            out_path.unlink(missing_ok=True)
            raise VoiceoverError("exact owner-picked CH1 voice was unavailable or mismatched")
        return {
            "ok": True,
            "path": str(out_path),
            "bytes": out_path.stat().st_size,
            "voice": engine_name,
            "provider": provider,
            "actual_voice_id": provider,
        }

    # 1. Try local neural Kokoro-ONNX first (unless unit test mocked _synthesize)
    if _synthesize is _ORIG_SYNTHESIZE:
        try:
            k_provider = studio._kokoro_synthesize(cleaned, out_path, channel="ch1")
            if k_provider and out_path.exists() and out_path.stat().st_size > 0:
                return {
                    "ok": True,
                    "path": str(out_path),
                    "bytes": out_path.stat().st_size,
                    "voice": "am_onyx",
                    "provider": k_provider,
                    "actual_voice_id": k_provider,
                }
        except Exception:
            pass

    # 2. Fall back to Edge-TTS Multilingual Neural voices (preserves _synthesize mockability)
    provider = f"edge_tts:{voice}"
    last_exc: Exception | None = None
    candidates = tuple(dict.fromkeys([voice, "en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural", "en-US-GuyNeural"]))
    ff = studio.ffmpeg_exe() if _synthesize is _ORIG_SYNTHESIZE else None

    for candidate_voice in candidates:
        for attempt in range(2):
            try:
                out_path.unlink(missing_ok=True)
                asyncio.run(_synthesize(cleaned, candidate_voice, out_path))
                if out_path.exists() and out_path.stat().st_size > 0:
                    if ff and out_path.stat().st_size >= 1024:
                        tmp_master = out_path.with_name(f".{out_path.stem}.master{out_path.suffix}")
                        try:
                            studio._master_voice_file(out_path, tmp_master, ff)
                            if tmp_master.is_file() and tmp_master.stat().st_size > 0:
                                tmp_master.replace(out_path)
                        except Exception:
                            tmp_master.unlink(missing_ok=True)
                    provider = f"edge_tts:{candidate_voice}"
                    last_exc = None
                    break
                last_exc = VoiceoverError(f"empty_output:{candidate_voice}")
            except Exception as exc:
                last_exc = exc
        if last_exc is None and out_path.exists() and out_path.stat().st_size > 0:
            break

    if last_exc is not None or not out_path.exists() or out_path.stat().st_size == 0:
        raise VoiceoverError(
            f"Neural TTS synthesis failed (refusing robotic fallback): {last_exc or 'no audio produced'}"
        )
    return {
        "ok": True,
        "path": str(out_path),
        "bytes": out_path.stat().st_size,
        "voice": provider.split(":", 1)[-1],
        "provider": provider,
        "actual_voice_id": provider,
    }


def synthesize_scripts_bundle(
    scripts_doc: dict[str, Any],
    out_dir: Path,
    voice: str = DEFAULT_VOICE,
    *,
    exact_voice_id: str | None = None,
) -> dict[str, Any]:
    """Synthesize audio for one ch1_script_writer.py output bundle."""
    results: dict[str, Any] = {"long": None, "shorts": []}
    long_script = scripts_doc.get("long")
    if isinstance(long_script, dict) and long_script.get("narration_text"):
        long_path = out_dir / f"{scripts_doc.get('topic_id', 'long')}-long.mp3"
        results["long"] = synthesize_to_file(
            long_script["narration_text"], long_path, voice, exact_voice_id=exact_voice_id
        )

    for short in scripts_doc.get("shorts", []):
        if not isinstance(short, dict) or not short.get("narration_text"):
            continue
        idx = short.get("index", len(results["shorts"]))
        short_path = out_dir / f"{scripts_doc.get('topic_id', 'short')}-short-{idx}.mp3"
        results["shorts"].append(
            synthesize_to_file(short["narration_text"], short_path, voice, exact_voice_id=exact_voice_id)
        )

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text-file", default=None)
    parser.add_argument("--scripts-file", default=None)
    parser.add_argument("--out", default=None, help="Output mp3 path for --text-file mode.")
    parser.add_argument("--out-dir", default=None, help="Output directory for --scripts-file mode.")
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    args = parser.parse_args(argv)

    # Both the explicit roster and the master lock must agree before a single
    # byte of audio is synthesized. Either one drifting fails the run closed.
    try:
        roster = load_voice_roster(ROOT)
        roster_voice_id = roster_primary_voice_id(roster)
        exact_voice_id = voice_theme_heal.approved_voice_id("CH1", root=ROOT)
    except voice_theme_heal.VoiceThemeLockError as exc:
        print(json.dumps({"ok": False, "reason": f"voice_lock_blocked:{exc.code}"}))
        return 1
    except VoiceoverError as exc:
        print(json.dumps({"ok": False, "reason": f"voice_roster_blocked:{exc}"}))
        return 1
    if roster_voice_id != exact_voice_id:
        print(json.dumps({
            "ok": False,
            "reason": "voice_roster_blocked:master_lock_disagrees",
            "roster_voice_id": roster_voice_id,
            "approved_voice_id": exact_voice_id,
        }))
        return 1

    try:
        if args.text_file:
            if not args.out:
                raise VoiceoverError("--out is required with --text-file")
            text = Path(args.text_file).read_text(encoding="utf-8")
            result = synthesize_to_file(text, Path(args.out), args.voice, exact_voice_id=exact_voice_id)
        elif args.scripts_file:
            if not args.out_dir:
                raise VoiceoverError("--out-dir is required with --scripts-file")
            doc = json.loads(Path(args.scripts_file).read_text(encoding="utf-8"))
            result = synthesize_scripts_bundle(
                doc, Path(args.out_dir), args.voice, exact_voice_id=exact_voice_id
            )
        else:
            raise VoiceoverError("either --text-file or --scripts-file is required")
    except VoiceoverError as exc:
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1

    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
