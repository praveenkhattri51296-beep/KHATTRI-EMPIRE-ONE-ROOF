#!/usr/bin/env python3
"""Unified Studio Visuals, Local Neural Voice (Kokoro-ONNX + Edge-TTS) & Viral Captions.

Replaces plain Pillow boxes, choppy captions, and robotic gTTS with:
  1. Local CPU neural studio TTS via `kokoro-onnx` (auto-cached from GitHub
     Releases `model-files-v1.1`, zero API keys, zero 403 blocking) with
     `edge-tts` Multilingual Neural prosody fallback — never silently
     downgrading to robotic `gTTS` in production.
  2. Real photorealistic / cinematic shot artwork fetched per-shot from
     zero-key public generators/archives (Pollinations Flux + NASA Image API +
     Wikimedia Commons), strictly validated for non-blank variance & resolution,
     with smooth 24fps Lanczos Ken Burns motion & cross-dissolve blending.
  3. Clean, human-readable, speech-weighted 3–4 word kinetic subtitles with
     clause-aware grouping (zero mid-word slicing or markdown bullet clutter).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

KOKORO_RELEASE_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1"
KOKORO_MODEL_NAME = "kokoro-v1.0.int8.onnx"
KOKORO_VOICES_NAME = "voices-v1.0.bin"

# CH1's owner-selected voice variation, transcribed verbatim from the owner's
# own lock record `CH1-VOICE-A-LOCK.json` (Dropbox
# /TRILL-IMMORTAL-ECOSYSTEM-BRAIN/04-channel-firewalls/CH1-unfortunatelyhuman/01-YouTube/,
# sha256 0751f501...17c9, drive_id 1_8iBI0JbKrTIf4Xjiz9CkRW9OpuWN7SD).
#
# The owner approved ONE variation by ear: speed 0.9, pitch_ratio 0.98, a 0.26 s
# inter-sentence gap, the per-sentence pitch shift
# "asetrate=23520,aresample=24000,atempo=1.020408163" and the mastering chain
# "highpass 45 Hz; 100 Hz EQ +2.8 dB; compressor 3:1; -14 LUFS, TP -2 dB;
# 44100 Hz stereo". Before this, the code ran a DIFFERENT variation (speed 0.96,
# no pitch shift, 0.18 s gap, 75 Hz highpass with a 3.2 kHz presence boost), so
# every CH1 render was a voice the owner never picked. Re-rendering changes the
# audio, which changes the video sha256, so this also stops a previously shipped
# take from being re-sent as if it were new.
CH1_LOCKED_VOICE_RECIPE: dict[str, Any] = {
    "voice": "am_onyx",
    "speed": 0.9,
    "lang": "en-us",
    "pitch_ratio": 0.98,
    "inter_sentence_gap_seconds": 0.26,
    # Applied per sentence, before the sentences are concatenated.
    "pitch_processing": "asetrate=23520,aresample=24000,atempo=1.020408163",
    # Applied once to the assembled narration.
    "mastering": "highpass=f=45,equalizer=f=100:width_type=q:width=1.0:g=2.8,"
                 "acompressor=threshold=-20dB:ratio=3:attack=10:release=110:makeup=2dB",
    "loudness_target_lufs": -14,
    "true_peak_db": -2.0,
    "sample_rate": 44100,
    "channels": 2,
}

CHANNEL_KOKORO_PROFILES: dict[str, dict[str, Any]] = {
    "ch1": dict(CH1_LOCKED_VOICE_RECIPE),
    "ch3": {"voice": "am_michael", "speed": 1.04, "lang": "en-us"},
    "instagram": {"voice": "af_heart", "speed": 1.07, "lang": "en-us"},
    "facebook": {"voice": "af_bella", "speed": 1.04, "lang": "en-us"},
}

CHANNEL_EDGE_PROFILES: dict[str, dict[str, Any]] = {
    "ch1": {
        "voices": ("en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural", "en-US-GuyNeural"),
        "rate": "-4%",
        "pitch": "-4Hz",
    },
    "ch3": {
        "voices": ("en-US-BrianMultilingualNeural", "en-US-GuyNeural", "en-GB-RyanNeural"),
        "rate": "+4%",
        "pitch": "+0Hz",
    },
    "instagram": {
        "voices": ("en-US-AvaMultilingualNeural", "en-IN-NeerjaNeural", "en-US-EmmaMultilingualNeural"),
        "rate": "+5%",
        "pitch": "+1Hz",
    },
    "facebook": {
        "voices": ("en-US-AvaMultilingualNeural", "en-US-AndrewMultilingualNeural"),
        "rate": "+2%",
        "pitch": "+0Hz",
    },
}

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_WS_RE = re.compile(r"\s+")
_BULLET_LINE_RE = re.compile(r"(?m)^\s*[-*•]+\s+")


def load_bold_font(size: int):
    from PIL import ImageFont

    for candidate in FONT_CANDIDATES:
        if os.path.isfile(candidate):
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def clean_spoken_text(text: str) -> str:
    """Turn markdown/draft strings into clean, natural spoken prose."""
    txt = _BULLET_LINE_RE.sub("", text or "")
    txt = txt.replace("--", ", ").replace("—", ", ").replace("**", "").replace("__", "")
    txt = txt.replace("`", "")
    txt = _WS_RE.sub(" ", txt).strip()
    return txt


_META_PREFIX_RE = re.compile(
    r"(?i)\b(?:source|log)\s*:\s*|\b(?:core finding|primary source verified|verified source log)\b\s*[-—:]*\s*"
)


def clean_display_text(text: str) -> str:
    """Clean text for on-screen titles/captions (zero markdown bullets, raw dashes, or meta-tags)."""
    txt = _BULLET_LINE_RE.sub("", text or "")
    txt = _META_PREFIX_RE.sub("", txt)
    txt = txt.replace("--", " — ").replace("**", "").replace("__", "")
    txt = _WS_RE.sub(" ", txt).strip(" -—:")
    return txt


def smart_clip(text: str, max_chars: int) -> str:
    """Clip cleanly on a word/sentence boundary without slicing a word in half."""
    cleaned = clean_display_text(text)
    if len(cleaned) <= max_chars:
        return cleaned
    clipped = cleaned[:max_chars].rsplit(" ", 1)[0].rstrip(",;:- ")
    return clipped if clipped else cleaned[:max_chars].strip()


def ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass
    import shutil

    return shutil.which("ffmpeg")


def _kokoro_cache_dir() -> Path:
    env_dir = os.environ.get("KOKORO_CACHE_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    return Path.home() / ".cache" / "khattri-studio" / "kokoro"


def _download_file(url: str, dest: Path, *, min_bytes: int = 1024, timeout: float = 120.0) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size >= min_bytes:
        return True
    tmp = dest.with_name(f".{dest.name}.tmp.{os.getpid()}")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "KhattriEmpireStudio/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return False
            with tmp.open("wb") as handle:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    handle.write(chunk)
        if tmp.stat().st_size < min_bytes:
            tmp.unlink(missing_ok=True)
            return False
        tmp.replace(dest)
        return True
    except Exception:
        tmp.unlink(missing_ok=True)
        return False


def _ensure_kokoro_models() -> tuple[Path, Path] | None:
    cache = _kokoro_cache_dir()
    model_path = cache / KOKORO_MODEL_NAME
    voices_path = cache / KOKORO_VOICES_NAME
    ok_model = _download_file(f"{KOKORO_RELEASE_BASE}/{KOKORO_MODEL_NAME}", model_path, min_bytes=20_000_000)
    ok_voices = _download_file(f"{KOKORO_RELEASE_BASE}/{KOKORO_VOICES_NAME}", voices_path, min_bytes=1_000_000)
    if ok_model and ok_voices:
        return model_path, voices_path
    return None


_KOKORO_INSTANCE: Any = None


def _get_kokoro_engine():
    global _KOKORO_INSTANCE  # noqa: PLW0603
    if _KOKORO_INSTANCE is not None:
        return _KOKORO_INSTANCE
    try:
        from kokoro_onnx import Kokoro  # type: ignore
    except ImportError:
        return None
    paths = _ensure_kokoro_models()
    if paths is None:
        return None
    model_path, voices_path = paths
    _KOKORO_INSTANCE = Kokoro(str(model_path), str(voices_path))
    return _KOKORO_INSTANCE


def _master_voice_file(
    raw_audio: Path,
    out_path: Path,
    ffmpeg: str,
    *,
    profile: dict[str, Any] | None = None,
) -> None:
    """Master the raw narration to broadcast level.

    A channel profile may pin the exact owner-approved chain ("mastering") and
    output format ("sample_rate", "channels"). When it does, that chain is used
    verbatim; otherwise the generic clean-broadcast chain applies. CH1's pin
    exists because the owner approved one specific variation by ear.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prof = profile or {}
    af = prof.get("mastering") or (
        "highpass=f=75,equalizer=f=3200:width_type=q:width=1.2:g=2.5,"
        "acompressor=threshold=-20dB:ratio=2.8:attack=10:release=110:makeup=2dB"
    )
    sample_rate = int(prof.get("sample_rate") or 48000)
    channels = int(prof.get("channels") or 2)
    cmd = [ffmpeg, "-y", "-i", str(raw_audio), "-af", af, "-ar", str(sample_rate), "-ac", str(channels)]
    if out_path.suffix.lower() == ".mp3":
        cmd += ["-c:a", "libmp3lame", "-b:a", "192k"]
    else:
        cmd += ["-c:a", "pcm_s16le"]
    cmd.append(str(out_path))
    subprocess.run(cmd, check=True, capture_output=True)


def _kokoro_synthesize(text: str, out_path: Path, *, channel: str, voice_override: str | None = None) -> str | None:
    kokoro = _get_kokoro_engine()
    if kokoro is None:
        return None
    ff = ffmpeg_exe()
    if not ff:
        return None
    prof = CHANNEL_KOKORO_PROFILES.get(channel.lower(), CHANNEL_KOKORO_PROFILES["ch3"])
    voice = voice_override or prof["voice"]
    speed = float(prof.get("speed", 1.0))
    lang = str(prof.get("lang", "en-us"))
    # A channel may pin the owner-chosen pitch shift and sentence gap exactly.
    # When it does, use them instead of the generic defaults, so a render really
    # is the variation the owner approved by ear.
    pitch_processing = prof.get("pitch_processing")
    gap_seconds = float(prof.get("inter_sentence_gap_seconds", 0.18))

    # Split long scripts by sentence so Kokoro keeps crisp prosody and memory bounded
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    if not sentences:
        return None

    import numpy as np

    pcm_chunks: list[Any] = []
    sr_out = 24000
    pause_samples = int(gap_seconds * sr_out)
    silence = np.zeros(pause_samples, dtype=np.float32)
    for idx, sent in enumerate(sentences):
        samples, sr = kokoro.create(sent, voice=voice, speed=speed, lang=lang)
        sr_out = int(sr)
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size:
            pcm_chunks.append(arr)
            if idx < len(sentences) - 1:
                pcm_chunks.append(silence)
    if not pcm_chunks:
        return None
    merged = np.concatenate(pcm_chunks)
    pcm16 = np.clip(merged * 32767.0, -32767, 32767).astype(np.int16)

    with tempfile.TemporaryDirectory() as tmp:
        raw_wav = Path(tmp) / "kokoro_raw.wav"
        with wave.open(str(raw_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr_out)
            wf.writeframes(pcm16.tobytes())
        if pitch_processing:
            shifted = Path(tmp) / "kokoro_pitched.wav"
            subprocess.run(
                [ff, "-y", "-i", str(raw_wav), "-af", pitch_processing, str(shifted)],
                check=True,
                capture_output=True,
            )
            raw_wav = shifted
        _master_voice_file(raw_wav, out_path, ff, profile=prof)
    if out_path.is_file() and out_path.stat().st_size > 1024:
        return f"kokoro_onnx:{voice}"
    return None


async def _edge_tts_save_prosody(text: str, voice: str, out_mp3: Path, *, rate: str = "+0%", pitch: str = "+0Hz") -> None:
    import edge_tts  # type: ignore

    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    await comm.save(str(out_mp3))


def synthesize_studio_speech(
    text: str,
    out_path: Path,
    *,
    channel: str = "ch3",
    voice_override: str | None = None,
    edge_voices: tuple[str, ...] | None = None,
    allow_gtts: bool = False,
    exact_provider_id: str | None = None,
) -> dict[str, Any]:
    """Synthesize clean human-sounding studio speech -> out_path (.wav or .mp3).

    Order:
      1. Local neural `kokoro-onnx` (zero 403/network dependency after model cache)
      2. Online `edge-tts` Multilingual Neural voices with channel prosody
      3. Refuses robotic `gTTS` unless `allow_gtts=True` is explicitly passed.
    """
    spoken = clean_spoken_text(text)
    if not spoken:
        return {"ok": False, "reason": "empty_spoken_text"}

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    ch_key = channel.lower()

    # An owner-locked render is a hard provider pin, not a preference. Remove
    # any stale output first and never fall through to Edge-TTS or gTTS when
    # the exact provider is unavailable or reports a different identity.
    if exact_provider_id is not None:
        match = re.fullmatch(r"kokoro_onnx:([A-Za-z0-9_-]{1,80})", exact_provider_id)
        if match is None:
            return {"ok": False, "reason": "unsupported_exact_provider_id"}
        out_path.unlink(missing_ok=True)
        provider = None
        try:
            provider = _kokoro_synthesize(
                spoken, out_path, channel=ch_key, voice_override=match.group(1)
            )
        except Exception as exc:  # noqa: BLE001 - exact voice failure is fail-closed
            out_path.unlink(missing_ok=True)
            return {"ok": False, "reason": f"exact_voice_synthesis_failed:{type(exc).__name__}"}
        if provider != exact_provider_id or not out_path.is_file() or out_path.stat().st_size < 1024:
            out_path.unlink(missing_ok=True)
            return {"ok": False, "reason": "exact_voice_unavailable_or_mismatch", "provider": provider}
        return {
            "ok": True,
            "path": str(out_path),
            "provider": provider,
            "actual_voice_id": provider,
            "bytes": out_path.stat().st_size,
        }

    # 1. Local neural Kokoro-ONNX (unlocked legacy path)
    try:
        provider = _kokoro_synthesize(spoken, out_path, channel=ch_key, voice_override=voice_override)
        if provider:
            return {"ok": True, "path": str(out_path), "provider": provider, "bytes": out_path.stat().st_size}
    except Exception:
        pass

    # 2. Edge-TTS Multilingual Neural voices
    ff = ffmpeg_exe()
    eprof = CHANNEL_EDGE_PROFILES.get(ch_key, CHANNEL_EDGE_PROFILES["ch3"])
    candidates = edge_voices or eprof["voices"]
    rate = str(eprof.get("rate", "+0%"))
    pitch = str(eprof.get("pitch", "+0Hz"))
    last_err = ""
    with tempfile.TemporaryDirectory() as tmp:
        raw_mp3 = Path(tmp) / "edge_raw.mp3"
        for cand in candidates:
            for attempt in range(2):
                try:
                    raw_mp3.unlink(missing_ok=True)
                    asyncio.run(_edge_tts_save_prosody(spoken, cand, raw_mp3, rate=rate, pitch=pitch))
                    if raw_mp3.is_file() and raw_mp3.stat().st_size >= 1024:
                        if ff:
                            _master_voice_file(raw_mp3, out_path, ff)
                        elif out_path.suffix.lower() == ".mp3":
                            out_path.write_bytes(raw_mp3.read_bytes())
                        if out_path.is_file() and out_path.stat().st_size >= 1024:
                            return {
                                "ok": True,
                                "path": str(out_path),
                                "provider": f"edge_tts:{cand}",
                                "bytes": out_path.stat().st_size,
                            }
                except Exception as exc:
                    last_err = f"{type(exc).__name__}:{exc}"
                    if attempt == 0:
                        import time

                        time.sleep(0.4)

    # 3. Optional explicit-only fallback (disabled by default in production)
    if allow_gtts and ff:
        try:
            from gtts import gTTS  # type: ignore

            with tempfile.TemporaryDirectory() as tmp:
                g_mp3 = Path(tmp) / "gtts_raw.mp3"
                gTTS(text=spoken, lang="en", tld="com", slow=False).save(str(g_mp3))
                if g_mp3.is_file() and g_mp3.stat().st_size >= 512:
                    _master_voice_file(g_mp3, out_path, ff)
                    if out_path.is_file() and out_path.stat().st_size >= 1024:
                        return {
                            "ok": True,
                            "path": str(out_path),
                            "provider": "gtts:en",
                            "bytes": out_path.stat().st_size,
                        }
        except Exception as exc:
            last_err = f"{last_err};gtts:{type(exc).__name__}"

    return {"ok": False, "reason": f"neural_tts_unavailable:{last_err or 'no_engine'}"}


def _validate_and_fit_image(raw_bytes: bytes, out_path: Path, width: int, height: int) -> bool:
    """Ensure downloaded bytes are a real, sharp, non-blank image and fit cleanly."""
    import io
    from PIL import Image, ImageOps, ImageStat

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            rgb = img.convert("RGB")
            if min(rgb.size) < 320:
                return False
            stat = ImageStat.Stat(rgb.convert("L"))
            if float(stat.stddev[0]) < 12.0:
                return False
            fitted = ImageOps.fit(rgb, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            out_path.parent.mkdir(parents=True, exist_ok=True)
            fitted.save(out_path, format="PNG")
            return out_path.is_file() and out_path.stat().st_size > 10_000
    except Exception:
        return False


def _fetch_pollinations_image(prompt: str, width: int, height: int, seed: int, timeout: float = 24.0) -> bytes | None:
    # Keep aspect ratio exact while asking Flux for crisp 768-side generation
    if height > width:
        gw, gh = 768, 1344
    elif width > height:
        gw, gh = 1344, 768
    else:
        gw, gh = 1024, 1024
    full_prompt = (
        f"{prompt.strip()}, photorealistic cinema photography, dramatic atmospheric lighting, "
        "shallow depth of field, ultra sharp 8k, no text, no words, no letters, no watermark"
    )
    q = urllib.parse.quote(full_prompt, safe="")
    url = f"https://image.pollinations.ai/prompt/{q}?model=flux&width={gw}&height={gh}&seed={seed}&nologo=true&enhance=true"
    req = urllib.request.Request(url, headers={"User-Agent": "KhattriEmpireStudio/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            ctype = str(resp.headers.get("Content-Type") or "").lower()
            if ctype and "image/" not in ctype:
                return None
            data = resp.read(16_000_000)
            return data if len(data) > 8192 else None
    except Exception:
        return None


def _fetch_nasa_image(query: str, timeout: float = 15.0) -> bytes | None:
    q = urllib.parse.quote(query.strip()[:120], safe="")
    api_url = f"https://images-api.nasa.gov/search?q={q}&media_type=image"
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": "KhattriEmpireStudio/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        items = ((doc.get("collection") or {}).get("items")) or []
        for item in items[:5]:
            for link in item.get("links") or []:
                href = str(link.get("href") or "")
                if href.startswith("https://") and href.lower().endswith((".jpg", ".jpeg", ".png")):
                    r2 = urllib.request.Request(href, headers={"User-Agent": "KhattriEmpireStudio/1.0"})
                    with urllib.request.urlopen(r2, timeout=timeout) as ir:
                        data = ir.read(16_000_000)
                        if len(data) > 12_000:
                            return data
    except Exception:
        return None
    return None


def _fetch_wikimedia_image(
    query: str, timeout: float = 15.0, variant: int = 0,
) -> bytes | None:
    """Fetch an editorial photograph for `query`.

    `variant` chooses among the returned candidates. Search results are ordered
    and stable, so asking the same phrase five times yields the same top hit five
    times -- which is a slideshow even though every fetch succeeded. Rotating by
    the scene index is what makes consecutive scenes differ.
    """
    q = urllib.parse.quote(query.strip()[:100], safe="")
    url = (
        f"https://commons.wikimedia.org/w/api.php?action=query&generator=search"
        f"&gsrnamespace=6&gsrsearch={q}&gsrlimit=5&prop=imageinfo&iiprop=url|mime"
        f"&iiurlwidth=1280&format=json"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "KhattriEmpireStudio/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            doc = json.loads(resp.read().decode("utf-8"))
        pages = ((doc.get("query") or {}).get("pages")) or {}
        ordered = list(pages.values())
        if ordered and variant:
            shift = variant % len(ordered)
            ordered = ordered[shift:] + ordered[:shift]
        for page in ordered:
            infos = page.get("imageinfo") or []
            for info in infos:
                mime = str(info.get("mime") or "").lower()
                if mime not in ("image/jpeg", "image/png", "image/webp"):
                    continue
                thumb = str(info.get("thumburl") or info.get("url") or "")
                if thumb.startswith("https://"):
                    r2 = urllib.request.Request(thumb, headers={"User-Agent": "KhattriEmpireStudio/1.0"})
                    with urllib.request.urlopen(r2, timeout=timeout) as ir:
                        data = ir.read(16_000_000)
                        if len(data) > 12_000:
                            return data
    except Exception:
        return None
    return None


# Words that carry no search value: they describe the *treatment* the renderer
# applies (cinematography, lighting, grading) rather than the subject. Wikimedia
# matches on subjects, so these actively hurt the query.
_STYLE_WORDS = frozenset({
    "cinematic", "cinematography", "chiaroscuro", "noir", "moody", "dramatic",
    "atmospheric", "shallow", "depth", "field", "color", "colour", "grading",
    "film", "still", "35mm", "grain", "high-end", "thriller", "photography",
    "psychology", "psychological", "tension", "metaphor", "dark", "subtle",
    "sharp", "soft", "lighting", "lit", "rim", "isolated", "minimalist",
})


def _search_phrase_from_prompt(
    prompt: str, *, max_words: int = 7, variant: int = 0,
) -> str:
    """A plain subject phrase for an image search, from a styled art prompt.

    "lone silhouette standing under flickering streetlight in dark rainy alley,
    moody noir cinematography, chiaroscuro shadows" becomes
    "lone silhouette standing under flickering streetlight raining alley".

    Two things here are load-bearing and were both wrong before.

    FIRST: the clause taken must be the one that varies. The CH1 renderer builds
    each scene as `"{backdrop}, dark psychology visual metaphor for: {topic}"`,
    so the FIRST clause is the backdrop -- one of eight fixed strings -- and the
    topic lives in the second. Taking clause 0 meant every scene in a video
    searched for the same backdrop, returned the same photograph, and the render
    encoded that one picture for its whole runtime. Measured: five scenes, five
    successful fetches, one distinct image hash. That is the slideshow.

    SECOND: search results are ordered, so the same phrase always returns the
    same top hit. `variant` (the scene index) rotates which acceptable result is
    taken, so consecutive scenes built on the same backdrop still get different
    photographs instead of the first one five times.

    When a prompt has no varying clause at all, the whole prompt is used rather
    than silently colliding.
    """
    if not prompt:
        return ""
    clauses = [c for c in prompt.split(",") if c and c.strip()]

    def _subject(clause: str) -> list[str]:
        words = [w for w in re.split(r"[^A-Za-z0-9'-]+", clause) if w]
        return [w for w in words if w.lower() not in _STYLE_WORDS]

    # Prefer a clause that explicitly introduces the varying subject. The CH1
    # renderer marks it as "... visual metaphor for: {topic}"; that marker is a
    # far better signal than clause position or length, and clause position was
    # exactly what broke this.
    for clause in clauses:
        lowered = clause.lower()
        if "for:" in lowered:
            tail = clause.split("for:", 1)[1]
            subject = _subject(tail)
            if subject:
                return " ".join(subject[:max_words]).strip()

    # No marker: take the first clause with enough subject words to search on.
    for clause in clauses:
        subject = _subject(clause)
        if len(subject) >= 3:
            return " ".join(subject[:max_words]).strip()

    # Last resort: the whole prompt, styled words removed.
    words = _subject(prompt)
    return " ".join((words or prompt.split())[:max_words]).strip()


def _cached_image_is_usable(path: Path) -> bool:
    """Is a cached frame worth reusing, or should it be fetched again?

    Same two questions `_validate_and_fit_image` asks of a fresh download, asked
    of the cache: does it decode to a real size, and does it have enough
    luminance spread to be a photograph rather than a flat plate? Keeping the
    rules identical means the cache cannot hold something a download would have
    been rejected for.
    """
    import io

    from PIL import Image, ImageStat

    try:
        raw = Path(path).read_bytes()
        with Image.open(io.BytesIO(raw)) as img:
            rgb = img.convert("RGB")
            if min(rgb.size) < 320:
                return False
            return float(ImageStat.Stat(rgb.convert("L")).stddev[0]) >= 12.0
    except Exception:
        return False


def fetch_cinematic_visual(
    prompt: str,
    out_path: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    seed: int = 1,
    editorial_query: str | None = None,
) -> dict[str, Any]:
    """Fetch & cache a crisp real AI or editorial photograph at out_path."""
    out_path = Path(out_path)
    # The disk cache used to short-circuit on file size alone. That is how a bad
    # image becomes permanent: any cached plate above 10 KB was served forever,
    # so a scene that fell back once kept its synthetic plate even after the
    # fetch path was fixed. Worse, size says nothing about whether the picture
    # is usable -- the procedural fallbacks are all comfortably over the limit.
    #
    # A cached frame is now re-checked for the same two properties the download
    # validator enforces: real dimensions and real luminance spread. A flat or
    # tiny cached image is discarded and re-fetched instead of being trusted.
    if out_path.is_file() and out_path.stat().st_size > 10_000:
        if _cached_image_is_usable(out_path):
            return {"ok": True, "path": str(out_path), "source": "cached_disk"}
        try:
            out_path.unlink()
        except OSError:
            pass

    seed_int = seed if seed > 0 else int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8], 16)

    # 1. Pollinations Flux AI scene matching the exact shot prompt
    raw = _fetch_pollinations_image(prompt, width=width, height=height, seed=seed_int)
    if raw and _validate_and_fit_image(raw, out_path, width, height):
        return {"ok": True, "path": str(out_path), "source": "pollinations_flux"}

    # 2. Editorial photograph fallbacks.
    #
    # These used to run ONLY when the caller passed an explicit editorial_query,
    # and the CH1 renderer never does -- its specs carry a prompt and a seed,
    # nothing else. So when Pollinations was unreachable every single scene fell
    # through to the caller's procedural fallback. That fallback drew one dark
    # gradient with a jittered spotlight: five scenes hashed as five distinct
    # images while differing by at most 10.17 on an 8x8 luma comparison, i.e.
    # the viewer saw one picture and the evidence said five.
    #
    # A real photograph is always better than a synthetic plate, so when no
    # editorial_query was supplied these now derive a search phrase from the
    # prompt itself. NASA stays gated behind editorial_query because its corpus
    # is space and earth science and would return nonsense for a noir prompt;
    # Wikimedia searches anything, so it gets a chance on every scene.
    query = (editorial_query or "").strip()
    if query:
        raw_nasa = _fetch_nasa_image(query)
        if raw_nasa and _validate_and_fit_image(raw_nasa, out_path, width, height):
            return {"ok": True, "path": str(out_path), "source": "nasa_images"}

    derived = query or _search_phrase_from_prompt(prompt, variant=seed)
    if derived:
        raw_wiki = _fetch_wikimedia_image(derived, variant=seed_int if seed <= 0 else seed)
        if raw_wiki and _validate_and_fit_image(raw_wiki, out_path, width, height):
            return {"ok": True, "path": str(out_path), "source": "wikimedia_commons"}

    return {"ok": False, "reason": "remote_visual_unavailable"}


def fetch_cinematic_visuals_batch(
    specs: list[dict[str, Any]],
    *,
    width: int = 1080,
    height: int = 1920,
    max_workers: int = 4,
) -> list[dict[str, Any]]:
    """Fetch multiple shot/scene visuals concurrently while preserving input order."""
    from concurrent.futures import ThreadPoolExecutor

    if not specs:
        return []

    def _one(spec: dict[str, Any]) -> dict[str, Any]:
        return fetch_cinematic_visual(
            str(spec.get("prompt") or ""),
            Path(spec["out_path"]),
            width=width,
            height=height,
            seed=int(spec.get("seed") or 1),
            editorial_query=spec.get("editorial_query"),
        )

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(specs)))) as pool:
        return list(pool.map(_one, specs))


_SCRIM_CACHE: dict[tuple[int, int, float, float], Any] = {}


def _get_scrim_overlay(width: int, height: int, darken_top: float, darken_bottom: float):
    from PIL import Image, ImageDraw

    key = (width, height, round(float(darken_top), 3), round(float(darken_bottom), 3))
    cached = _SCRIM_CACHE.get(key)
    if cached is not None:
        return cached
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    top_h = int(height * 0.28)
    for step in range(24):
        u = 1.0 - (step / 23.0)
        a = int(255 * darken_top * (u ** 1.4))
        y_a = int(step * top_h / 24)
        y_b = int((step + 1) * top_h / 24) + 1
        odraw.rectangle((0, y_a, width, y_b), fill=(6, 8, 14, a))

    bot_start = int(height * 0.54)
    bot_h = height - bot_start
    for step in range(28):
        u = step / 27.0
        a = int(255 * darken_bottom * (u ** 1.25))
        y_a = bot_start + int(step * bot_h / 28)
        y_b = bot_start + int((step + 1) * bot_h / 28) + 1
        odraw.rectangle((0, y_a, width, y_b), fill=(6, 8, 14, a))

    _SCRIM_CACHE[key] = overlay
    return overlay


def render_ken_burns_frame(
    img: Any,
    *,
    width: int,
    height: int,
    progress: float,
    shot_index: int,
    darken_top: float = 0.35,
    darken_bottom: float = 0.62,
):
    """Apply smooth 24fps sub-pixel zoom/pan + cached cinema gradient scrims."""
    from PIL import Image

    t = max(0.0, min(1.0, float(progress)))
    ease = 0.5 - 0.5 * math.cos(math.pi * t)
    # Travel is what the media QC actually measures. It samples two frames 0.45s
    # apart and demands a mean luma delta of 0.75, but a whole scene spans one
    # Ken Burns ramp, so 0.45s of a 1.02->1.13 push is only ~0.1% of the frame --
    # measured 0.639 against a 0.75 floor, and every CH1 short was refused as
    # "low_motion_variance" (run 48593097043). The floor is correct: a channel
    # whose shots do not move is a slideshow. The motion was simply too small to
    # exist at 0.45s. 1.06->1.24 keeps the same easing and direction alternation
    # and puts real travel into every sampled window without turning the shot
    # into a crash zoom. Reverted by restoring the 0.11 span and 1.02/1.13 bases.
    zoom = (1.06 + 0.18 * ease) if (shot_index % 2 == 0) else (1.24 - 0.18 * ease)

    iw, ih = img.size
    crop_w = max(16.0, iw / zoom)
    crop_h = max(16.0, ih / zoom)
    max_dx = max(0.0, iw - crop_w)
    max_dy = max(0.0, ih - crop_h)
    pan_dir = 1.0 if (shot_index % 3 != 1) else -1.0
    pan_u = ease if pan_dir > 0 else (1.0 - ease)
    x0 = max_dx * (0.2 + 0.6 * pan_u)
    y0 = max_dy * (0.35 + 0.3 * (1.0 - ease))
    frame = img.transform(
        (width, height),
        Image.Transform.EXTENT,
        data=(x0, y0, x0 + crop_w, y0 + crop_h),
        resample=Image.Resampling.BILINEAR if min(width, height) >= 900 else Image.Resampling.BICUBIC,
    )

    overlay = _get_scrim_overlay(width, height, darken_top, darken_bottom)
    frame_rgba = frame.convert("RGBA")
    frame_rgba.alpha_composite(overlay)
    return frame_rgba


def build_word_timed_captions(
    text: str,
    start_s: float,
    end_s: float,
    *,
    words_per_cue: int = 4,
) -> list[dict[str, Any]]:
    """Split text on natural clause boundaries into 3–4 word viral cues synced by speaking weight."""
    cleaned = clean_display_text(text)
    words = [w for w in cleaned.split() if w]
    if not words:
        return []

    dur = max(0.4, float(end_s) - float(start_s))

    def _weight(word: str) -> float:
        base = max(2.2, len(re.sub(r"[^A-Za-z0-9]", "", word)))
        if word.endswith((".", "!", "?")):
            base += 4.0
        elif word.endswith((",", ";", ":")):
            base += 2.2
        return base

    weights = [_weight(w) for w in words]
    total_w = max(sum(weights), 1.0)

    word_spans: list[dict[str, Any]] = []
    cursor = float(start_s)
    for w, wt in zip(words, weights):
        wd = dur * (wt / total_w)
        word_spans.append({"word": w, "start": cursor, "end": cursor + wd})
        cursor += wd
    if word_spans:
        word_spans[-1]["end"] = float(end_s)

    # Group into 3-4 word cues, breaking early at punctuation for clean phrasing
    cues: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    for ws in word_spans:
        cur.append(ws)
        end_punct = ws["word"].endswith((".", "!", "?", ",", ";", ":"))
        if len(cur) >= words_per_cue or (end_punct and len(cur) >= 2):
            cues.append(
                {
                    "start": cur[0]["start"],
                    "end": cur[-1]["end"],
                    "words": cur,
                    "text": " ".join(x["word"] for x in cur),
                }
            )
            cur = []
    if cur:
        cues.append(
            {
                "start": cur[0]["start"],
                "end": cur[-1]["end"],
                "words": cur,
                "text": " ".join(x["word"] for x in cur),
            }
        )
    return cues


def draw_viral_captions(
    draw: Any,
    cues: list[dict[str, Any]],
    t: float,
    *,
    width: int,
    y_center: int,
    font: Any,
    highlight_rgb: tuple[int, int, int] = (255, 204, 64),
    base_rgb: tuple[int, int, int] = (255, 255, 255),
    max_width: int | None = None,
) -> None:
    """Draw bold, centered 3–4 word viral captions with active-word color pop (no ugly grey box)."""
    active_cue = None
    for cue in cues:
        if cue["start"] <= t <= cue["end"] + 0.04:
            active_cue = cue
            break
    if active_cue is None and cues:
        if t < cues[0]["start"]:
            active_cue = cues[0]
        elif t >= cues[-1]["end"]:
            active_cue = cues[-1]
    if active_cue is None:
        return

    words = active_cue["words"]
    if not words:
        return

    limit_w = max_width or int(width * 0.86)
    try:
        space_w = int(draw.textlength(" ", font=font))
    except Exception:
        space_w = 12

    # Wrap into max 2 clean centered lines
    lines: list[list[dict[str, Any]]] = []
    cur_line: list[dict[str, Any]] = []
    cur_w = 0
    for ws in words:
        try:
            ww = int(draw.textlength(ws["word"], font=font))
        except Exception:
            ww = len(ws["word"]) * 24
        if cur_line and cur_w + space_w + ww > limit_w:
            lines.append(cur_line)
            cur_line = [ws]
            cur_w = ww
        else:
            cur_w = cur_w + (space_w if cur_line else 0) + ww
            cur_line.append(ws)
    if cur_line:
        lines.append(cur_line)

    font_sz = int(getattr(font, "size", 48) or 48)
    line_h = int(font_sz * 1.32)
    total_h = len(lines[:2]) * line_h
    y_start = int(y_center - total_h / 2)
    stroke_w = max(3, font_sz // 13)

    for l_idx, line_words in enumerate(lines[:2]):
        line_str = " ".join(x["word"] for x in line_words)
        try:
            lw = int(draw.textlength(line_str, font=font))
        except Exception:
            lw = len(line_str) * 24
        cx = max(20, (width - lw) // 2)
        ly = y_start + l_idx * line_h
        for ws in line_words:
            wtxt = ws["word"]
            is_active = ws["start"] <= t <= ws["end"] + 0.04
            col = (*highlight_rgb, 255) if is_active else (*base_rgb, 255)
            # Soft drop shadow + crisp dark outline for instant readability over any photo
            draw.text((cx + 3, ly + 4), wtxt, font=font, fill=(0, 0, 0, 215))
            draw.text(
                (cx, ly),
                wtxt,
                font=font,
                fill=col,
                stroke_width=stroke_w,
                stroke_fill=(8, 10, 16, 255),
            )
            try:
                cx += int(draw.textlength(wtxt + " ", font=font))
            except Exception:
                cx += (len(wtxt) + 1) * 24
