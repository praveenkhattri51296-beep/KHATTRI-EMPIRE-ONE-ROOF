# Full audit — repo + Drive + Dropbox + Telegram (2026-12-07)

Read-only audit. No publishing, no credential printing, no writes to provider data.

## Verdict per surface

| Surface | Verified | Missing / broken | Truth |
|---|---|---|---|
| GitHub Actions | 23 workflows registered, all `active`; run history accessible | `Creator Control Plane` 32/74 recent runs failed; failure is **by design** in the `audit` job (`changed path outside scoped inputs` on `config/pipeline-registry.json`), while `scoped-main` passes | Scheduled lanes are alive; the audit job is the only red |
| Cloud host (Render) | `/one-roof` HTTP 200, `cycle 7`, `live true` | `NOT_PACKAGED_IN_CONTAINER`, `contracts_valid false`, `no_laptop_24x7 1/10` | Root `Dockerfile` exists on main since #406 but **the running service predates it** — no deploy since |
| Google Drive | Credentials valid, 60 top-level folders, 25 recent video files (`tb-s01e01-ep01-full-60fps.mp4` 627 MB present) | No automated sync workflow (`one-roof-drive-sync.yml` absent) → checkpoint stays false | Storage real, sync wire missing |
| Dropbox | Account `dbid:AAA6PhV6…`, 186 MB / 2 GiB used, `TRILL-IMMORTAL-ECOSYSTEM-BRAIN` home + `AI_YouTube_Songs_Studio` + `CH3-DeepTrace` + `OWNER-AUTO-HOME` | No `one-roof-dropbox-sync.yml`; stored `security-control-center.json` says `used_bytes 0`, `active_recursive_items 0` — **stale** vs live 186 MB | Storage real, sync wire missing, stored receipt stale |
| Telegram | Code + gates present (`ch1_telegram_publish_gate.py`, `ch2_*`), token lifecycle job reports `BOT_ALIVE` at 2026-12-07T08:50Z | **Not reachable as a connector in this session** — no connector exists; container reports `telegram_runtime_env_present: false` (Render env has no bot token) | Bot works inside Actions, invisible from the cloud worker |
| CH1 publishing | 2 public videos live (`qMh-RtQNG7k`, …) uploaded 2026-12-07, receipts committed | `unlist` lane fails closed: `youtube_scope_not_permitted` (owner must re-consent) | Publishing loop works end-to-end |
| CH2 rendering | `CH2 Toonbaazi D14` run success, artifact 3381 B | State says `duplicate_script_and_base_image_reuse` blocked before render | Renders only when new script/art arrives |

## The one number

`no_laptop_24x7` is computed from 10 checkpoints in `deployment/ch1_ch2_worker/worker.py::probe_no_laptop_24x7`.

| Where | Value | Why |
|---|---|---|
| Live cloud probe | 1/10 (10%) | container lacks contracts because the deployed image is old |
| Same code, correct image (verified locally) | 6/10 (60%) | +contracts, +Drive/Dropbox security evidence, +templates, +Telegram scripts |
| Max reachable without new code | 8/10 (80%) | needs `one-roof-drive-sync.yml`, `one-roof-dropbox-sync.yml` |
| 10/10 | needs live heartbeat attestation + Telegram env in the cloud worker |

So the honest ladder is **10% → 60% (root image deploy) → 80% (two sync workflows)**.

## What only the owner can do

1. Render → Manual Deploy on `youtube-uploader-qbs4` (root `Dockerfile` already on main).
2. Google "Allow" re-consent for the unlist scope (`scripts/ch1_youtube_oauth_consent.py`).

Everything from 60% to 80% and the Telegram env gap is agent work.
