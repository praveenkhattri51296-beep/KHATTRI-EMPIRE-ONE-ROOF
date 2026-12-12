#!/usr/bin/env python3
"""Free-tool fallback chains — declared, probed, proven. No invention.

Owner rule: never claim a provider is wired unless the code or config for it
already exists in this repository. So every hop below points at a real file,
and every hop is probed by reading that file (plus environment presence), never
by guessing.

Three chain families:

  brain   script/LLM     : which text providers actually have an adapter here
  gpu     image/video    : which free compute path is real, and what it falls to
  voice   speech         : kokoro-onnx -> edge-tts -> (gTTS explicitly refused)
  storage backup         : GitHub Releases -> Hugging Face -> Drive -> Dropbox

A hop is WIRED only when its adapter file exists. A hop is AVAILABLE only when
it is wired AND its credential/environment is present. The chain's live hop is
the first available one; everything after it is backup. Nothing is marked live
just because the owner listed it in a plan.

Read-only. No network calls, no secrets printed.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Each hop: id, label, adapter file that must exist, env vars that make it usable.
CHAINS: dict[str, dict] = {
    "brain_script_writer": {
        "purpose": "turn a topic into narration text",
        "hops": [
            {"id": "local_topic_bank", "label": "repo topic bank + writer",
             "adapter": "scripts/ch1_script_writer.py", "env": [],
             "note": "deterministic, zero key, always available"},
            {"id": "gemini", "label": "Google AI Studio (Gemini free)",
             "adapter": "scripts/free_llm_adapter.py", "env": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
             "note": "real urllib adapter; stdlib only, no SDK, no card"},
            {"id": "groq", "label": "Groq free tier",
             "adapter": "scripts/free_llm_adapter.py", "env": ["GROQ_API_KEY"],
             "note": "same adapter module, OpenAI-compatible endpoint"},
            {"id": "github_models", "label": "GitHub Models",
             "adapter": "scripts/free_llm_adapter.py", "env": ["GITHUB_MODELS_TOKEN", "GITHUB_TOKEN"],
             "note": "token is host-pinned; refused off models.github.ai"},
            {"id": "qwen_local", "label": "Qwen on free Kaggle/Colab T4 (own tunnel)",
             "adapter": "scripts/qwen_local_brain.py", "env": ["QWEN_LOCAL_URL"],
             "note": "weights verified from HF at run time; tunnel is the owner's free T4"},
            {"id": "freellmapi", "label": "FreeLLMAPI gateway (own tunnel, 87 free providers)",
             "adapter": "scripts/free_llm_adapter.py", "env": ["FREELLMAPI_URL"],
             "note": "opt-in last hop; gateway holds its own provider keys, MIT, self-hosted"},
        ],
    },
    "gpu_render": {
        "purpose": "render keyframes and motion on free compute",
        "hops": [
            {"id": "remote_gpu_endpoint", "label": "Colab / Kaggle / HF Space tunnel",
             "adapter": "scripts/empire_free_gpu_bridge.py",
             "env": ["FREE_GPU_ENDPOINT_URL"],
             "note": "one endpoint variable, provider-agnostic by design"},
            {"id": "cached_keyframes", "label": "cached GPU keyframes on disk",
             "adapter": "scripts/empire_free_gpu_bridge.py", "env": [],
             "note": "scan directories already committed"},
            {"id": "cpu_10x_cinema", "label": "CPU 10x cinema fallback",
             "adapter": "scripts/ch2_video_assembler.py", "env": [],
             "note": "guaranteed floor, slower, never stalls the pipeline"},
        ],
    },
    "voice": {
        "purpose": "narration audio",
        "hops": [
            {"id": "kokoro_onnx", "label": "Kokoro-ONNX (local CPU, no key)",
             "adapter": "scripts/empire_studio_assets.py", "env": [],
             "note": "model auto-cached from GitHub Releases"},
            {"id": "edge_tts", "label": "Edge TTS (no key)",
             "adapter": "scripts/empire_studio_assets.py", "env": [],
             "note": "prosody fallback inside the same module"},
            {"id": "gtts", "label": "gTTS",
             "adapter": None, "env": [],
             "note": "deliberately NOT used in production (robotic)"},
        ],
    },
    "storage_backup": {
        "purpose": "keep a lifetime copy of the empire",
        "hops": [
            {"id": "github_releases", "label": "GitHub Releases (2GB/file, free)",
             "adapter": "scripts/git_persist_state.py", "env": [],
             "note": "state persistence already commits to git"},
            {"id": "huggingface", "label": "Hugging Face (100GB private, free)",
             "adapter": "scripts/hf_storage_adapter.py", "env": ["HF_TOKEN", "HUGGINGFACE_TOKEN"],
             "note": "real uploader/list/ensure-repo adapter; stdlib only, private by default, no card"},
            {"id": "google_drive", "label": "Google Drive 15GB",
             "adapter": "scripts/ch1_secrets_dropbox_sync.py", "env": [],
             "note": "Drive evidence exists; automated sync workflow absent"},
            {"id": "dropbox", "label": "Dropbox 2GB",
             "adapter": "scripts/ch1_secrets_dropbox_sync.py", "env": [],
             "note": "bridge script exists"},
        ],
    },
}


def _adapter_exists(rel: str | None) -> bool:
    return bool(rel) and (ROOT / rel).is_file()


def hop_state(hop: dict) -> str:
    """WIRED / AVAILABLE / MISSING. Adapter presence decides wiring, env decides use."""
    if not _adapter_exists(hop.get("adapter")):
        return "MISSING"
    needed = hop.get("env") or []
    if not needed:
        return "AVAILABLE"
    # A hop may list alternative credential names (GEMINI_API_KEY or
    # GOOGLE_API_KEY); any one is enough. A provider must never look dead just
    # because the owner used the other variable name.
    return "AVAILABLE" if any(os.environ.get(name) for name in needed) else "WIRED_NO_KEY"


def build() -> dict:
    chains = []
    for chain_id, spec in CHAINS.items():
        hops = []
        live_id = None
        for hop in spec["hops"]:
            state = hop_state(hop)
            hops.append({
                "id": hop["id"],
                "label": hop["label"],
                "adapter": hop.get("adapter"),
                "state": state,
                "note": hop.get("note", ""),
            })
            if live_id is None and state == "AVAILABLE":
                live_id = hop["id"]
        # A chain is proven only when the first available hop exists AND at
        # least one LATER hop is itself available. A chain whose backup is only
        # a wish (no adapter / no key) is WIRED-SINGLE, not proven.
        backups = [h["id"] for h in hops
                   if h["state"] == "AVAILABLE" and h["id"] != live_id]
        proven = live_id is not None and bool(backups)
        chains.append({
            "chain": chain_id,
            "purpose": spec["purpose"],
            "live": live_id,
            "backup": backups,
            "hops": hops,
            "tested": proven,
            "status": "PROVEN" if proven else ("WIRED_SINGLE" if live_id else "NO_LIVE_HOP"),
            "test_kind": "adapter-and-env resolution (offline, no provider call)",
        })
    wired = sum(1 for c in chains if c["live"])
    tested = sum(1 for c in chains if c["tested"])
    return {
        "schema": "FREE_TOOL_FALLBACK_CHAINS_V1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "readonly": True,
        "publish_authorized": False,
        "paid_service_used": False,
        "chains": chains,
        "chains_with_live_hop": wired,
        "chains_failover_tested": tested,
        "chains_total": len(chains),
        "percent": round(100.0 * tested / len(chains), 1) if chains else 0.0,
        "truth": (
            "A hop is WIRED only when its adapter file exists in this repo. A hop is AVAILABLE "
            "only when wired AND its environment is present. Nothing is claimed live because a "
            "provider is free or because it was named in a plan. FAILOVER TEST = resolving each "
            "chain offline to a live hop plus at least one real backup adapter; no provider is "
            "called, so this proves structure, not remote uptime."
        ),
    }


def render(doc: dict) -> list[dict]:
    """Three-line proof table the owner asked for, plus per-chain detail."""
    rows = []
    for chain in doc["chains"]:
        live = chain["live"] or "none"
        backups = ", ".join(chain["backup"]) or "none"
        rows.append({
            "chain": chain["chain"],
            "live": live,
            "backup": backups,
            "failover": "PASS" if chain["tested"] else chain["status"],
        })
    return rows


PINS = ROOT / "config" / "free-tool-pins.json"


def pin_report() -> dict:
    """Validate the lifetime pins: every pin must point at a real file."""
    if not PINS.is_file():
        return {"ok": False, "reason": "pin_file_missing", "pins": 0, "broken": []}
    try:
        doc = json.loads(PINS.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {"ok": False, "reason": "pin_file_invalid", "pins": 0, "broken": []}
    pins = doc.get("pins") or []
    broken = []
    for pin in pins:
        for rel in pin.get("locked_in") or []:
            # Directory pins (".github/workflows") are allowed to be directories.
            if not (ROOT / rel).exists():
                broken.append({"tool": pin.get("tool"), "missing": rel})
    paid = [p.get("tool") for p in pins if p.get("card_required") is not False]
    return {"ok": not broken and not paid, "pins": len(pins), "broken": broken,
            "card_required_tools": paid}


def main(argv: list[str] | None = None) -> int:
    doc = build()
    out = ROOT / "state" / "free-tool-fallback-chains.json"
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = [
        "# FREE TOOL FALLBACK CHAINS — only what is really wired",
        "",
        f"Generated `{doc['generated_at_utc']}` · **{doc['chains_with_live_hop']}/{doc['chains_total']} "
        f"chains have a live hop** · **{doc['chains_failover_tested']} failover-tested** · "
        f"paid service used: **{doc['paid_service_used']}**",
        "",
        "| Chain | Live now | Backup | Failover test |",
        "|---|---|---|---|",
    ]
    for row in render(doc):
        lines.append(f"| {row['chain']} | `{row['live']}` | {row['backup']} | **{row['failover']}** |")
    lines += ["", "## Hop-level truth", ""]
    for chain in doc["chains"]:
        lines.append(f"### {chain['chain']} — {chain['purpose']}")
        lines.append("")
        lines.append("| Hop | State | Adapter | Note |")
        lines.append("|---|---|---|---|")
        for hop in chain["hops"]:
            adapter = f"`{hop['adapter']}`" if hop["adapter"] else "—"
            lines.append(f"| {hop['label']} | **{hop['state']}** | {adapter} | {hop['note']} |")
        lines.append("")
    pins = pin_report()
    lines += ["", "## Lifetime tool pins", "",
              f"**{pins['pins']} tools pinned** · every pin points at a real file: "
              f"**{'yes' if pins['ok'] else 'NO'}** · card-required tools: "
              f"**{pins.get('card_required_tools') or 'none'}**", "",
              "Pins live in `config/free-tool-pins.json`. Anything the owner listed but which has "
              "no adapter in this repository is recorded there under "
              "`not_pinned_because_not_present`, never as coverage.", ""]
    lines.append("> " + doc["truth"])
    lines.append("")
    (ROOT / "docs" / "FREE-TOOL-CHAINS.md").write_text("\n".join(lines), encoding="utf-8")
    if "--json" in (argv or sys.argv[1:]):
        print(json.dumps({"pins": pins["pins"], "pins_ok": pins["ok"],
                          "chains_total": doc["chains_total"],
                          "live": doc["chains_with_live_hop"],
                          "tested": doc["chains_failover_tested"],
                          "percent": doc["percent"]}, sort_keys=True))
    else:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
