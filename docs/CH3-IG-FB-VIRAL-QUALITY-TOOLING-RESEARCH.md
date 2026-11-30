# CH3 / Instagram / Facebook — viral-quality tooling research (2026-11-30)

Purpose: find free/open-source GitHub tools that can close the gap to
"viral/top-channel" visual quality (lip-sync, movement, polish) for CH3,
Instagram and Facebook, the same way `dashboard/voice-lab.html` already
audited voice-engine candidates for CH2. Nothing here is installed or wired
into a pipeline yet — this is the research step that feeds the
`content_pipeline_engine` / `quality_gate` milestones in
`scripts/ch3_readiness_gate.py`, `scripts/instagram_readiness_gate.py`,
`scripts/facebook_readiness_gate.py`. No points are claimed for this file
alone; those gates only score real pipeline/QC scripts.

Sandbox caveat, stated once so it doesn't need repeating per tool: this
sandbox can only reach github.com/npmjs/pypi, so this is desk research from
public READMEs — not a hands-on install/benchmark pass. Final tool choice
still needs a short real test on the owner's own machine before production use.

## 1. Video/animation generation — "Higgsfield-alternative" family

The Instagram reel's "Open Higgsfield" tip led to several same-named forks.
Important honesty finding: **none of them are actually free generation** —
they are open-source *front-end UIs* that call paid closed models (Kling,
Veo, Sora, Midjourney, etc.) through a third-party API gateway called
Muapi.ai. You still pay Muapi per generation; only the UI code is free.

- `wide-trace/open-higgsfield` and the `Anil-matcha/Open-Generative-AI`
  fork family (`omidvarnia`, `matthewportella`, `chaitanyanekkalapu`,
  `saurajb` forks) — MIT-licensed UI, 38-200+ models, Image/Video/Lip-Sync/
  Cinema studios. **PRIMARY_UI_CANDIDATE_REQUIRES_PAID_MUAPI_KEY** — useful
  later as a self-hosted control panel once the owner is willing to pay
  per-generation API costs; does not solve the "free lifetime" requirement
  by itself.
- `mrbizarro/Phosphene` — free, open-source Mac app running LTX-2.5 and
  MiniMax H3 (Hailuo) **locally** on Apple Silicon, offline, no API key,
  includes lip-sync and character LoRA training.
  **SECONDARY_CANDIDATE_MAC_ONLY_NOT_VERIFIED_HERE** — genuinely free/local
  if the owner's machine is Apple Silicon; needs a real run to confirm output
  quality, unverified in this sandbox (no GPU/Mac here).
- `timoncool/videosos` — browser AI video production (text/image-to-video,
  lip sync, 100+ models incl. Google Veo 3.1, FLUX, Gemini, Imagen 4).
  **WATCHLIST_MODEL_ACCESS_TERMS_UNVERIFIED** — same "free UI, paid/managed
  backend" pattern needs checking before counting on it as a free tool.

## 2. Lip-sync — the specific "movement/polish" gap the owner flagged

- `TMElyralab/MuseTalk` (~7k stars) — real-time high-quality lip-sync via
  latent-space inpainting, Python. **PRIMARY_RESEARCH_CANDIDATE_NOT_INSTALLED**
  — real-time capable, actively updated (Nov 2026), looks like the strongest
  fit for CH2/CH3 character lip-sync quality.
- LatentSync 1.6 — quality pick per third-party comparison, 5.1 GB model,
  needs ~18 GB GPU memory. **HIGH_QUALITY_CANDIDATE_HEAVY_GPU_NOT_VERIFIED** —
  quality-leading but the VRAM requirement must be checked against the
  owner's actual machine before adoption.
- `Rubarb Lip Sync` (`DanielSWolf/rhubarb-lip-sync`, ~2.8k stars, MIT, C++) —
  CLI, turns audio into 2D mouth-shape timelines for After Effects/Moho/
  OpenToonz/Spine/Blender/Godot. **2D_CARTOON_CANDIDATE_NOT_INSTALLED** — a
  strong fit specifically for Toonbaazi's 2D animation style, not a
  generative video model, so it has no model-rights question at all.
- **Wav2Lip** — widely used, well documented, but **REJECT_FOR_COMMERCIAL**:
  its published license/weights are non-commercial-only, which conflicts
  with a commercial CH2/CH3 channel the same way F5-TTS was already rejected
  for CH2 voice (see `dashboard/voice-lab.html`). Noted here only to rule it
  out explicitly, not as a candidate.
- `jdh-algo/JoyVASA` — diffusion-based portrait/animal animation, audio-driven
  talking face. **RESEARCH_ONLY_NOT_ADOPTED** — newer, licensing and quality
  for Hinglish/Indian dialogue unproven.
- `PunithVT/ai-avatar-system` — full self-hosted avatar stack combining
  Claude, Whisper, Chatterbox (already a CH2 voice candidate) and MuseTalk.
  **WATCHLIST_INTEGRATION_REFERENCE** — useful as an architecture reference
  for how to wire voice + lip-sync together, not a drop-in tool itself.

## 3. Bottom line for the three readiness gates

No tool from this list is installed, licensed, or wired into any pipeline
yet — this file only narrows the search. The honest next step per channel:

- **CH3** (2D Toonbaazi-style spin-off): Rhubarb Lip Sync is the best-fit
  starting candidate because it matches the 2D animation pipeline and has no
  commercial-use restriction.
- **Instagram / Facebook** (disclosed AI brand clips, cross-posted from
  CH2/CH3): MuseTalk is the stronger candidate if/when more realistic/live-
  action-style clips are ever produced; otherwise they inherit whatever CH2/
  CH3 settles on, since both reuse CH2/CH3 source assets per their already
  -decided strategies.

This research does not by itself move any `content_pipeline_engine` or
`quality_gate` milestone — those only score when a real script exists on
disk and is wired into the channel's pipeline. Building that wiring is the
next unit of work.
