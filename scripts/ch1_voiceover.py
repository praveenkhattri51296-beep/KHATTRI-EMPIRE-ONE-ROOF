#!/usr/bin/env python3
"""CH1 voiceover synthesis -- narration_text -> mp3, via edge-tts.

edge-tts (see requirements-render.txt) is the chosen CPU-only, no-API-key
TTS engine already pinned for this repo's render pipeline. This module is a
thin, testable wrapper: it does not decide content, it only turns already
-written narration text into audio.

The actual network call to Microsoft's TTS endpoint only succeeds from a
machine with normal internet access (e.g. a GitHub Actions hosted runner);
this sandbox's outbound allowlist does not include it, so this module keeps
the network call behind one swappable function (`_synthesize`) so tests can
mock it without needing real network access.

Usage:
    python -I -B scripts/ch1_voiceover.py --text-file runtime/narration.txt --out runtime/narration.mp3
    python -I -B scripts/ch1_voiceover.py --scripts-file runtime/ch1-scripts.json --out-dir runtime/audio
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_VOICE = "en-US-GuyNeural"  # a dark/measured narration-friendly English voice


class VoiceoverError(Exception):
    pass


async def _synthesize(text: str, voice: str, out_path: Path) -> None:
    """Isolated so tests can monkeypatch this one function instead of
    needing a real network call."""
    try:
        import edge_tts  # type: ignore
    except ImportError as exc:  # pragma: no cover - exercised only without the dep installed
        raise VoiceoverError(
            "edge-tts is not installed. Install requirements-render.txt first."
        ) from exc
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(out_path))


def _gtts_synthesize(text: str, out_path: Path) -> None:
    try:
        from gtts import gTTS  # type: ignore
    except ImportError as exc:  # pragma: no cover
        raise VoiceoverError("neither edge-tts nor gTTS is available") from exc
    tts = gTTS(text=text, lang="en", tld="com", slow=False)
    tts.save(str(out_path))


def synthesize_to_file(text: str, out_path: Path, voice: str = DEFAULT_VOICE) -> dict[str, Any]:
    text = (text or "").strip()
    if not text:
        raise VoiceoverError("narration text is empty")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    provider = f"edge_tts:{voice}"
    last_exc: Exception | None = None
    for candidate_voice in dict.fromkeys([voice, "en-US-AndrewMultilingualNeural"]):
        try:
            asyncio.run(_synthesize(text, candidate_voice, out_path))
            provider = f"edge_tts:{candidate_voice}"
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
    if last_exc is not None:
        try:
            _gtts_synthesize(text, out_path)
            provider = "gtts:en"
        except Exception as gtts_exc:
            raise VoiceoverError(
                f"TTS synthesis failed (edge-tts={type(last_exc).__name__}: {last_exc}; gtts={gtts_exc})"
            ) from gtts_exc
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise VoiceoverError(f"synthesis produced no audio at {out_path}")
    return {"ok": True, "path": str(out_path), "bytes": out_path.stat().st_size, "voice": voice, "provider": provider}


def synthesize_scripts_bundle(scripts_doc: dict[str, Any], out_dir: Path,
                               voice: str = DEFAULT_VOICE) -> dict[str, Any]:
    """Synthesize audio for one ch1_script_writer.py output bundle
    (one long script + two shorts) into out_dir."""
    results: dict[str, Any] = {"long": None, "shorts": []}
    long_script = scripts_doc.get("long")
    if isinstance(long_script, dict) and long_script.get("narration_text"):
        long_path = out_dir / f"{scripts_doc.get('topic_id', 'long')}-long.mp3"
        results["long"] = synthesize_to_file(long_script["narration_text"], long_path, voice)

    for short in scripts_doc.get("shorts", []):
        if not isinstance(short, dict) or not short.get("narration_text"):
            continue
        idx = short.get("index", len(results["shorts"]))
        short_path = out_dir / f"{scripts_doc.get('topic_id', 'short')}-short-{idx}.mp3"
        results["shorts"].append(synthesize_to_file(short["narration_text"], short_path, voice))

    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--text-file", default=None)
    parser.add_argument("--scripts-file", default=None)
    parser.add_argument("--out", default=None, help="Output mp3 path for --text-file mode.")
    parser.add_argument("--out-dir", default=None, help="Output directory for --scripts-file mode.")
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    args = parser.parse_args(argv)

    try:
        if args.text_file:
            if not args.out:
                raise VoiceoverError("--out is required with --text-file")
            text = Path(args.text_file).read_text(encoding="utf-8")
            result = synthesize_to_file(text, Path(args.out), args.voice)
        elif args.scripts_file:
            if not args.out_dir:
                raise VoiceoverError("--out-dir is required with --scripts-file")
            doc = json.loads(Path(args.scripts_file).read_text(encoding="utf-8"))
            result = synthesize_scripts_bundle(doc, Path(args.out_dir), args.voice)
        else:
            raise VoiceoverError("either --text-file or --scripts-file is required")
    except VoiceoverError as exc:
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1

    print(json.dumps(result, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
