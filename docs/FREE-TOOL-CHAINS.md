# FREE TOOL FALLBACK CHAINS — only what is really wired

Generated `2026-12-12T10:35:52+00:00` · **4/4 chains have a live hop** · **3 failover-tested** · paid service used: **False**

| Chain | Live now | Backup | Failover test |
|---|---|---|---|
| brain_script_writer | `local_topic_bank` | none | **WIRED_SINGLE** |
| gpu_render | `cached_keyframes` | cpu_10x_cinema | **PASS** |
| voice | `kokoro_onnx` | edge_tts | **PASS** |
| storage_backup | `github_releases` | google_drive, dropbox | **PASS** |

## Hop-level truth

### brain_script_writer — turn a topic into narration text

| Hop | State | Adapter | Note |
|---|---|---|---|
| repo topic bank + writer | **AVAILABLE** | `scripts/ch1_script_writer.py` | deterministic, zero key, always available |
| Google AI Studio (Gemini free) | **WIRED_NO_KEY** | `scripts/free_llm_adapter.py` | real urllib adapter; stdlib only, no SDK, no card |
| Groq free tier | **WIRED_NO_KEY** | `scripts/free_llm_adapter.py` | same adapter module, OpenAI-compatible endpoint |
| GitHub Models | **WIRED_NO_KEY** | `scripts/free_llm_adapter.py` | token is host-pinned; refused off models.github.ai |
| Qwen on free Kaggle/Colab T4 (own tunnel) | **WIRED_NO_KEY** | `scripts/qwen_local_brain.py` | weights verified from HF at run time; tunnel is the owner's free T4 |
| FreeLLMAPI gateway (own tunnel, 87 free providers) | **WIRED_NO_KEY** | `scripts/free_llm_adapter.py` | opt-in last hop; gateway holds its own provider keys, MIT, self-hosted |

### gpu_render — render keyframes and motion on free compute

| Hop | State | Adapter | Note |
|---|---|---|---|
| Colab / Kaggle / HF Space tunnel | **WIRED_NO_KEY** | `scripts/empire_free_gpu_bridge.py` | one endpoint variable, provider-agnostic by design |
| cached GPU keyframes on disk | **AVAILABLE** | `scripts/empire_free_gpu_bridge.py` | scan directories already committed |
| CPU 10x cinema fallback | **AVAILABLE** | `scripts/ch2_video_assembler.py` | guaranteed floor, slower, never stalls the pipeline |

### voice — narration audio

| Hop | State | Adapter | Note |
|---|---|---|---|
| Kokoro-ONNX (local CPU, no key) | **AVAILABLE** | `scripts/empire_studio_assets.py` | model auto-cached from GitHub Releases |
| Edge TTS (no key) | **AVAILABLE** | `scripts/empire_studio_assets.py` | prosody fallback inside the same module |
| gTTS | **MISSING** | — | deliberately NOT used in production (robotic) |

### storage_backup — keep a lifetime copy of the empire

| Hop | State | Adapter | Note |
|---|---|---|---|
| GitHub Releases (2GB/file, free) | **AVAILABLE** | `scripts/git_persist_state.py` | state persistence already commits to git |
| Hugging Face (100GB private, free) | **WIRED_NO_KEY** | `scripts/hf_storage_adapter.py` | real uploader/list/ensure-repo adapter; stdlib only, private by default, no card |
| Google Drive 15GB | **AVAILABLE** | `scripts/ch1_secrets_dropbox_sync.py` | Drive evidence exists; automated sync workflow absent |
| Dropbox 2GB | **AVAILABLE** | `scripts/ch1_secrets_dropbox_sync.py` | bridge script exists |


## Lifetime tool pins

**15 tools pinned** · every pin points at a real file: **yes** · card-required tools: **none**

Pins live in `config/free-tool-pins.json`. Anything the owner listed but which has no adapter in this repository is recorded there under `not_pinned_because_not_present`, never as coverage.

> A hop is WIRED only when its adapter file exists in this repo. A hop is AVAILABLE only when wired AND its environment is present. Nothing is claimed live because a provider is free or because it was named in a plan. FAILOVER TEST = resolving each chain offline to a live hop plus at least one real backup adapter; no provider is called, so this proves structure, not remote uptime.
