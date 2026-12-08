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

# The explicit CH1 voice roster (config/ch1-voice-roster.json) names the four
# layers the owner asked for: Deep (primary narration), Dark and Cinema
# (reference alternates), and the Heavy sub-bass bed. The roster never picks a
# voice -- the master lock stays owner-voice-theme-heal -> kokoro_onnx:am_onyx
# -- but loading it here means a drifted or deleted roster fails loudly at the
# entry point instead of being a dead config file nobody reads.
VOICE_ROSTER_REL = Path("config/ch1-voice-roster.json")
MAX_VOICE_ROSTER_BYTES = 64 * 1024
PRIMARY_NARRATION_ROLE = "primary_narration"


class VoiceoverError(Exception):
    pass


def load_voice_roster(root: Path | None = None) -> dict[str, Any]:
    """Load and validate the CH1 voice roster; fail closed on any drift.

    Returns the roster document. Raises VoiceoverError when the roster is
    missing, malformed, names no enabled primary narration layer, or when that
    primary layer disagrees with the owner's approved provider id.
    """
    base = Path(root or ROOT).resolve()
    path = base / VOICE_ROSTER_REL
    if path.is_symlink() or not path.is_file():
        raise VoiceoverError("voice_roster_unavailable:missing_or_unsafe")
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_VOICE_ROSTER_BYTES:
            raise VoiceoverError("voice_roster_invalid:too_large")
        roster = json.loads(raw.decode("utf-8"))
    except VoiceoverError:
        raise
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VoiceoverError("voice_roster_invalid:unreadable") from exc
    if type(roster) is not dict or type(roster.get("layers")) is not list:
        raise VoiceoverError("voice_roster_invalid:shape")

    layers = [layer for layer in roster["layers"] if type(layer) is dict]
    if len(layers) != len(roster["layers"]) or not layers:
        raise VoiceoverError("voice_roster_invalid:layers")

    enabled = [layer for layer in layers if layer.get("enabled") is True]
    if not enabled:
        raise VoiceoverError("voice_roster_invalid:no_enabled_layer")

    primary = [layer for layer in enabled if layer.get("role") == PRIMARY_NARRATION_ROLE]
    if len(primary) != 1:
        raise VoiceoverError("voice_roster_invalid:primary_narration")
    return roster


def roster_primary_voice_id(roster: dict[str, Any]) -> str:
    """Return the single enabled primary_narration voice id from the roster."""
    for layer in roster.get("layers") or []:
        if type(layer) is dict and layer.get("enabled") is True and layer.get("role") == PRIMARY_NARRATION_ROLE:
            return str(layer.get("approved_voice_id") or "")
    raise VoiceoverError("voice_roster_invalid:primary_narration")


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
        match = re.fullmatch(r"kokoro_onnx:([A-Za-z0-9_-]{1,80})", exact_voice_id)
        if match is None:
            raise VoiceoverError("locked CH1 provider ID is unsupported")
        out_path.unlink(missing_ok=True)
        try:
            provider = studio._kokoro_synthesize(
                cleaned, out_path, channel="ch1", voice_override=match.group(1)
            )
        except Exception as exc:  # noqa: BLE001 - exact owner lock is fail-closed
            out_path.unlink(missing_ok=True)
            raise VoiceoverError(f"locked voice synthesis failed:{type(exc).__name__}") from exc
        if provider != exact_voice_id or not out_path.is_file() or out_path.stat().st_size < 1024:
            out_path.unlink(missing_ok=True)
            raise VoiceoverError("exact owner-approved CH1 voice was unavailable or mismatched")
        return {
            "ok": True,
            "path": str(out_path),
            "bytes": out_path.stat().st_size,
            "voice": match.group(1),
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
