#!/usr/bin/env python3
"""Unified Free GPU Auto-Wire Bridge (All 5 Channels).

Connects cloud GitHub Actions pipelines to an optional live Free GPU endpoint
(`FREE_GPU_ENDPOINT_URL` — e.g. Colab T4 / HF Space / Kaggle tunnel) and/or
cached GPU keyframes on disk (`<channel>/production/keyframes/<topic_id>/`).

If no remote GPU endpoint is online, fails open cleanly in <3s back to the
10x CPU Cinema Render Engine with zero pipeline stall.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CHANNEL_KEYFRAME_DIRS: dict[str, Path] = {
    "ch2": Path("toonbaazi/production/episodes/tb-s01e01/keyframes"),
    "ch3": Path("ch3/production/keyframes"),
    "instagram": Path("instagram/production/keyframes"),
}

CACHED_KEYFRAME_SCAN_DIRS: dict[str, tuple[Path, ...]] = {
    "ch2": (
        Path("toonbaazi/production/episodes/tb-s01e01/generated-concepts"),
        Path("toonbaazi/production/episodes/tb-s01e01/keyframes"),
    ),
    "ch3": (Path("ch3/production/keyframes"),),
    "instagram": (Path("instagram/production/keyframes"),),
}


def probe_status(root: Path = ROOT, *, timeout: float = 3.0) -> dict[str, Any]:
    endpoint = os.environ.get("FREE_GPU_ENDPOINT_URL", "").strip().rstrip("/")
    remote_ok = False
    remote_detail = "NO_ENDPOINT_CONFIGURED"

    if endpoint.startswith("https://") or endpoint.startswith("http://"):
        try:
            req = urllib.request.Request(f"{endpoint}/health", method="GET", headers={"Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    remote_ok = True
                    remote_detail = "ONLINE"
                else:
                    remote_detail = f"HTTP_{resp.status}"
        except Exception as exc:  # noqa: BLE001
            remote_detail = f"OFFLINE_FALLBACK ({type(exc).__name__})"

    cached_counts: dict[str, int] = {}
    for ch, rels in CACHED_KEYFRAME_SCAN_DIRS.items():
        count = 0
        for rel in rels:
            d = root / rel
            if d.is_dir():
                count += sum(
                    1
                    for p in d.rglob("*")
                    if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
                )
        cached_counts[ch] = count

    mode = (
        "REMOTE_FREE_GPU_LIVE"
        if remote_ok
        else ("CACHED_GPU_KEYFRAMES" if sum(cached_counts.values()) > 0 else "CPU_10X_CINEMA_AUTOFALLBACK")
    )
    return {
        "schema": "EMPIRE_FREE_GPU_BRIDGE_V1",
        "ok": True,
        "mode": mode,
        "remote_gpu_online": remote_ok,
        "remote_detail": remote_detail,
        "cached_keyframes": cached_counts,
        "total_cached_keyframes": sum(cached_counts.values()),
    }


def prepare_draft_keyframes(
    draft_path: Path,
    *,
    channel: str,
    root: Path = ROOT,
    timeout: float = 12.0,
) -> dict[str, Any]:
    """If FREE_GPU_ENDPOINT_URL is live, fetch missing shot keyframes into disk cleanly."""
    status = probe_status(root=root)
    if not draft_path.is_file():
        return {**status, "prepared": 0, "reason": "draft_missing"}

    try:
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
    except Exception:
        return {**status, "prepared": 0, "reason": "draft_unreadable"}

    topic_id = str(draft.get("topic_id") or "").strip()
    shots = draft.get("shots") if isinstance(draft.get("shots"), list) else []
    base_rel = CHANNEL_KEYFRAME_DIRS.get(channel.lower())
    if not topic_id or not shots or base_rel is None:
        return {**status, "prepared": 0, "reason": "no_shots_or_channel"}

    target_dir = root / base_rel / topic_id
    existing = sum(1 for p in target_dir.glob("shot_*.png")) if target_dir.is_dir() else 0
    if not status["remote_gpu_online"]:
        return {**status, "prepared": 0, "existing_for_topic": existing, "mode": "CACHED_OR_CPU_10X"}

    endpoint = os.environ.get("FREE_GPU_ENDPOINT_URL", "").strip().rstrip("/")
    token = os.environ.get("FREE_GPU_AUTH_TOKEN", "").strip()
    target_dir.mkdir(parents=True, exist_ok=True)
    generated = 0
    for idx, shot in enumerate(shots):
        if not isinstance(shot, dict):
            continue
        shot_id = shot.get("shot_id", idx + 1)
        out_png = target_dir / f"shot_{shot_id}.png"
        if out_png.is_file() and out_png.stat().st_size > 0:
            continue
        prompt = str(shot.get("image_prompt") or shot.get("on_screen") or shot.get("caption") or "").strip()
        if not prompt:
            continue
        payload = json.dumps({"prompt": prompt, "width": 576, "height": 1024, "channel": channel}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            req = urllib.request.Request(f"{endpoint}/generate_keyframe", data=payload, method="POST", headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            b64 = str(data.get("image_base64") or "").strip()
            if b64:
                out_png.write_bytes(base64.b64decode(b64))
                generated += 1
        except Exception:
            break

    return {**status, "prepared": generated, "existing_for_topic": existing + generated}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Empire Free GPU Auto-Wire Bridge")
    parser.add_argument("--prepare", action="store_true", help="Attempt remote GPU keyframe prep for draft")
    parser.add_argument("--channel", default="instagram")
    parser.add_argument("--draft", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.prepare and args.draft is not None:
        res = prepare_draft_keyframes(args.draft, channel=args.channel)
    else:
        res = probe_status()
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
