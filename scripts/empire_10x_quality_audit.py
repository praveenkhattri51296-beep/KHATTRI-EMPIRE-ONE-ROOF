#!/usr/bin/env python3
"""10X Theme-Matched Quality Auditor across CH1, CH2, CH3, Instagram, and Facebook."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def audit_10x_standards(root: Path = ROOT) -> dict[str, Any]:
    spec_path = root / "config" / "empire-10x-theme-quality-standards.json"
    if not spec_path.is_file():
        return {"ok": False, "reason": "missing_10x_standards"}
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    channels = spec.get("channels") or {}
    results: dict[str, Any] = {}
    all_ok = True
    for ch, cfg in channels.items():
        ep_rel = str(cfg.get("engine_entrypoint") or "")
        nb_rel = str(cfg.get("gpu_studio_notebook") or "")
        ep_ok = bool(ep_rel and (root / ep_rel).is_file())
        nb_ok = (not nb_rel) or (root / nb_rel).is_file()
        if not (ep_ok and nb_ok):
            all_ok = False
        results[ch] = {
            "theme": cfg.get("theme"),
            "engine_wired": ep_ok,
            "gpu_notebook_wired": nb_ok,
            "polish_rules": len(cfg.get("must_have_polish") or []),
            "loudness_lufs": cfg.get("audio_loudness_lufs"),
        }
    return {
        "schema": "KHATTRI_EMPIRE_10X_QUALITY_AUDIT_V1",
        "ok": all_ok and len(channels) == 5,
        "channels_audited": len(channels),
        "channels": results,
    }


def main() -> int:
    report = audit_10x_standards(ROOT)
    print(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
